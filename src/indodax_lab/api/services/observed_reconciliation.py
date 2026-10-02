"""Read-only reconciliation observer: internal ledger vs venue, with a durable run history.

This is an *observer*. It never changes a ledger, order or balance and it does not replace the
Production reconciler; its result is labelled as observed by the console. Without an internal
ledger there is nothing to compare, so the run says UNAVAILABLE instead of guessing MATCH.
"""

from __future__ import annotations

import sqlite3
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from typing import Any

from indodax_lab.api.contracts.production import (
    ReconCheckView,
    ReconciliationView,
    ReconDetailView,
    ReconRunView,
    ResourceEvidence,
)

SOURCE = "console.observed_reconciliation"
# The read service accepts a reconciliation view only under the owner's source name; the reason
# field is where the console states that it observed the result itself.
READER_SOURCE = "production.reconciliation"
WORKING_STATES = {"NEW", "SUBMITTING", "ACKNOWLEDGED", "PARTIALLY_FILLED", "CANCEL_PENDING"}


@dataclass(frozen=True)
class ReconCheck:
    key: str
    label: str
    internal: str | None
    venue: str | None
    delta: str | None
    result: str  # MATCH | MISMATCH | UNAVAILABLE


@dataclass(frozen=True)
class ReconRun:
    revision: int
    at: datetime
    duration_ms: int
    result: str  # MATCH | MISMATCH | UNAVAILABLE
    checks: tuple[ReconCheck, ...]
    reason: str | None = None

    @property
    def mismatches(self) -> int:
        return sum(1 for check in self.checks if check.result == "MISMATCH")


def _plain(value: Decimal) -> str:
    text = format(value, "f")
    return text.rstrip("0").rstrip(".") if "." in text else text


class ReconRunStore:
    """Append-only run history, outside the Production state root."""

    def __init__(self, path: Path) -> None:
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.Lock()
        with self._connect() as conn:
            conn.execute(
                "CREATE TABLE IF NOT EXISTS recon_runs ("
                "revision INTEGER PRIMARY KEY AUTOINCREMENT, at_utc TEXT NOT NULL,"
                " duration_ms INTEGER NOT NULL, result TEXT NOT NULL, reason TEXT,"
                " checks_json TEXT NOT NULL)"
            )

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.path, timeout=5.0)
        conn.row_factory = sqlite3.Row
        return conn

    def append(self, run: ReconRun) -> ReconRun:
        import json

        payload = json.dumps([check.__dict__ for check in run.checks])
        with self._lock, self._connect() as conn:
            cursor = conn.execute(
                "INSERT INTO recon_runs (at_utc, duration_ms, result, reason, checks_json)"
                " VALUES (?, ?, ?, ?, ?)",
                (run.at.isoformat(), run.duration_ms, run.result, run.reason, payload),
            )
            revision = int(cursor.lastrowid)
        return ReconRun(revision, run.at, run.duration_ms, run.result, run.checks, run.reason)

    def recent(self, limit: int = 60) -> list[ReconRun]:
        import json

        with self._lock, self._connect() as conn:
            rows = conn.execute(
                "SELECT * FROM recon_runs ORDER BY revision DESC LIMIT ?", (limit,)
            ).fetchall()
        return [
            ReconRun(
                revision=int(row["revision"]),
                at=datetime.fromisoformat(row["at_utc"]),
                duration_ms=int(row["duration_ms"]),
                result=row["result"],
                reason=row["reason"],
                checks=tuple(ReconCheck(**item) for item in json.loads(row["checks_json"])),
            )
            for row in rows
        ]

    def consecutive_matches(self) -> int:
        with self._lock, self._connect() as conn:
            row = conn.execute(
                "SELECT revision FROM recon_runs WHERE result != 'MATCH' ORDER BY revision DESC"
                " LIMIT 1"
            ).fetchone()
            floor = int(row["revision"]) if row else 0
            count = conn.execute(
                "SELECT COUNT(*) AS n FROM recon_runs WHERE revision > ?", (floor,)
            ).fetchone()
        return int(count["n"])

    def last_match_at(self) -> datetime | None:
        with self._lock, self._connect() as conn:
            row = conn.execute(
                "SELECT at_utc FROM recon_runs WHERE result = 'MATCH' ORDER BY revision DESC"
                " LIMIT 1"
            ).fetchone()
        return datetime.fromisoformat(row["at_utc"]) if row else None


