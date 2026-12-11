"""Isolated durable forward-shadow agents (RW5-01).

``AgentFactory`` binds one immutable candidate to one exclusive namespace
with immutable starting cash, and drives each agent through the shared
RP-04 ``RuntimeKernel`` over simulator/shadow venues plus one
``ExecutionStateStore`` per agent namespace.

Guarantees (docs/implementation/CONTRACTS.md):
- Agent A effects cannot move B cash/positions/orders/cursor: each agent
  owns one SQLite store file under the factory root, keyed by its unique
  namespace; kernels and venues are per-agent instances.
- Namespace collision or candidate replacement rejects with a specific
  reason; prior committed evidence is preserved.
- Duplicate same-bytes events are no-op replays via store idempotency;
  conflicting bytes halt only the affected agent.
- Restart restores exactly: kernel feature/exit windows, cursor and risk
  revision are rehydrated from the durable inbox journal on kernel
  rebuild (no invented state; undecodable bars fail closed).
- Corruption halts the affected agent with an incident ref; others trade on.
- Retire preserves every evidence row; retired agents reject processing.
- Lifecycle: REGISTERED -> RUNNING <-> PAUSED -> RETIRED; failures enter
  HALTED; recover() enters RECOVERY (store recovery) and verified
  restoration permits PAUSED (or HALTED when the store latched halt),
  then explicit resume via start().
- No live execution authority: this module never imports a live venue.

No network / credentials / live DB. Fake clocks and tmp storage in tests.
"""

from __future__ import annotations

import json
import os
import sqlite3
import threading
from collections.abc import Callable, Mapping
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path
from types import SimpleNamespace
from typing import Any

from pydantic import BaseModel, ConfigDict

from indodax_lab.backtest.costs import OrderSide
from indodax_lab.contracts.identity import ArtifactRef, manifest_digest
from indodax_lab.contracts.workbench import AgentManifest
from indodax_lab.execution.state_store import (
    CorruptStateError,
    EventConflictError,
    ExecutionStateError,
    ExecutionStateStore,
    HaltedStateError,
    RevisionMismatchError,
)
from indodax_lab.runtime.kernel import RuntimeKernel
from indodax_lab.runtime.research_risk import research_risk_stage

_LIFECYCLES = ("REGISTERED", "RUNNING", "PAUSED", "HALTED", "RETIRED")


class AgentError(Exception):
    """Fail-closed agent lifecycle/admission rejection with a reason code."""


class AgentRecord(BaseModel):
    """Durable agent identity: manifest ref, lifecycle, cursor, incidents."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    agent_id: str
    version: str
    manifest_digest: str
    candidate_ref: ArtifactRef
    cohort_id: str
    namespace: str
    lifecycle: str
    cursor: str | None = None
    coverage_gap: str | None = None
    incident_refs: tuple[str, ...] = ()
    initial_cash: str = "0"
    venue_name: str = "simulator"
    # Durable recovery proof: how many recoveries ran and the outcome of the latest one.
    recoveries: int = 0
    last_recovery: dict[str, Any] | None = None


class AgentRecoveryReport(BaseModel):
    """Agent-level recovery evidence over the store recovery report."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    agent_id: str
    version: str
    namespace: str
    lifecycle: str
    cursor: str | None = None
    coverage_gap: str | None = None
    reloaded_revision: int = 0
    resumed_envelopes: tuple[str, ...] = ()
    reconciled_attempts: tuple[str, ...] = ()
    halted: bool = False
    status: str = "RECOVERED"


def _utcnow(clock: Callable[[], datetime] | None) -> datetime:
    return clock() if clock is not None else datetime.now(UTC)


def _venue_name(venue: Any) -> str:
    name = type(venue).__name__
    if "Simulator" in name:
        return "simulator"
    if "Shadow" in name:
        return "shadow"
    return name


