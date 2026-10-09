"""Separate shared-capital Portfolio Shadow (RW6-01).

Contract:
    PortfolioShadowService.create(manifest) -> PortfolioRun
    PortfolioShadowService.process_intents(intents, event=, mark_prices=, run_id=)
        -> (assessments, RuntimeStepResult)
    PortfolioShadowService.process(event, run_id=, mark_prices=) -> RuntimeStepResult
    PortfolioShadowService.compare_with_agents(run_id, agent_ids) -> ComparisonReport

Portfolio Shadow is *not* a tournament: selected immutable candidates share one
simulated wallet, one risk authority and one arbitration policy. Isolated
forward-shadow agents (RW5-01) are only read, never written.

Guarantees:
- RW6-01-AC0: simultaneous intents are arbitrated against one cash pool and one
  reservation ledger, so they cannot overspend shared cash.
- RW6-01-AC1: overlapping pair owners reject at manifest validation; same-pair
  contention resolves by the PM-08 stable key (priority, strategy id, intent id).
- RW6-01-AC2: delivery order of same-event intents cannot change allocation.
- RW6-01-AC3: this service never calls an AgentFactory mutator.
- RW6-01-AC4: candidate attribution reconciles once to the shared ledger.
- RW6-01-AC5/AC6/AC7: production replay, tournament rejection, workload fingerprint.

Accounting is delegated to the PM-08 ``SharedAllocationManager`` and
``PortfolioState``; this module adds no second allocator. Fills are simulated
deterministically at the event mark for marketable limit orders; anything else
stays a durable reservation. No venue, credential or network access exists here.
"""

from __future__ import annotations

import decimal
import hashlib
import json
import platform
import sqlite3
import threading
from collections.abc import Callable, Iterable, Mapping, Sequence
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from typing import TYPE_CHECKING, Any

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from indodax_lab.backtest.costs import OrderSide
from indodax_lab.contracts.decision import SignalIntent
from indodax_lab.contracts.identity import ArtifactRef
from indodax_lab.execution.state_store import RuntimeStepResult
from indodax_lab.paper.tournament_service import ComparisonReport, TournamentService
from indodax_lab.portfolio.allocation import (
    AllocationAssessment,
    AllocationPolicy,
    SharedAllocationManager,
)
from indodax_lab.portfolio.constructor import PortfolioPosition, PortfolioState

if TYPE_CHECKING:
    from indodax_lab.paper.agents import AgentFactory

__all__ = [
    "OverlappingPairOwnerError",
    "PortfolioRun",
    "PortfolioShadowError",
    "PortfolioShadowManifest",
    "PortfolioShadowService",
    "QualificationEligibility",
    "ReconciliationReport",
    "TournamentCannotQualifyError",
    "WorkloadFingerprint",
]

_ZERO = Decimal("0")


# ---------------------------------------------------------------------------
# Errors
# ---------------------------------------------------------------------------


class PortfolioShadowError(ValueError):
    """Base error for portfolio shadow rejections."""


class OverlappingPairOwnerError(PortfolioShadowError):
    """Raised when one pair has more than one declared owner."""


class TournamentCannotQualifyError(PortfolioShadowError):
    """Raised when independent tournament evidence is offered as shared-capital proof."""


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _canon(value: Any) -> bytes:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), default=str).encode()


def _sha(value: Any) -> str:
    return hashlib.sha256(_canon(value)).hexdigest()


def _finite_decimal(value: Any, name: str) -> Decimal:
    try:
        dec = Decimal(str(value))
    except (decimal.InvalidOperation, ValueError) as exc:
        raise ValueError(f"INVALID_DECIMAL:{name}") from exc
    if not dec.is_finite():
        raise ValueError(f"INVALID_DECIMAL:{name}")
    return dec


def _ensure_utc(value: datetime, name: str) -> datetime:
    if value.tzinfo is None or value.utcoffset() != timedelta(0):
        raise PortfolioShadowError(f"UTC_TIMEZONE_AWARE_REQUIRED:{name}")
    return value


def _marketable(side: OrderSide, limit: Decimal | None, mark: Decimal) -> bool:
    if limit is None:
        return True
    if side == OrderSide.BUY:
        return mark <= limit
    return mark >= limit


# ---------------------------------------------------------------------------
# Models
# ---------------------------------------------------------------------------