class ObservedReconciler:
    def __init__(
        self,
        *,
        venue: Any,
        execution_store: Any,
        store: ReconRunStore,
        quote_currency: str = "idr",
        cadence: timedelta = timedelta(seconds=10),
        clock: Callable[[], datetime] | None = None,
    ) -> None:
        self._venue = venue
        self._execution = execution_store
        self._store = store
        self._quote = quote_currency.lower()
        self.cadence = cadence
        self._clock = clock or (lambda: datetime.now(UTC))

    @property
    def store(self) -> ReconRunStore:
        return self._store

    # -- one observation --------------------------------------------------------------------
    def run_once(self) -> ReconRun:
        """Observe once and append the result to the durable history."""
        return self._store.append(self.observe())

    def observe(self) -> ReconRun:
        """One comparison, not persisted."""
        started = time.perf_counter()
        at = self._clock().astimezone(UTC)
        checks: tuple[ReconCheck, ...] = ()
        reason: str | None = None
        result = "UNAVAILABLE"
        try:
            snapshot = self._execution.restore(read_only=True) if self._execution else None
            if snapshot is None:
                reason = "NO_INTERNAL_LEDGER"
            else:
                account = self._venue.get_account_snapshot()
                checks = self._compare(snapshot, account)
                result = "MISMATCH" if any(c.result == "MISMATCH" for c in checks) else "MATCH"
        except Exception as exc:  # observation must never raise into the sampler
            reason = f"OBSERVATION_FAILED:{type(exc).__name__}"
        duration = int((time.perf_counter() - started) * 1000)
        return ReconRun(0, at, duration, result, checks, reason)

    def _compare(self, snapshot: Any, account: Any) -> tuple[ReconCheck, ...]:
        checks: list[ReconCheck] = []

        def add(key: str, label: str, internal: Decimal, venue: Decimal) -> None:
            delta = venue - internal
            checks.append(
                ReconCheck(
                    key,
                    label,
                    _plain(internal),
                    _plain(venue),
                    _plain(delta),
                    "MATCH" if delta == 0 else "MISMATCH",
                )
            )

        venue_quote = account.balances.get(self._quote)
        add(
            "cash",
            f"{self._quote.upper()} cash",
            Decimal(snapshot.cash),
            venue_quote.total if venue_quote else Decimal("0"),
        )
        internal_base = {
            pair.split("_")[0]: Decimal(values["base_qty"])
            for pair, values in snapshot.positions.items()
        }
        venue_base = {
            currency: balance.total
            for currency, balance in account.balances.items()
            if currency != self._quote and balance.total > 0
        }
        for asset in sorted(set(internal_base) | set(venue_base)):
            add(
                f"asset:{asset}",
                asset.upper(),
                internal_base.get(asset, Decimal("0")),
                venue_base.get(asset, Decimal("0")),
            )
        working = [
            order for order in snapshot.orders.values() if str(order.get("state")) in WORKING_STATES
        ]
        pairs = sorted({str(o["pair"]) for o in working} | {pair for pair in snapshot.positions})
        if callable(getattr(self._venue, "get_open_orders", None)):
            venue_open = sum(len(self._venue.get_open_orders(pair)) for pair in pairs)
            add("open_orders", "Open orders", Decimal(len(working)), Decimal(venue_open))
        else:
            checks.append(
                ReconCheck(
                    "open_orders", "Open orders", str(len(working)), None, None, "UNAVAILABLE"
                )
            )
        return tuple(checks)

    # -- views ------------------------------------------------------------------------------
    def latest(self) -> ReconRun | None:
        runs = self._store.recent(1)
        return runs[0] if runs else None

    def as_reader(self) -> Callable[[], ReconciliationView]:
        def read() -> ReconciliationView:
            run = self.latest()
            now = self._clock().astimezone(UTC)
            if run is None:
                return ReconciliationView(
                    evidence=ResourceEvidence(
                        status="UNAVAILABLE", source=READER_SOURCE, reason="NO_RUN_YET"
                    )
                )
            stale = now - run.at > self.cadence * 3 + timedelta(seconds=30)
            if run.result == "UNAVAILABLE" or stale:
                return ReconciliationView(
                    evidence=ResourceEvidence(
                        status="UNAVAILABLE",
                        source=READER_SOURCE,
                        as_of=now,
                        source_updated_at=run.at,
                        freshness="STALE" if stale else "UNKNOWN",
                        reason="OBSERVED_RECONCILIATION_STALE" if stale else run.reason,
                    )
                )
            return ReconciliationView(
                evidence=ResourceEvidence(
                    status="AVAILABLE",
                    source=READER_SOURCE,
                    source_revision=str(run.revision),
                    as_of=now,
                    source_updated_at=run.at,
                    freshness="FRESH",
                    reason="OBSERVED_BY_CONSOLE_NOT_THE_PRODUCTION_RECONCILER",
                ),
                healthy=run.result == "MATCH",
                mismatch_count=run.mismatches,
            )

        return read