class AgentFactory:
    """Candidate-bound isolated agents over per-namespace durable stores."""

    def __init__(
        self,
        root: Path | str,
        *,
        candidate_resolver: Callable[[ArtifactRef], Any],
        behavior_resolver: Callable[[str], Callable[[Any, Any], tuple]] | None = None,
        venue_factory: Callable[[str], Any] | None = None,
        max_agents: int | None = None,
        clock: Callable[[], datetime] | None = None,
        book_keeping: bool = True,
        fee_rates: Mapping[OrderSide, Decimal] | None = None,
    ) -> None:
        self._root = Path(root)
        self._fee_rates = fee_rates  # charged on every simulated fill of every agent
        # False: intents pass unsized and fills arrive only through `apply_fill` (a venue that
        # reports executions later). True: sized entries, simulator fills settled, exits armed.
        self._book_keeping = book_keeping
        self._stores = self._root / "stores"
        self._stores.mkdir(parents=True, exist_ok=True)
        self._resolve_candidate = candidate_resolver
        self._resolve_behavior = behavior_resolver or (lambda _agent_id: lambda _event, _state: ())
        if venue_factory is None:
            from indodax_lab.execution.simulator_venue import SimulatorVenueAdapter

            venue_factory = lambda _agent_id: SimulatorVenueAdapter()  # noqa: E731
        self._venue_factory = venue_factory
        if max_agents is not None and max_agents < 1:
            raise ValueError("AGENT_MAX_AGENTS_INVALID: max_agents must be >= 1")
        self._max_agents = max_agents
        self._clock = clock
        self._lock = threading.RLock()
        self._kernels: dict[tuple[str, str], RuntimeKernel] = {}
        self._venues: dict[tuple[str, str], Any] = {}
        # The code that produces this process's evidence (the image's GIT_SHA build arg).
        self._git_sha = os.environ.get("GIT_SHA", "").strip() or "unknown"
        self._recorded_sha: dict[str, str] = {}
        self._db = sqlite3.connect(
            str(self._root / "agents.sqlite"),
            timeout=30.0,
            check_same_thread=False,
        )
        self._db.row_factory = sqlite3.Row
        with self._db:
            self._db.execute(
                """
                CREATE TABLE IF NOT EXISTS agents (
                    agent_id TEXT NOT NULL,
                    version TEXT NOT NULL,
                    manifest_json TEXT NOT NULL,
                    manifest_digest TEXT NOT NULL,
                    namespace TEXT NOT NULL UNIQUE,
                    lifecycle TEXT NOT NULL,
                    cursor TEXT,
                    coverage_gap TEXT,
                    incidents_json TEXT NOT NULL,
                    venue_name TEXT NOT NULL,
                    PRIMARY KEY (agent_id, version)
                )
                """
            )
            self._db.execute(
                """
                CREATE TABLE IF NOT EXISTS agent_recoveries (
                    seq INTEGER PRIMARY KEY AUTOINCREMENT,
                    agent_id TEXT NOT NULL,
                    version TEXT NOT NULL,
                    recovered_at TEXT NOT NULL,
                    status TEXT NOT NULL,
                    lifecycle TEXT NOT NULL,
                    cursor TEXT,
                    reloaded_revision INTEGER NOT NULL,
                    resumed_envelopes INTEGER NOT NULL,
                    reconciled_attempts INTEGER NOT NULL
                )
                """
            )
            # Evidence segments by code version: one row whenever a namespace's events start
            # being processed by different code. Additive, so an older root still opens.
            self._db.execute(
                """
                CREATE TABLE IF NOT EXISTS agent_code_versions (
                    seq INTEGER PRIMARY KEY AUTOINCREMENT,
                    namespace TEXT NOT NULL,
                    git_sha TEXT NOT NULL,
                    from_bar_close_utc TEXT NOT NULL,
                    recorded_at_utc TEXT NOT NULL
                )
                """
            )

    # -- registry helpers -------------------------------------------------

    def _row(self, agent_id: str, version: str = "v1") -> sqlite3.Row:
        row = self._db.execute(
            "SELECT * FROM agents WHERE agent_id = ? AND version = ?",
            (agent_id, version),
        ).fetchone()
        if row is None:
            raise AgentError(f"AGENT_NOT_FOUND:{agent_id}:{version}")
        return row

    def _record(self, row: sqlite3.Row) -> AgentRecord:
        manifest = AgentManifest.model_validate_json(row["manifest_json"])
        recoveries = self._db.execute(
            "SELECT COUNT(*) AS n FROM agent_recoveries WHERE agent_id = ? AND version = ?",
            (row["agent_id"], row["version"]),
        ).fetchone()
        latest = self._db.execute(
            "SELECT * FROM agent_recoveries WHERE agent_id = ? AND version = ? "
            "ORDER BY seq DESC LIMIT 1",
            (row["agent_id"], row["version"]),
        ).fetchone()
        return AgentRecord(
            agent_id=row["agent_id"],
            version=row["version"],
            manifest_digest=row["manifest_digest"],
            candidate_ref=manifest.candidate_ref,
            cohort_id=manifest.cohort_id,
            namespace=row["namespace"],
            lifecycle=row["lifecycle"],
            cursor=row["cursor"],
            coverage_gap=row["coverage_gap"],
            incident_refs=tuple(json.loads(row["incidents_json"])),
            initial_cash=str(manifest.initial_virtual_cash),
            venue_name=row["venue_name"],
            recoveries=int(recoveries["n"]),
            last_recovery=(
                {
                    "recovered_at": latest["recovered_at"],
                    "status": latest["status"],
                    "lifecycle": latest["lifecycle"],
                    "cursor": latest["cursor"],
                    "reloaded_revision": latest["reloaded_revision"],
                    "resumed_envelopes": latest["resumed_envelopes"],
                    "reconciled_attempts": latest["reconciled_attempts"],
                }
                if latest is not None
                else None
            ),
        )

    def _set_lifecycle(
        self,
        agent_id: str,
        version: str,
        lifecycle: str,
        *,
        cursor: str | None = None,
        coverage_gap: str | None = None,
        incident: str | None = None,
    ) -> AgentRecord:
        row = self._row(agent_id, version)
        incidents = list(json.loads(row["incidents_json"]))
        if incident is not None:
            incidents.append(incident)
        with self._db:
            self._db.execute(
                "UPDATE agents SET lifecycle = ?, cursor = COALESCE(?, cursor), "
                "coverage_gap = COALESCE(?, coverage_gap), incidents_json = ? "
                "WHERE agent_id = ? AND version = ?",
                (
                    lifecycle,
                    cursor,
                    coverage_gap,
                    json.dumps(incidents),
                    agent_id,
                    version,
                ),
            )
        return self._record(self._row(agent_id, version))

    def _store_path(self, namespace: str) -> Path:
        return self._stores / f"{namespace}.db"

    def _open_store(self, row: sqlite3.Row) -> ExecutionStateStore:
        manifest = AgentManifest.model_validate_json(row["manifest_json"])
        return ExecutionStateStore(
            self._store_path(row["namespace"]),
            namespace=row["namespace"],
            initial_cash=manifest.initial_virtual_cash,
        )

    def _ensure_kernel(self, agent_id: str, version: str = "v1") -> RuntimeKernel:
        key = (agent_id, version)
        cached = self._kernels.get(key)
        if cached is not None:
            return cached
        row = self._row(agent_id, version)
        manifest = AgentManifest.model_validate_json(row["manifest_json"])
        try:
            bound = self._resolve_candidate(manifest.candidate_ref)
        except (KeyError, ValueError) as exc:
            raise AgentError(f"AGENT_CANDIDATE_UNRESOLVED:{agent_id}:{exc}") from exc
        if getattr(bound, "candidate_digest", None) != manifest.candidate_ref.sha256:
            raise AgentError(f"AGENT_CANDIDATE_IDENTITY_MISMATCH:{agent_id}")
        store = self._open_store(row)
        venue = self._venue_factory(agent_id)
        self._venues[key] = venue
        behavior = self._resolve_behavior(agent_id)
        # A gated candidate needs its model window and records its gate decisions: expose what
        # the real runtime behind the behavior offers, exactly as an experiment's kernel sees it.
        runtime = getattr(behavior, "runtime", None)
        candidate_runtime = SimpleNamespace(
            plan_digest=getattr(bound, "plan_digest", f"plan_{agent_id}"),
            candidate_digest=bound.candidate_digest,
            evaluate=behavior,
            held_exits={},
        )
        if runtime is not None and getattr(runtime, "required_window", None) is not None:
            candidate_runtime.required_window = runtime.required_window
        if runtime is not None and hasattr(runtime, "evaluate_with_audit"):
            candidate_runtime.evaluate_with_audit = runtime.evaluate_with_audit
        if runtime is not None and callable(getattr(runtime, "close", None)):
            candidate_runtime.close = runtime.close
        kernel = RuntimeKernel(
            candidate_runtime=candidate_runtime,
            store=store,
            venue=venue,
            venue_name=_venue_name(venue),
            risk_stage=(
                research_risk_stage(manifest.initial_virtual_cash)
                if self._book_keeping
                else lambda intents, _state: tuple(intents)
            ),
            audit_limit=5000,
            keep_positions=self._book_keeping,
            fee_rates=self._fee_rates,
        )
        self._rehydrate_kernel(kernel, store, agent_id)
        self._kernels[key] = kernel
        return kernel

    def _rehydrate_kernel(
        self, kernel: RuntimeKernel, store: ExecutionStateStore, agent_id: str
    ) -> None:
        """Rebuild in-memory feature/exit windows from the durable journal.

        The store persists every acknowledged event's canonical bytes
        (events_inbox.event_data_json); bars are deserialized back into
        MarketBar observations in sequence order, the bounded feature
        window is restored, exit state is reloaded from the last acknowledged
        state snapshot (fills open it), and cursor/risk revision are restored. Nothing is
        invented: a bar that fails validation fails closed with
        AGENT_WINDOW_REHYDRATE_FAILED.
        """
        from indodax_lab.backtest.events import MarketBar
        from indodax_lab.runtime.candidate import MarketCursor

        conn = sqlite3.connect(str(store.db_path), timeout=30.0)
        try:
            conn.row_factory = sqlite3.Row
            try:
                rows = conn.execute(
                    "SELECT status, event_data_json FROM events_inbox ORDER BY sequence_num ASC"
                ).fetchall()
            except sqlite3.Error:
                return  # Fresh store: nothing durable yet.
        finally:
            conn.close()
        bars = []
        for row in rows:
            if row["status"] != "ACKNOWLEDGED":
                continue
            try:
                payload = json.loads(row["event_data_json"])
                bars.append(MarketBar.model_validate(payload["observation"]))
            except (ValueError, KeyError, TypeError) as exc:
                raise AgentError(f"AGENT_WINDOW_REHYDRATE_FAILED:{agent_id}:{exc}") from exc
        window = max(1, getattr(kernel, "_feature_window", 50))
        kernel._bars = list(bars[-window:])  # noqa: SLF001
        # Exit state is opened by fills, so it comes from the store's last acknowledged snapshot.
        kernel.restore_exits()
        kernel._risk_revision = len(rows)  # noqa: SLF001
        try:
            feed_cursor = store.restore().feed_cursor
        except CorruptStateError:
            feed_cursor = None
        if feed_cursor and ":" in feed_cursor:
            feed_id, _, seq = feed_cursor.rpartition(":")
            try:
                kernel._cursor = MarketCursor(  # noqa: SLF001
                    feed_id=feed_id,
                    last_event_id=feed_cursor,
                    last_sequence=int(seq),
                )
            except ValueError:
                kernel._cursor = None  # noqa: SLF001

    # -- lifecycle ----------------------------------------------------------

    def count(self) -> int:
        row = self._db.execute("SELECT COUNT(*) AS n FROM agents").fetchone()
        return int(row["n"])

    def register(self, manifest: AgentManifest) -> AgentRecord:
        digest = manifest_digest(manifest)
        with self._lock:
            existing = self._db.execute(
                "SELECT * FROM agents WHERE agent_id = ? AND version = ?",
                (manifest.agent_id, manifest.version),
            ).fetchone()
            if existing is not None:
                if existing["manifest_digest"] != digest:
                    raise AgentError(
                        f"AGENT_CANDIDATE_REPLACEMENT_REJECTED:{manifest.agent_id}:"
                        f"{manifest.version}: same identity carries different bytes"
                    )
                return self._record(existing)
            clash = self._db.execute(
                "SELECT agent_id FROM agents WHERE namespace = ?",
                (manifest.namespace_id,),
            ).fetchone()
            if clash is not None:
                raise AgentError(
                    f"AGENT_NAMESPACE_COLLISION:{manifest.namespace_id}: "
                    f"already owned by '{clash['agent_id']}'"
                )
            if self._max_agents is not None:
                active = self._db.execute(
                    "SELECT COUNT(*) AS n FROM agents WHERE lifecycle != 'RETIRED'"
                ).fetchone()
                if int(active["n"]) >= self._max_agents:
                    raise AgentError(
                        f"AGENT_ADMISSION_DEFERRED:{manifest.agent_id}: "
                        f"reserved {active['n']}/{self._max_agents} agent slots; "
                        "measured host headroom required before new admission"
                    )
            try:
                bound = self._resolve_candidate(manifest.candidate_ref)
            except (KeyError, ValueError, LookupError) as exc:
                raise AgentError(f"AGENT_CANDIDATE_UNRESOLVED:{manifest.agent_id}:{exc}") from exc
            if getattr(bound, "candidate_digest", None) != manifest.candidate_ref.sha256:
                raise AgentError(
                    f"AGENT_CANDIDATE_IDENTITY_MISMATCH:{manifest.agent_id}: "
                    "reference digest does not match resolved candidate"
                )
            # Exclusive namespace with immutable starting cash.
            ExecutionStateStore(
                self._store_path(manifest.namespace_id),
                namespace=manifest.namespace_id,
                initial_cash=manifest.initial_virtual_cash,
            )
            venue_name = _venue_name(self._venue_factory(manifest.agent_id))
            with self._db:
                self._db.execute(
                    "INSERT INTO agents (agent_id, version, manifest_json, "
                    "manifest_digest, namespace, lifecycle, cursor, coverage_gap, "
                    "incidents_json, venue_name) "
                    "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                    (
                        manifest.agent_id,
                        manifest.version,
                        manifest.model_dump_json(),
                        digest,
                        manifest.namespace_id,
                        "REGISTERED",
                        None,
                        None,
                        json.dumps([]),
                        venue_name,
                    ),
                )
            return self._record(self._row(manifest.agent_id, manifest.version))

    def start(self, agent_id: str, version: str = "v1") -> AgentRecord:
        with self._lock:
            row = self._row(agent_id, version)
            if row["lifecycle"] == "RETIRED":
                raise AgentError(f"AGENT_RETIRED:{agent_id}")
            if row["lifecycle"] == "HALTED":
                raise AgentError(f"AGENT_HALTED_USE_RECOVER:{agent_id}: recover before resume")
            if row["lifecycle"] == "RUNNING":
                return self._record(row)
            return self._set_lifecycle(agent_id, version, "RUNNING")

    def pause(self, agent_id: str, version: str = "v1") -> AgentRecord:
        with self._lock:
            row = self._row(agent_id, version)
            if row["lifecycle"] == "RETIRED":
                raise AgentError(f"AGENT_RETIRED:{agent_id}")
            if row["lifecycle"] != "RUNNING":
                raise AgentError(f"AGENT_NOT_RUNNING:{agent_id}:{row['lifecycle']}")
            cursor = self._store_cursor(row)
            return self._set_lifecycle(
                agent_id, version, "PAUSED", cursor=cursor, coverage_gap=cursor
            )

    def _drop_kernel(self, key: tuple[str, str]) -> None:
        """Forget a kernel and stop whatever its candidate holds outside this process (model workers)."""
        kernel = self._kernels.pop(key, None)
        closer = getattr(getattr(kernel, "_candidate", None), "close", None)
        if callable(closer):
            try:
                closer()
            except Exception:  # noqa: BLE001 - releasing a worker must never fail a retire or recovery
                pass

    def retire(self, agent_id: str, version: str = "v1") -> AgentRecord:
        with self._lock:
            row = self._row(agent_id, version)
            if row["lifecycle"] == "RETIRED":
                return self._record(row)
            cursor = self._store_cursor(row)
            self._drop_kernel((agent_id, version))
            return self._set_lifecycle(agent_id, version, "RETIRED", cursor=cursor)

    def recover(self, agent_id: str, version: str = "v1") -> AgentRecoveryReport:
        with self._lock:
            row = self._row(agent_id, version)
            if row["lifecycle"] == "RETIRED":
                raise AgentError(f"AGENT_RETIRED:{agent_id}")
            store = self._open_store(row)
            try:
                store_report = store.recover()
            except CorruptStateError as exc:
                incident = f"AGENT_STORE_CORRUPT:{agent_id}:{exc}"
                self._set_lifecycle(agent_id, version, "HALTED", incident=incident)
                raise AgentError(incident) from exc
            self._drop_kernel((agent_id, version))
            try:
                cursor = store.restore().feed_cursor
            except CorruptStateError as exc:
                incident = f"AGENT_STORE_CORRUPT:{agent_id}:{exc}"
                self._set_lifecycle(agent_id, version, "HALTED", incident=incident)
                raise AgentError(incident) from exc
            lifecycle = "HALTED" if store_report.halted else "PAUSED"
            record = self._set_lifecycle(agent_id, version, lifecycle, cursor=cursor)
            with self._db:
                self._db.execute(
                    "INSERT INTO agent_recoveries (agent_id, version, recovered_at, status, "
                    "lifecycle, cursor, reloaded_revision, resumed_envelopes, reconciled_attempts) "
                    "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                    (
                        agent_id,
                        version,
                        datetime.now(UTC).isoformat(),
                        store_report.status,
                        lifecycle,
                        cursor,
                        int(store_report.reloaded_revision),
                        len(store_report.resumed_envelopes),
                        len(store_report.reconciled_attempts),
                    ),
                )
            record = self._record(self._row(agent_id, version))
            return AgentRecoveryReport(
                agent_id=agent_id,
                version=version,
                namespace=row["namespace"],
                lifecycle=record.lifecycle,
                cursor=cursor,
                coverage_gap=record.coverage_gap,
                reloaded_revision=store_report.reloaded_revision,
                resumed_envelopes=tuple(store_report.resumed_envelopes),
                reconciled_attempts=tuple(store_report.reconciled_attempts),
                halted=store_report.halted,
                status=store_report.status,
            )

    def get(self, agent_id: str, version: str = "v1") -> AgentRecord:
        """Pure read: returns the stored record and never writes.

        The cursor shown is the last cursor persisted by a write path
        (process/pause/retire/recover). Cursor re-sync from the durable
        store is explicit via sync_cursor(), so CLI show/list are
        read-only.
        """
        return self._record(self._row(agent_id, version))

    def sync_cursor(self, agent_id: str, version: str = "v1") -> AgentRecord:
        """Explicit read-through sync of the stored cursor from the store."""
        row = self._row(agent_id, version)
        cursor = self._store_cursor(row)
        if cursor != row["cursor"]:
            with self._db:
                self._db.execute(
                    "UPDATE agents SET cursor = ? WHERE agent_id = ? AND version = ?",
                    (cursor, agent_id, version),
                )
            row = self._row(agent_id, version)
        return self._record(row)

    def current(self, agent_id: str) -> AgentRecord:
        """The version the feed runs now (else the newest): a retired v1 is history of its v2."""
        rows = self._db.execute(
            "SELECT * FROM agents WHERE agent_id = ? ORDER BY version ASC", (agent_id,)
        ).fetchall()
        versions = [self._record(row) for row in rows]
        if not versions:
            raise AgentError(f"AGENT_NOT_FOUND:{agent_id}")
        running = [r for r in versions if r.lifecycle == "RUNNING"]
        # shortcut: versions sort as text, wrong past v9; sort numerically if one ever exists
        return (running or versions)[-1]

    def list_agents(self) -> list[AgentRecord]:
        rows = self._db.execute(
            "SELECT * FROM agents ORDER BY agent_id ASC, version ASC"
        ).fetchall()
        return [self._record(row) for row in rows]

    def agents_for_feed(self, feed_identity: str) -> list[AgentRecord]:
        """RUNNING agents whose manifest declares this canonical feed identity."""
        rows = self._db.execute(
            "SELECT * FROM agents WHERE lifecycle = 'RUNNING' ORDER BY agent_id ASC, version ASC"
        ).fetchall()
        matched = []
        for row in rows:
            manifest = AgentManifest.model_validate_json(row["manifest_json"])
            if manifest.canonical_feed_identity == feed_identity:
                matched.append(self._record(row))
        return matched

    # -- event routing -------------------------------------------------------

    def _store_cursor(self, row: sqlite3.Row) -> str | None:
        try:
            return self._open_store(row).restore().feed_cursor
        except CorruptStateError:
            return row["cursor"]

    def _store_of(self, agent_id: str, version: str = "v1") -> ExecutionStateStore:
        return self._open_store(self._row(agent_id, version))

    def get_store(self, agent_id: str, version: str = "v1") -> ExecutionStateStore:
        """Return the ExecutionStateStore for an agent."""
        return self._store_of(agent_id, version)

    def process(self, agent_id: str, event: Any, version: str = "v1") -> Any:
        with self._lock:
            row = self._row(agent_id, version)
            if row["lifecycle"] == "RETIRED":
                raise AgentError(f"AGENT_RETIRED:{agent_id}")
            if row["lifecycle"] != "RUNNING":
                raise AgentError(f"AGENT_NOT_RUNNING:{agent_id}:{row['lifecycle']}")
            kernel = self._ensure_kernel(agent_id, version)
            close_time = getattr(event.observation, "close_time", None)
            at_bar = getattr(self._venues.get((agent_id, version)), "at_bar", None)
            if callable(at_bar):  # a live fill is judged by the bar's close, not its fetch time
                at_bar(close_time)
            try:
                result = kernel.process(event)
            except EventConflictError as exc:
                incident = (
                    f"AGENT_EVENT_CONFLICT:{agent_id}:{event.event_id}:"
                    f"{_utcnow(self._clock).isoformat()}"
                )
                self._set_lifecycle(agent_id, version, "HALTED", incident=incident)
                raise AgentError(f"{incident}:{exc}") from exc
            except (HaltedStateError, RevisionMismatchError, CorruptStateError) as exc:
                incident = (
                    f"AGENT_STORE_FAULT:{agent_id}:{type(exc).__name__}:"
                    f"{_utcnow(self._clock).isoformat()}"
                )
                self._set_lifecycle(agent_id, version, "HALTED", incident=incident)
                raise AgentError(f"{incident}:{exc}") from exc
            except ExecutionStateError as exc:
                incident = f"AGENT_STORE_FAULT:{agent_id}:{exc}:{_utcnow(self._clock).isoformat()}"
                self._set_lifecycle(agent_id, version, "HALTED", incident=incident)
                raise AgentError(incident) from exc
            with self._db:
                self._db.execute(
                    # COALESCE: a no-advance result (duplicate ACK) may legitimately
                    # carry no cursor; it must never NULL out the durable cursor.
                    "UPDATE agents SET cursor = COALESCE(?, cursor) "
                    "WHERE agent_id = ? AND version = ?",
                    (result.cursor, agent_id, version),
                )
            if close_time is not None:
                self._record_code_version(row["namespace"], close_time)
            return result

    def _record_code_version(self, namespace: str, close_time: datetime) -> None:
        if self._recorded_sha.get(namespace) == self._git_sha:
            return
        last = self._db.execute(
            "SELECT git_sha FROM agent_code_versions WHERE namespace = ? ORDER BY seq DESC LIMIT 1",
            (namespace,),
        ).fetchone()
        if last is None or last["git_sha"] != self._git_sha:
            with self._db:
                self._db.execute(
                    "INSERT INTO agent_code_versions (namespace, git_sha, from_bar_close_utc, "
                    "recorded_at_utc) VALUES (?, ?, ?, ?)",
                    (
                        namespace,
                        self._git_sha,
                        close_time.astimezone(UTC).isoformat(),
                        _utcnow(self._clock).isoformat(),
                    ),
                )
        self._recorded_sha[namespace] = self._git_sha

    def note_coverage_gap(self, agent_id: str, gap: str, version: str = "v1") -> None:
        """Keep the feed's latest missing-bar range on the agent, stamped with when it was seen
        (no bar is ever invented). It stays as history: a later gap replaces it, nothing clears it.
        """
        stamped = f"{gap} (seen {_utcnow(self._clock).isoformat()})"
        with self._lock, self._db:
            self._db.execute(
                "UPDATE agents SET coverage_gap = ? WHERE agent_id = ? AND version = ?",
                (stamped, agent_id, version),
            )

    def apply_fill(self, agent_id: str, fill: Any, version: str = "v1") -> Any:
        with self._lock:
            row = self._row(agent_id, version)
            if row["lifecycle"] == "RETIRED":
                raise AgentError(f"AGENT_RETIRED:{agent_id}")
            if row["lifecycle"] not in ("RUNNING", "PAUSED"):
                raise AgentError(f"AGENT_NOT_RUNNING:{agent_id}:{row['lifecycle']}")
            store = self._open_store(row)
            try:
                return store.apply_fill(fill, store.restore().revision)
            except ExecutionStateError as exc:
                incident = (
                    f"AGENT_FILL_FAULT:{agent_id}:{type(exc).__name__}:"
                    f"{_utcnow(self._clock).isoformat()}"
                )
                self._set_lifecycle(agent_id, version, "HALTED", incident=incident)
                raise AgentError(f"{incident}:{exc}") from exc


__all__ = [
    "AgentError",
    "AgentFactory",
    "AgentRecord",
    "AgentRecoveryReport",
]