class PortfolioShadowManifest(BaseModel):
    """Immutable selection of candidates, shared capital and arbitration policy."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    manifest_id: str
    candidate_refs: tuple[ArtifactRef, ...]
    initial_shared_cash: Decimal
    allocation_policy: AllocationPolicy
    namespace_id: str
    valuation_currency: str = "IDR"
    estimated_fee_rate: Decimal = Decimal("0.003")
    fee_precision: int = Field(default=0, ge=0)
    quantity_precision: int = Field(default=8, ge=0)
    max_mark_age_seconds: int = Field(default=120, gt=0)

    @field_validator("manifest_id", "namespace_id")
    @classmethod
    def _require_identity(cls, value: str) -> str:
        text = value.strip()
        if not text:
            raise ValueError("PORTFOLIO_SHADOW_IDENTITY_REQUIRED")
        return text

    @field_validator("initial_shared_cash", "estimated_fee_rate", mode="before")
    @classmethod
    def _parse_decimal(cls, value: Any, info: Any) -> Decimal:
        dec = _finite_decimal(value, str(info.field_name))
        if info.field_name == "initial_shared_cash" and dec <= _ZERO:
            raise ValueError("INITIAL_SHARED_CASH_MUST_BE_POSITIVE")
        if info.field_name == "estimated_fee_rate" and not (_ZERO <= dec < Decimal("1")):
            raise ValueError("ESTIMATED_FEE_RATE_OUT_OF_RANGE")
        return dec

    @model_validator(mode="after")
    def _validate_manifest(self) -> PortfolioShadowManifest:
        if not self.candidate_refs:
            raise ValueError("CANDIDATE_SET_REQUIRED")
        ids = [ref.id for ref in self.candidate_refs]
        if len(ids) != len(set(ids)):
            raise ValueError("DUPLICATE_CANDIDATE_IN_PORTFOLIO")
        # Production-compatible qualification: one owner per pair, checked here
        # again so a policy object that bypassed its own validation cannot enter.
        owned = [pair.strip().lower() for pair, _ in self.allocation_policy.pair_owners]
        if len(owned) != len(set(owned)):
            raise OverlappingPairOwnerError(
                "OVERLAPPING_PAIR_OWNERS: a pair may have exactly one declared owner"
            )
        if not self.allocation_policy.is_qualified:
            raise ValueError("POLICY_QUALIFICATION_REQUIRED")
        if not self.allocation_policy.cash_flow_rule_reviewed:
            raise ValueError("UNREVIEWED_CASH_FLOW_RULES")
        return self

    @property
    def candidate_set(self) -> tuple[str, ...]:
        return tuple(sorted(ref.id for ref in self.candidate_refs))


class PortfolioRun(BaseModel):
    """Read model of one shared-capital run; the service store is authoritative."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    run_id: str
    manifest_id: str
    namespace_id: str
    manifest_digest: str
    candidate_set: tuple[str, ...]
    initial_cash: Decimal
    cash_balance: Decimal
    reserved_cash: Decimal
    available_cash: Decimal
    realized_pnl: Decimal
    revision: int
    status: str = "ACTIVE"