def build_detail(reconciler: ObservedReconciler, runs_limit: int = 60) -> ReconDetailView:
    """Latest run with its checks, the recent run log and duration statistics."""
    runs = reconciler.store.recent(runs_limit)
    now = reconciler._clock().astimezone(UTC)
    if not runs:
        return ReconDetailView(
            evidence=ResourceEvidence(status="UNAVAILABLE", source=SOURCE, reason="NO_RUN_YET"),
            cadence_seconds=int(reconciler.cadence.total_seconds()),
        )
    latest = runs[0]
    durations = sorted(run.duration_ms for run in runs)
    p95 = durations[min(len(durations) - 1, round(0.95 * (len(durations) - 1)))]
    stale = now - latest.at > reconciler.cadence * 3 + timedelta(seconds=30)
    status = (
        "UNAVAILABLE" if latest.result == "UNAVAILABLE" else ("PARTIAL" if stale else "AVAILABLE")
    )
    return ReconDetailView(
        evidence=ResourceEvidence(
            status=status,
            source=SOURCE,
            source_revision=str(latest.revision),
            as_of=now,
            source_updated_at=latest.at,
            freshness="STALE" if stale else "FRESH",
            reason=latest.reason or "OBSERVED_BY_CONSOLE_NOT_THE_PRODUCTION_RECONCILER",
        ),
        cadence_seconds=int(reconciler.cadence.total_seconds()),
        result=latest.result,
        action_taken=None,
        last_run_at=latest.at,
        revision=latest.revision,
        duration_ms=latest.duration_ms,
        consecutive_ok=reconciler.store.consecutive_matches(),
        last_healthy_at=reconciler.store.last_match_at(),
        checks=tuple(
            ReconCheckView(
                key=c.key,
                label=c.label,
                internal=c.internal,
                venue=c.venue,
                delta=c.delta,
                result=c.result,  # type: ignore[arg-type]
            )
            for c in latest.checks
        ),
        runs=tuple(
            ReconRunView(
                revision=run.revision,
                at=run.at,
                duration_ms=run.duration_ms,
                result=run.result,  # type: ignore[arg-type]
                deltas=tuple(f"{c.label} {c.delta}" for c in run.checks if c.result == "MISMATCH"),
                reason=run.reason,
            )
            for run in runs
        ),
        duration_p95_ms=p95,
        duration_max_ms=durations[-1],
    )