class ReconciliationReport(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    run_id: str
    reconciled: bool
    findings: tuple[str, ...] = ()
    positions: tuple[dict[str, Any], ...] = ()
    candidate_attributions: dict[str, dict[str, Any]] = Field(default_factory=dict)
    initial_cash: Decimal
    realized_pnl: Decimal
    total_cash: Decimal
    reserved_cash: Decimal
    total_positions_cost_basis: Decimal
    revision: int


class WorkloadFingerprint(BaseModel):
    """Qualification workload record; host capacity is never invented."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    run_id: str
    candidate_set: tuple[str, ...]
    feature_trigger_count: int
    persistence_event_count: int
    fingerprint_sha256: str
    measured_host_artifact: dict[str, Any]


class QualificationEligibility(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    run_id: str
    eligible: bool
    reasons: tuple[str, ...] = ()
    contention_events: int = 0
    disclaimer: str = (
        "NO_DEPLOYMENT_AUTHORITY: eligibility is evidence bookkeeping, not release activation."
    )


# ---------------------------------------------------------------------------
# Service
# ---------------------------------------------------------------------------

CandidateEvaluator = Callable[[Any, PortfolioState], Sequence[SignalIntent]]


class PortfolioShadowService:
    """Single-writer shared-capital shadow over the PM-08 allocation authority."""

    def __init__(
        self,
        *,
        root: Path | str,
        agent_factory: AgentFactory | None = None,
        candidate_evaluators: Mapping[str, CandidateEvaluator] | None = None,
        clock: Callable[[], datetime] | None = None,
    ) -> None:
        self._root = Path(root)
        self._root.mkdir(parents=True, exist_ok=True)
        self._agent_factory = agent_factory
        self._evaluators = dict(candidate_evaluators or {})
        self._clock = clock or (lambda: datetime.now(UTC))
        self._lock = threading.RLock()
        self._conn = sqlite3.connect(
            str(self._root / "portfolio_shadow.sqlite"),
            timeout=30.0,
            check_same_thread=False,
        )
        self._conn.row_factory = sqlite3.Row
        self._conn.execute("PRAGMA journal_mode=WAL")
        self._conn.execute("PRAGMA synchronous=FULL")
        with self._lock, self._conn:
            self._conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS runs (
                    run_id TEXT PRIMARY KEY,
                    manifest_id TEXT NOT NULL UNIQUE,
                    namespace_id TEXT NOT NULL UNIQUE,
                    manifest_json TEXT NOT NULL,
                    manifest_digest TEXT NOT NULL,
                    state_json TEXT NOT NULL,
                    revision INTEGER NOT NULL,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS events (
                    run_id TEXT NOT NULL,
                    event_id TEXT NOT NULL,
                    payload_digest TEXT NOT NULL,
                    result_json TEXT NOT NULL,
                    revision INTEGER NOT NULL,
                    PRIMARY KEY (run_id, event_id)
                );
                CREATE TABLE IF NOT EXISTS journal (
                    seq INTEGER PRIMARY KEY AUTOINCREMENT,
                    run_id TEXT NOT NULL,
                    kind TEXT NOT NULL,
                    ref TEXT NOT NULL,
                    revision INTEGER NOT NULL
                );
                """
            )
        # Read-only comparison helper; never persists and never mutates agents.
        self._tournament = TournamentService(agent_factory=agent_factory)

    # -- create ---------------------------------------------------------------

    def create(self, manifest: PortfolioShadowManifest) -> PortfolioRun:
        digest = _sha(json.loads(manifest.model_dump_json()))
        run_id = f"psr_{digest[:16]}"
        with self._lock:
            row = self._conn.execute(
                "SELECT manifest_digest FROM runs WHERE run_id = ?", (run_id,)
            ).fetchone()
            if row is not None:
                return self.get_run(run_id)  # identical manifest: idempotent
            if self._conn.execute(
                "SELECT 1 FROM runs WHERE manifest_id = ?", (manifest.manifest_id,)
            ).fetchone():
                raise PortfolioShadowError(f"MANIFEST_ID_CONFLICT:{manifest.manifest_id}")
            if self._conn.execute(
                "SELECT 1 FROM runs WHERE namespace_id = ?", (manifest.namespace_id,)
            ).fetchone():
                raise PortfolioShadowError(f"NAMESPACE_CONFLICT:{manifest.namespace_id}")

            portfolio = PortfolioState(
                valuation_currency=manifest.valuation_currency,
                cash_balance=manifest.initial_shared_cash,
                revision=0,
            )
            snap = {
                "portfolio": portfolio.model_dump(mode="json"),
                "risks": {},
                "attribution": {},
                "pending_limits": {},
                "mark_times": {},
                "realized_pnl": "0",
                "intent_ids": [],
                "last_sequence": {},
                "contention_events": 0,
            }
            now = self._clock().isoformat()
            with self._conn:
                self._conn.execute(
                    """
                    INSERT INTO runs (run_id, manifest_id, namespace_id, manifest_json,
                        manifest_digest, state_json, revision, created_at, updated_at)
                    VALUES (?, ?, ?, ?, ?, ?, 0, ?, ?)
                    """,
                    (
                        run_id,
                        manifest.manifest_id,
                        manifest.namespace_id,
                        manifest.model_dump_json(),
                        digest,
                        json.dumps(snap, sort_keys=True),
                        now,
                        now,
                    ),
                )
                self._conn.execute(
                    "INSERT INTO journal (run_id, kind, ref, revision) VALUES (?, 'CREATE', ?, 0)",
                    (run_id, manifest.manifest_id),
                )
            return self.get_run(run_id)

    # -- read -----------------------------------------------------------------

    def _load(self, run_id: str) -> tuple[PortfolioShadowManifest, dict[str, Any], int, str]:
        row = self._conn.execute("SELECT * FROM runs WHERE run_id = ?", (run_id,)).fetchone()
        if row is None:
            raise KeyError(f"PORTFOLIO_RUN_NOT_FOUND:{run_id}")
        manifest = PortfolioShadowManifest.model_validate_json(row["manifest_json"])
        return manifest, json.loads(row["state_json"]), int(row["revision"]), row["manifest_digest"]

    def get_run(self, run_id: str) -> PortfolioRun:
        with self._lock:
            manifest, snap, revision, digest = self._load(run_id)
            state = PortfolioState.model_validate(snap["portfolio"])
            return PortfolioRun(
                run_id=run_id,
                manifest_id=manifest.manifest_id,
                namespace_id=manifest.namespace_id,
                manifest_digest=digest,
                candidate_set=manifest.candidate_set,
                initial_cash=manifest.initial_shared_cash,
                cash_balance=state.cash_balance,
                reserved_cash=state.reserved_cash,
                available_cash=state.available_cash,
                realized_pnl=Decimal(snap["realized_pnl"]),
                revision=revision,
            )

    def portfolio_state(self, run_id: str) -> PortfolioState:
        """Read-only copy of the run's shared book: cash, positions, reservations, marks."""
        with self._lock:
            _manifest, snap, _revision, _digest = self._load(run_id)
        return PortfolioState.model_validate(snap["portfolio"])

    def list_runs(self) -> list[PortfolioRun]:
        with self._lock:
            rows = self._conn.execute(
                "SELECT run_id FROM runs ORDER BY created_at ASC"
            ).fetchall()
            return [self.get_run(row["run_id"]) for row in rows]

    # -- processing -----------------------------------------------------------


    def process(
        self,
        event: Any,
        *,
        run_id: str,
        mark_prices: Mapping[str, Decimal] | None = None,
    ) -> RuntimeStepResult:
        """Collect same-event proposals from registered candidates, then arbitrate once."""
        with self._lock:
            _manifest, snap, _rev, _digest = self._load(run_id)
            state = PortfolioState.model_validate(snap["portfolio"])
        proposals: list[SignalIntent] = []
        for candidate_id in sorted(self._evaluators):
            proposals.extend(self._evaluators[candidate_id](event, state))
        if mark_prices is None:
            close = getattr(getattr(event, "observation", None), "close", None)
            if close is None:
                raise PortfolioShadowError("MARKS_REQUIRED: event carries no close price")
            mark_prices = {str(event.pair): close}
        _assessments, step = self.process_intents(
            proposals, event=event, mark_prices=mark_prices, run_id=run_id
        )
        return step

    def process_intents(
        self,
        intents: Iterable[SignalIntent],
        *,
        event: Any,
        mark_prices: Mapping[str, Decimal],
        run_id: str,
    ) -> tuple[tuple[AllocationAssessment, ...], RuntimeStepResult]:
        """Arbitrate all same-event intents against one shared ledger, then commit once."""
        batch = tuple(intents)
        with self._lock:
            manifest, snap, revision, _digest = self._load(run_id)

            marks = self._normalize_marks(mark_prices)
            payload_digest = _sha(
                {
                    "event_id": event.event_id,
                    "feed_id": event.feed_id,
                    "sequence": event.sequence,
                    "marks": {k: str(v) for k, v in sorted(marks.items())},
                    "intents": sorted(
                        (it.model_dump(mode="json") for it in batch),
                        key=lambda d: str(d.get("intent_id")),
                    ),
                }
            )
            prior = self._conn.execute(
                "SELECT payload_digest, result_json FROM events WHERE run_id = ? AND event_id = ?",
                (run_id, event.event_id),
            ).fetchone()
            if prior is not None:
                if prior["payload_digest"] != payload_digest:
                    raise PortfolioShadowError(f"EVENT_ID_CONFLICT:{event.event_id}")
                return self._decode_result(prior["result_json"])  # replay: no new effect

            evaluation_time = _ensure_utc(event.available_at, "event.available_at")
            last_seq = snap["last_sequence"].get(event.feed_id)
            if last_seq is not None and event.sequence <= last_seq:
                raise PortfolioShadowError(
                    f"EVENT_SEQUENCE_REGRESSION:{event.feed_id}:{event.sequence}<={last_seq}"
                )
            ids = [it.intent_id for it in batch]
            if len(ids) != len(set(ids)):
                raise PortfolioShadowError("DUPLICATE_INTENT_ID_IN_BATCH")

            policy = manifest.allocation_policy
            manager = SharedAllocationManager(
                active_policy=policy,
                initial_equity=manifest.initial_shared_cash,
                start_time=evaluation_time,
                position_risks={k: Decimal(v) for k, v in snap["risks"].items()},
            )
            state = PortfolioState.model_validate(snap["portfolio"])
            merged_marks = {**state.mark_prices_by_pair, **marks}
            state = state.model_copy(update={"mark_prices": tuple(sorted(merged_marks.items()))})
            mark_times = dict(snap["mark_times"])
            for pair in marks:
                mark_times[pair] = evaluation_time.isoformat()
            mark_timestamps = {p: datetime.fromisoformat(t) for p, t in mark_times.items()}
            max_age = timedelta(seconds=manifest.max_mark_age_seconds)

            fills: list[str] = []
            state = self._settle_pending(manager, state, snap, merged_marks, fills)

            eligible, rejected = self._prefilter(batch, manifest, snap, evaluation_time, state)

            priorities = policy.priority_map

            def key(it: SignalIntent) -> tuple[int, str, str]:
                return (-priorities.get(it.strategy_id, 0), it.strategy_id, it.intent_id)

            assessments: list[AllocationAssessment] = []
            contested = False
            # Exits are arbitrated before entries so a same-pair entry can never
            # starve an exit; each group is order-independent (sorted key).
            for side in (OrderSide.SELL, OrderSide.BUY):
                group = sorted((it for it in eligible if it.side == side), key=key)
                winners: dict[str, SignalIntent] = {}
                for it in group:
                    pair = it.pair.lower()
                    if pair not in winners:
                        winners[pair] = it
                    else:
                        contested = True
                        rejected.append(
                            self._reject(
                                it,
                                state,
                                "SAME_PAIR_CONTENTION_LOST",
                                f"Lost same-pair arbitration to {winners[pair].strategy_id}",
                            )
                        )
                ordered = sorted(winners.values(), key=key)
                if not ordered:
                    continue
                results, state = manager.allocate_batch(
                    ordered,
                    state,
                    evaluation_time,
                    estimated_fee_rate=manifest.estimated_fee_rate,
                    fee_precision=manifest.fee_precision,
                    quantity_precision=manifest.quantity_precision,
                    mark_timestamps=mark_timestamps,
                    max_mark_age=max_age,
                )
                assessments.extend(results)
                by_id = {it.intent_id: it for it in ordered}
                for assessment in results:
                    if not assessment.approved:
                        continue
                    intent = by_id[assessment.intent_id]
                    reservation = next(
                        r for r in state.reservations if r.order_id == assessment.intent_id
                    )
                    limit = None if intent.limit_price is None else Decimal(str(intent.limit_price))
                    if _marketable(reservation.side, limit, merged_marks[reservation.pair]):
                        state = self._fill(
                            manager, state, snap, reservation, merged_marks[reservation.pair]
                        )
                        fills.append(reservation.order_id)
                    else:
                        snap["pending_limits"][reservation.order_id] = str(limit)
                    snap["intent_ids"].append(assessment.intent_id)

            rejected.sort(key=lambda a: (a.strategy_id, a.intent_id))
            all_assessments = tuple(assessments) + tuple(rejected)
            if contested or len(eligible) >= 2:
                snap["contention_events"] += 1

            snap["portfolio"] = state.model_dump(mode="json")
            snap["risks"] = {k: str(v) for k, v in manager.position_risks.items() if v > _ZERO}
            snap["mark_times"] = mark_times
            snap["last_sequence"][event.feed_id] = event.sequence
            new_revision = revision + 1
            step = {
                "event_id": event.event_id,
                "envelope_id": f"env_{run_id}_{event.event_id}",
                "namespace": manifest.namespace_id,
                "status": "ACKNOWLEDGED",
                "cursor": f"{event.feed_id}:{event.sequence}",
                "revision": new_revision,
            }
            result_json = json.dumps(
                {
                    "assessments": [a.model_dump(mode="json") for a in all_assessments],
                    "step": step,
                },
                sort_keys=True,
            )
            # One transaction: state, event record and journal commit together or
            # not at all; nothing is acknowledged before the commit succeeds.
            with self._conn:
                updated = self._conn.execute(
                    """
                    UPDATE runs SET state_json = ?, revision = ?, updated_at = ?
                    WHERE run_id = ? AND revision = ?
                    """,
                    (
                        json.dumps(snap, sort_keys=True),
                        new_revision,
                        self._clock().isoformat(),
                        run_id,
                        revision,
                    ),
                )
                if updated.rowcount != 1:
                    raise PortfolioShadowError(f"RUN_REVISION_CONFLICT:{run_id}")
                self._conn.execute(
                    """
                    INSERT INTO events (run_id, event_id, payload_digest, result_json, revision)
                    VALUES (?, ?, ?, ?, ?)
                    """,
                    (run_id, event.event_id, payload_digest, result_json, new_revision),
                )
                self._conn.execute(
                    "INSERT INTO journal (run_id, kind, ref, revision) VALUES (?, 'EVENT', ?, ?)",
                    (run_id, event.event_id, new_revision),
                )
                for order_id in fills:
                    self._conn.execute(
                        "INSERT INTO journal (run_id, kind, ref, revision) "
                        "VALUES (?, 'FILL', ?, ?)",
                        (run_id, order_id, new_revision),
                    )
            return all_assessments, RuntimeStepResult(**step)

    @staticmethod
    def _decode_result(
        result_json: str,
    ) -> tuple[tuple[AllocationAssessment, ...], RuntimeStepResult]:
        data = json.loads(result_json)
        assessments = tuple(AllocationAssessment.model_validate(a) for a in data["assessments"])
        return assessments, RuntimeStepResult(**data["step"])

    @staticmethod
    def _normalize_marks(mark_prices: Mapping[str, Decimal]) -> dict[str, Decimal]:
        marks: dict[str, Decimal] = {}
        for pair, price in mark_prices.items():
            dec = _finite_decimal(price, f"mark:{pair}")
            if dec <= _ZERO:
                raise PortfolioShadowError(f"INVALID_MARK_PRICE:{pair}")
            marks[str(pair).strip().lower()] = dec
        return marks

    @staticmethod
    def _reject(
        intent: SignalIntent, state: PortfolioState, code: str, reason: str
    ) -> AllocationAssessment:
        return AllocationAssessment(
            approved=False,
            intent_id=intent.intent_id,
            strategy_id=intent.strategy_id,
            pair=intent.pair,
            side=intent.side,
            reason_code=code,
            rejection_reason=reason,
            portfolio_revision=state.revision,
        )

    def _prefilter(
        self,
        batch: Sequence[SignalIntent],
        manifest: PortfolioShadowManifest,
        snap: dict[str, Any],
        evaluation_time: datetime,
        state: PortfolioState,
    ) -> tuple[list[SignalIntent], list[AllocationAssessment]]:
        candidates = set(manifest.candidate_set)
        processed = set(snap["intent_ids"])
        eligible: list[SignalIntent] = []
        rejected: list[AllocationAssessment] = []
        for it in batch:
            pair = it.pair.lower()
            if it.strategy_id not in candidates:
                rejected.append(
                    self._reject(it, state, "CANDIDATE_NOT_IN_PORTFOLIO", "Strategy not selected")
                )
            elif it.intent_id in processed:
                rejected.append(
                    self._reject(it, state, "DUPLICATE_INTENT_ID", "Intent already allocated")
                )
            elif _ensure_utc(it.decision_ts, "intent.decision_ts") > evaluation_time:
                rejected.append(
                    self._reject(
                        it, state, "INTENT_FROM_FUTURE", "decision_ts is after event availability"
                    )
                )
            elif (
                it.side == OrderSide.SELL
                and Decimal(
                    snap["attribution"].get(it.strategy_id, {}).get(pair, {}).get("qty", "0")
                )
                <= _ZERO
            ):
                rejected.append(
                    self._reject(
                        it,
                        state,
                        "NO_ATTRIBUTED_POSITION",
                        "Strategy holds no attributed quantity on this pair",
                    )
                )
            else:
                eligible.append(it)
        return eligible, rejected

    # -- fills / attribution ----------------------------------------------------

    def _settle_pending(
        self,
        manager: SharedAllocationManager,
        state: PortfolioState,
        snap: dict[str, Any],
        marks: Mapping[str, Decimal],
        fills: list[str],
    ) -> PortfolioState:
        for reservation in sorted(state.reservations, key=lambda r: r.order_id):
            raw = snap["pending_limits"].get(reservation.order_id)
            mark = marks.get(reservation.pair)
            if raw is None or mark is None:
                continue
            limit = None if raw == "None" else Decimal(raw)
            if _marketable(reservation.side, limit, mark):
                state = self._fill(manager, state, snap, reservation, mark)
                snap["pending_limits"].pop(reservation.order_id, None)
                fills.append(reservation.order_id)
        return state

    def _fill(
        self,
        manager: SharedAllocationManager,
        state: PortfolioState,
        snap: dict[str, Any],
        reservation: Any,
        price: Decimal,
    ) -> PortfolioState:
        pair = reservation.pair.lower()
        strategy = reservation.strategy_id
        qty = reservation.remaining_qty
        fee = reservation.reserved_fee
        old_pos = state.positions_by_pair.get(pair)
        old_qty = old_pos.base_qty if old_pos else _ZERO
        risk_before = manager.position_risks.get(pair, _ZERO)
        new_state = manager.apply_fill(
            state, order_id=reservation.order_id, filled_qty=qty, fill_price=price, fee=fee
        )
        rows = snap["attribution"].setdefault(strategy, {})
        row = rows.get(pair, {"qty": "0", "cost_basis": "0"})
        s_qty, s_cost = Decimal(row["qty"]), Decimal(row["cost_basis"])

        if reservation.side == OrderSide.BUY:
            rows[pair] = {"qty": str(s_qty + qty), "cost_basis": str(s_cost + qty * price + fee)}
            return new_state

        if qty > s_qty:
            raise PortfolioShadowError(f"ATTRIBUTION_OVERSELL:{strategy}:{pair}")
        with decimal.localcontext() as ctx:
            ctx.prec = 60
            removed = s_cost * qty / s_qty
            keep_risk = risk_before * (old_qty - qty) / old_qty if old_qty > _ZERO else _ZERO
        rows[pair] = {"qty": str(s_qty - qty), "cost_basis": str(s_cost - removed)}
        if s_qty - qty <= _ZERO:
            rows.pop(pair, None)
        if keep_risk > _ZERO:
            manager.position_risks[pair] = keep_risk
        else:
            manager.position_risks.pop(pair, None)
        assert old_pos is not None  # attribution guard guarantees a held position
        positions = tuple(
            PortfolioPosition(
                pair=p.pair, base_qty=p.base_qty, cost_basis=old_pos.cost_basis - removed
            )
            if p.pair.lower() == pair
            else p
            for p in new_state.positions
        )
        snap["realized_pnl"] = str(Decimal(snap["realized_pnl"]) + (qty * price - fee) - removed)
        return new_state.model_copy(update={"positions": positions})

    # -- reconcile --------------------------------------------------------------

    def reconcile(self, run_id: str) -> ReconciliationReport:
        """Check that attributed candidate totals equal the shared ledger exactly once."""
        with self._lock:
            manifest, snap, revision, _digest = self._load(run_id)
            state = PortfolioState.model_validate(snap["portfolio"])
        findings: list[str] = []
        held = {p.pair.lower(): p for p in state.positions if p.base_qty > _ZERO}
        cost_total = sum((p.cost_basis for p in held.values()), _ZERO)
        realized = Decimal(snap["realized_pnl"])
        if state.cash_balance + cost_total != manifest.initial_shared_cash + realized:
            findings.append(
                "CASH_LEDGER_MISMATCH: cash plus open cost basis differs from "
                "initial capital plus realized P&L"
            )

        attributions: dict[str, dict[str, Any]] = {
            cid: {"positions": {}} for cid in manifest.candidate_set
        }
        per_pair_qty: dict[str, Decimal] = {}
        per_pair_cost: dict[str, Decimal] = {}
        for strategy, rows in snap["attribution"].items():
            bucket = attributions.setdefault(strategy, {"positions": {}})
            for pair, row in rows.items():
                bucket["positions"][pair] = {
                    "base_qty": Decimal(row["qty"]),
                    "cost_basis": Decimal(row["cost_basis"]),
                }
                per_pair_qty[pair] = per_pair_qty.get(pair, _ZERO) + Decimal(row["qty"])
                per_pair_cost[pair] = per_pair_cost.get(pair, _ZERO) + Decimal(row["cost_basis"])
        for pair in sorted(set(held) | set(per_pair_qty)):
            pos = held.get(pair)
            if pos is None or per_pair_qty.get(pair, _ZERO) != pos.base_qty:
                findings.append(f"ATTRIBUTION_QTY_MISMATCH:{pair}")
            elif per_pair_cost.get(pair, _ZERO) != pos.cost_basis:
                findings.append(f"ATTRIBUTION_COST_MISMATCH:{pair}")

        return ReconciliationReport(
            run_id=run_id,
            reconciled=not findings,
            findings=tuple(findings),
            positions=tuple(
                {"pair": p.pair, "base_qty": p.base_qty, "cost_basis": p.cost_basis}
                for _, p in sorted(held.items())
            ),
            candidate_attributions=attributions,
            initial_cash=manifest.initial_shared_cash,
            realized_pnl=realized,
            total_cash=state.cash_balance,
            reserved_cash=state.reserved_cash,
            total_positions_cost_basis=cost_total,
            revision=revision,
        )

    # -- comparison / qualification ------------------------------------------------

    def compare_with_agents(self, run_id: str, agent_ids: Sequence[str]) -> ComparisonReport:
        """Describe shared vs isolated results with the capital basis disclosed.

        Isolated agents own separate virtual wallets, so the comparison is never
        like-for-like: it is always flagged incomparable for qualification.
        """
        with self._lock:
            manifest, _snap, _rev, _digest = self._load(run_id)
        report = self._tournament.compare(list(agent_ids))
        reasons = list(report.incompatibility_reasons)
        reasons.append(
            "SHARED_CAPITAL_CONTENTION_REQUIRED: isolated agents own separate wallets; "
            "aggregate contention cannot be inferred from independent results"
        )
        agent_capital = sorted({str(p.capital) for p in report.policies})
        reasons.append(
            f"CAPITAL_BASIS_DISCLOSED: shared={manifest.initial_shared_cash} "
            f"isolated={agent_capital}"
        )
        if any(Decimal(c) != manifest.initial_shared_cash for c in agent_capital):
            reasons.append("INCOMPATIBLE_CAPITAL_BASIS: shared and isolated capital differ")
        if self._agent_factory is None:
            reasons.append("AGENT_REGISTRY_UNAVAILABLE: agent identity was not verified")
        else:
            for agent_id in agent_ids:
                try:
                    self._agent_factory.get(agent_id)
                except Exception:
                    reasons.append(f"AGENT_UNKNOWN:{agent_id}")
        subject_candidates = tuple(sorted(row.candidate_id for row in report.metric_rows))
        if subject_candidates != manifest.candidate_set:
            reasons.append("CANDIDATE_SET_DIFFERS: agents do not match the shared candidate set")
        return report.model_copy(
            update={"comparable": False, "incompatibility_reasons": tuple(reasons)}
        )

    def verify_qualification_eligibility(
        self, run_id: str, *, tournament_report: ComparisonReport | None = None
    ) -> QualificationEligibility:
        """Shared-capital qualification needs shared-run contention evidence only."""
        if tournament_report is not None:
            raise TournamentCannotQualifyError(
                "TOURNAMENT_CANNOT_QUALIFY_SHARED_CONTENTION: independent per-agent "
                "outcomes are not evidence of shared-capital arbitration"
            )
        with self._lock:
            manifest, snap, _rev, _digest = self._load(run_id)
        contention = int(snap["contention_events"])
        reasons: list[str] = []
        if contention < 1:
            reasons.append("NO_SHARED_CONTENTION_EVIDENCE")
        if not self.reconcile(run_id).reconciled:
            reasons.append("SHARED_LEDGER_NOT_RECONCILED")
        return QualificationEligibility(
            run_id=run_id,
            eligible=not reasons,
            reasons=tuple(reasons),
            contention_events=contention,
        )

    # -- capacity -------------------------------------------------------------------

    def get_workload_fingerprint(self, run_id: str) -> WorkloadFingerprint:
        with self._lock:
            manifest, _snap, _rev, digest = self._load(run_id)
            triggers = self._conn.execute(
                "SELECT COUNT(*) AS n FROM events WHERE run_id = ?", (run_id,)
            ).fetchone()["n"]
            persisted = self._conn.execute(
                "SELECT COUNT(*) AS n FROM journal WHERE run_id = ?", (run_id,)
            ).fetchone()["n"]
        candidate_set = manifest.candidate_set
        return WorkloadFingerprint(
            run_id=run_id,
            candidate_set=candidate_set,
            feature_trigger_count=int(triggers),
            persistence_event_count=int(persisted),
            fingerprint_sha256=_sha(
                {
                    "manifest_digest": digest,
                    "candidate_set": candidate_set,
                    "feature_trigger_count": int(triggers),
                    "persistence_event_count": int(persisted),
                }
            ),
            # Descriptive only and excluded from the hash: no host capacity is
            # asserted; a measured artifact must come from the target host.
            measured_host_artifact={
                "status": "NOT_MEASURED_ON_TARGET_HOST",
                "reason": "offline service run; ASUS capacity is not established by this record",
                "python": platform.python_version(),
            },
        )
