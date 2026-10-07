"""Shared capital allocation and stop risk sizing (PM-08).

Guarantees:
- PM-08-AC0: Concurrent strategy signals share available cash without fixed quotas.
- PM-08-AC1: Invalid risk or exposure limits and overlapping pair owners reject policy.
- PM-08-AC2: Filled exposure and pending reservations consume shared cash and risk once.
- PM-08-AC3: Missing stop stale marks or unavailable costs reject new entry.
- PM-08-AC4: Below-minimum rounded size rejects without rounding upward or tightening stop.
- PM-08-AC5: Risk or exposure limit reduction stops affected entry without forced sale.
- PM-08-AC6: Verified cash flows adjust risk baselines without hiding losses.
- PM-08-AC7: Priority and intent ordering reproduce identical allocation on replay.
- PM-08-AC8: Absolute drawdown allowance stays 100000; equality triggers durable close-out.
- PM-08-AC9: Missing required risk settings or unreviewed rules block activation.
- PM-08-AC10: Missing marks or exit costs block entry; peak valuation counts exit costs once.
- PM-08-AC11: Adjusted peak and drawdown breach survive restart and manual resume.
- PM-08-AC12: New risk period binds actual reconciled equity to immutable predecessor.
- PM-08-AC13: Enforce qualified defaults; pending risk transfers atomically on fills.
"""

from __future__ import annotations

import contextlib
import json
import logging
import sqlite3
import threading
import uuid
from collections.abc import Generator, Mapping, Sequence
from datetime import UTC, date, datetime, timedelta
from decimal import ROUND_DOWN, Decimal
from pathlib import Path
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from indodax_lab.backtest.costs import OrderSide
from indodax_lab.contracts.decision import SignalIntent
from indodax_lab.portfolio.constructor import (
    PendingReservation,
    PortfolioPosition,
    PortfolioState,
)

logger = logging.getLogger("indodax_lab.portfolio.allocation")


# ---------------------------------------------------------------------------
# Exceptions
# ---------------------------------------------------------------------------


class AllocationError(ValueError):
    """Base error for allocation policy and risk violations."""


class AllocationPolicyError(AllocationError):
    """Raised when an allocation policy is malformed, unreviewed, or invalid."""


class DrawdownBreachError(AllocationError):
    """Raised when peak equity floor drawdown breach prevents new operations."""


class PairOwnershipError(AllocationError):
    """Raised when an unauthorized strategy attempts to claim or trade a pair."""


class ReservationConflictError(AllocationError):
    """Raised when pending reservations conflict with available capacity."""


class RiskPeriodError(AllocationError):
    """Raised when risk period lifecycle invariants are violated."""


# ---------------------------------------------------------------------------
# Core Policy and Data Models
# ---------------------------------------------------------------------------


class AllocationPolicy(BaseModel):
    """Versioned immutable shared capital allocation and risk policy."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    policy_id: str
    version: str
    strategy_priorities: tuple[tuple[str, int], ...] = ()
    pair_owners: tuple[tuple[str, str], ...] = ()
    candidate_refs: tuple[str, ...] = ()
    max_risk_per_trade: Decimal = Field(default=Decimal("4000"))
    max_global_risk: Decimal = Field(default=Decimal("10000"))
    max_cluster_risk: Decimal = Field(default=Decimal("8000"))
    cluster_pairs: tuple[str, ...] = ("btc_idr", "eth_idr", "sol_idr")
    max_daily_loss: Decimal = Field(default=Decimal("15000"))
    max_pair_slots: int = Field(default=2, gt=0, strict=True)
    max_pair_exposure_fraction: Decimal = Field(default=Decimal("0.25"), gt=0, le=1)
    max_total_exposure_fraction: Decimal = Field(default=Decimal("0.50"), gt=0, le=1)
    absolute_drawdown_allowance: Decimal = Field(default=Decimal("100000"), gt=0)
    min_order_notional: Decimal = Field(default=Decimal("10000"), gt=0)
    capital_ceiling: Decimal | None = None
    is_qualified: bool = False
    cash_flow_rule_reviewed: bool = False

    @field_validator("policy_id", "version")
    @classmethod
    def require_policy_identity(cls, value: str) -> str:
        s = value.strip()
        if not s:
            raise ValueError("ALLOCATION_POLICY_IDENTITY_REQUIRED")
        return s

    @field_validator("strategy_priorities", mode="before")
    @classmethod
    def normalize_priorities(cls, value: Any) -> Any:
        if isinstance(value, Mapping):
            if any(type(priority) is not int for priority in value.values()):
                raise ValueError("INVALID_STRATEGY_PRIORITY_MAP")
            return tuple(sorted((str(key).strip(), priority) for key, priority in value.items()))
        if value is not None and any(
            not isinstance(item, (list, tuple)) or len(item) != 2 or type(item[1]) is not int
            for item in value
        ):
            raise ValueError("INVALID_STRATEGY_PRIORITY_MAP")
        return value

    @field_validator("pair_owners", mode="before")
    @classmethod
    def normalize_pair_owners(cls, value: Any) -> Any:
        if isinstance(value, Mapping):
            return tuple(sorted((str(p).strip().lower(), str(s).strip()) for p, s in value.items()))
        if value is not None:
            return tuple((str(item[0]).strip().lower(), str(item[1]).strip()) for item in value)
        return value

    @field_validator("cluster_pairs", mode="before")
    @classmethod
    def normalize_cluster_pairs(cls, value: Any) -> tuple[str, ...]:
        if isinstance(value, (list, tuple, set)):
            return tuple(sorted({str(p).strip().lower() for p in value}))
        return (str(value).strip().lower(),)

    @field_validator(
        "max_risk_per_trade",
        "max_global_risk",
        "max_cluster_risk",
        "max_daily_loss",
        "max_pair_exposure_fraction",
        "max_total_exposure_fraction",
        "absolute_drawdown_allowance",
        "min_order_notional",
        mode="before",
    )
    @classmethod
    def parse_positive_decimal(cls, value: Any, info: Any) -> Decimal:
        if value is None:
            raise ValueError(f"MISSING_REQUIRED_RISK_SETTING:{info.field_name}")
        dec = Decimal(str(value))
        if not dec.is_finite() or dec <= Decimal("0"):
            raise ValueError(f"INVALID_RISK_LIMIT:{info.field_name}")
        return dec

    @field_validator("capital_ceiling", mode="before")
    @classmethod
    def parse_optional_capital_ceiling(cls, value: Any) -> Decimal | None:
        if value is None:
            return None
        dec = Decimal(str(value))
        if not dec.is_finite() or dec <= Decimal("0"):
            raise ValueError("INVALID_CAPITAL_CEILING")
        return dec

    @model_validator(mode="after")
    def validate_policy_rules(self) -> AllocationPolicy:
        # Check overlapping / duplicate pair owners
        pairs = [p for p, _ in self.pair_owners]
        if len(pairs) != len(set(pairs)):
            raise ValueError(
                "OVERLAPPING_PAIR_OWNERS: duplicate or conflicting pair owner assignment"
            )

        # Check exposure fractions
        if self.max_pair_exposure_fraction <= Decimal(
            "0"
        ) or self.max_pair_exposure_fraction > Decimal("1"):
            raise ValueError("INVALID_EXPOSURE_LIMIT: max_pair_exposure_fraction must be in (0, 1]")
        if self.max_total_exposure_fraction <= Decimal(
            "0"
        ) or self.max_total_exposure_fraction > Decimal("1"):
            raise ValueError(
                "INVALID_EXPOSURE_LIMIT: max_total_exposure_fraction must be in (0, 1]"
            )

        return self

    @property
    def priority_map(self) -> dict[str, int]:
        return dict(self.strategy_priorities)

    @property
    def pair_owner_map(self) -> dict[str, str]:
        return dict(self.pair_owners)

    @property
    def cluster_pair_set(self) -> set[str]:
        return set(self.cluster_pairs)


class FloorBreachIntent(BaseModel):
    """Durable record of absolute peak equity floor breach (PM-08 to PM-09 contract)."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    breach_id: str
    period_id: str
    portfolio_revision: int
    adjusted_peak_equity: Decimal
    active_floor: Decimal
    evaluated_equity: Decimal
    drawdown_amount: Decimal
    breached_at_utc: datetime
    reason: str = "PEAK_EQUITY_FLOOR_BREACH"
    status: str = "ACTIVE"


class RiskPeriod(BaseModel):
    """Immutable governance record of a defined risk period."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    period_id: str
    predecessor_period_id: str | None = None
    policy_id: str
    release_ref: str | None = None
    initial_equity: Decimal
    initial_peak_equity: Decimal
    allowance: Decimal = Decimal("100000")
    portfolio_revision: int = 0
    actor: str
    reason: str
    request_id: str
    created_at_utc: datetime
    status: str = "ACTIVE"
    terminal_peak_equity: Decimal | None = None
    terminal_equity: Decimal | None = None
    realized_loss: Decimal = Decimal("0")


class PortfolioValuationReport(BaseModel):
    """Valuation report evaluating peak floor, exit costs once, and drawdowns."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    valuation_currency: str = "IDR"
    gross_equity: Decimal
    estimated_exit_costs: Decimal
    net_equity: Decimal
    adjusted_peak_equity: Decimal
    active_floor: Decimal
    peak_drawdown: Decimal
    peak_drawdown_fraction: Decimal
    floor_distance: Decimal
    is_floor_breached: bool
    daily_start_equity: Decimal
    daily_loss: Decimal
    is_daily_loss_breached: bool
    daily_stop_latched: bool = False
    total_verified_cash_flows: Decimal


class AllocationAssessment(BaseModel):
    """Result of central atomic capital arbitration and risk assessment."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    approved: bool
    intent_id: str
    strategy_id: str
    pair: str
    side: OrderSide
    approved_qty: Decimal = Decimal("0")
    approved_notional: Decimal = Decimal("0")
    reserved_fee: Decimal = Decimal("0")
    reserved_risk: Decimal = Decimal("0")
    reason_code: str
    rejection_reason: str | None = None
    portfolio_revision: int = 0


# ---------------------------------------------------------------------------
# J6-1 remaining risk at stop (Risk Policy v1.1, owner-delegated 2026-10-05)
# ---------------------------------------------------------------------------

#: J6-1 (P): cost allowance on notional.
COST_ALLOWANCE_RATE = Decimal("0.003")
#: J6-1 (P): slippage allowance on notional.
SLIPPAGE_ALLOWANCE_RATE = Decimal("0.005")


def remaining_risk_per_unit(entry_price: Decimal, current_stop: Decimal) -> Decimal:
    """Remaining risk per unit at the modeled stop (J6-1).

    ``max(entry - stop, 0) + 0.3% cost allowance + 0.5% slippage allowance``
    on notional. v1.2: the allowance is the floor, so a trailing stop at or
    above entry never yields negative risk. The stop is modeled, not a
    worst-case gap/outage.
    """
    entry = Decimal(str(entry_price))
    stop = Decimal(str(current_stop))
    stop_loss = max(entry - stop, Decimal("0"))
    return stop_loss + COST_ALLOWANCE_RATE * entry + SLIPPAGE_ALLOWANCE_RATE * entry


def recompute_trailing_risk(entry_price: Decimal, current_stop: Decimal) -> Decimal:
    """Recompute remaining risk from the CURRENT trailing stop each evaluation.

    Pure function: identical inputs always yield identical outputs and the
    inputs are never mutated. Callers pass the live trailing-stop level, so
    a tightened stop narrows the remaining risk (J6-1).
    """
    return remaining_risk_per_unit(Decimal(str(entry_price)), Decimal(str(current_stop)))


# ---------------------------------------------------------------------------
# Durable SQLite Store
# ---------------------------------------------------------------------------


class AllocationStore:
    """Durable SQLite storage for allocation policies, risk periods, and breach state."""

    def __init__(self, db_path: Path | str) -> None:
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        self._init_db()

    @contextlib.contextmanager
    def _connect(self) -> Generator[sqlite3.Connection, None, None]:
        conn = sqlite3.connect(str(self.db_path), timeout=30.0)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA journal_mode=WAL;")
        conn.execute("PRAGMA synchronous=FULL;")
        conn.execute("PRAGMA foreign_keys=ON;")
        try:
            with conn:
                yield conn
        finally:
            conn.close()

    def _init_db(self) -> None:
        with self._lock, self._connect() as conn:
            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS allocation_metadata (
                    key TEXT PRIMARY KEY,
                    value TEXT NOT NULL,
                    updated_at_utc TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS allocation_policies (
                    policy_id TEXT NOT NULL,
                    version TEXT NOT NULL,
                    policy_data_json TEXT NOT NULL,
                    is_active INTEGER NOT NULL DEFAULT 0,
                    activated_at_utc TEXT,
                    PRIMARY KEY (policy_id, version)
                );

                CREATE TABLE IF NOT EXISTS risk_periods (
                    period_id TEXT PRIMARY KEY,
                    predecessor_period_id TEXT,
                    policy_id TEXT NOT NULL,
                    release_ref TEXT,
                    initial_equity TEXT NOT NULL,
                    initial_peak_equity TEXT NOT NULL,
                    allowance TEXT NOT NULL,
                    portfolio_revision INTEGER NOT NULL,
                    actor TEXT NOT NULL,
                    reason TEXT NOT NULL,
                    request_id TEXT NOT NULL UNIQUE,
                    created_at_utc TEXT NOT NULL,
                    status TEXT NOT NULL,
                    terminal_equity TEXT,
                    terminal_peak_equity TEXT,
                    realized_loss TEXT NOT NULL DEFAULT '0',
                    data_json TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS floor_breach_intents (
                    breach_id TEXT PRIMARY KEY,
                    period_id TEXT NOT NULL,
                    portfolio_revision INTEGER NOT NULL,
                    adjusted_peak_equity TEXT NOT NULL,
                    active_floor TEXT NOT NULL,
                    evaluated_equity TEXT NOT NULL,
                    drawdown_amount TEXT NOT NULL,
                    breached_at_utc TEXT NOT NULL,
                    reason TEXT NOT NULL,
                    status TEXT NOT NULL,
                    data_json TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS cash_flows (
                    flow_id TEXT PRIMARY KEY,
                    amount TEXT NOT NULL,
                    flow_type TEXT NOT NULL,
                    timestamp_utc TEXT NOT NULL,
                    evidence_ref TEXT NOT NULL,
                    actor TEXT NOT NULL,
                    reason TEXT NOT NULL,
                    currency TEXT NOT NULL DEFAULT 'IDR',
                    valuation_rate TEXT,
                    transfer_fee TEXT NOT NULL DEFAULT '0',
                    idr_net TEXT,
                    status TEXT NOT NULL DEFAULT 'VERIFIED'
                );

                CREATE TABLE IF NOT EXISTS risk_state (
                    key TEXT PRIMARY KEY,
                    value TEXT NOT NULL,
                    updated_at_utc TEXT NOT NULL
                );
                """
            )
            # Default risk state
            now_str = datetime.now(UTC).isoformat()
            conn.execute(
                "INSERT OR IGNORE INTO risk_state (key, value, updated_at_utc) "
                "VALUES ('cumulative_trading_loss', '0', ?)",
                (now_str,),
            )
            conn.execute(
                "INSERT OR IGNORE INTO risk_state (key, value, updated_at_utc) "
                "VALUES ('is_breached', '0', ?)",
                (now_str,),
            )
            # J6-3 migration for pre-existing databases: add valuation columns
            # to cash_flows when the table predates Risk Policy v1.1. A
            # duplicate-column error means the migration already ran (benign);
            # any other database error is raised, never swallowed.
            for ddl in (
                "ALTER TABLE cash_flows ADD COLUMN currency TEXT NOT NULL DEFAULT 'IDR'",
                "ALTER TABLE cash_flows ADD COLUMN valuation_rate TEXT",
                "ALTER TABLE cash_flows ADD COLUMN transfer_fee TEXT NOT NULL DEFAULT '0'",
                "ALTER TABLE cash_flows ADD COLUMN idr_net TEXT",
                "ALTER TABLE cash_flows ADD COLUMN status TEXT NOT NULL DEFAULT 'VERIFIED'",
            ):
                try:
                    conn.execute(ddl)
                except sqlite3.OperationalError as exc:
                    if "duplicate column name" not in str(exc).lower():
                        raise
            conn.execute("UPDATE cash_flows SET idr_net = amount WHERE idr_net IS NULL")

    def save_policy(self, policy: AllocationPolicy) -> None:
        with self._lock, self._connect() as conn:
            data_json = policy.model_dump_json()
            conn.execute(
                """
                INSERT OR REPLACE INTO allocation_policies (
                    policy_id, version, policy_data_json, is_active
                ) VALUES (?, ?, ?, 0)
                """,
                (policy.policy_id, policy.version, data_json),
            )

    def activate_policy(
        self,
        policy: AllocationPolicy,
        *,
        actor: str,
        reason: str,
        request_id: str,
        expected_revision: int = 0,
    ) -> AllocationPolicy:
        """Activate an allocation policy under PM-08-AC9 qualification and review gates."""
        if not policy.cash_flow_rule_reviewed:
            raise AllocationPolicyError(
                "UNREVIEWED_CASH_FLOW_RULES: cash-flow peak adjustment rules must be reviewed"
            )
        if not policy.is_qualified:
            raise AllocationPolicyError(
                "POLICY_QUALIFICATION_REQUIRED: approved defaults require formal qualification"
            )

        with self._lock, self._connect() as conn:
            # Check if any other is active; deactivate
            now_str = datetime.now(UTC).isoformat()
            conn.execute("UPDATE allocation_policies SET is_active = 0")
            data_json = policy.model_dump_json()
            conn.execute(
                """
                INSERT OR REPLACE INTO allocation_policies (
                    policy_id, version, policy_data_json, is_active, activated_at_utc
                ) VALUES (?, ?, ?, 1, ?)
                """,
                (policy.policy_id, policy.version, data_json, now_str),
            )
            conn.execute(
                """
                INSERT OR REPLACE INTO allocation_metadata (key, value, updated_at_utc)
                VALUES ('active_policy_id', ?, ?)
                """,
                (f"{policy.policy_id}:{policy.version}", now_str),
            )
            return policy

    def get_active_policy(self) -> AllocationPolicy | None:
        with self._lock, self._connect() as conn:
            row = conn.execute(
                "SELECT policy_data_json FROM allocation_policies WHERE is_active = 1 LIMIT 1"
            ).fetchone()
            if not row:
                return None
            return AllocationPolicy.model_validate_json(row["policy_data_json"])

    def create_risk_period(
        self,
        *,
        initial_equity: Decimal,
        policy_id: str,
        release_ref: str | None,
        predecessor_period_id: str | None,
        actor: str,
        reason: str,
        request_id: str,
        revision: int,
        allowance: Decimal = Decimal("100000"),
    ) -> RiskPeriod:
        """Create a new risk period bound to reconciled actual equity and predecessor."""
        with self._lock, self._connect() as conn:
            # Idempotency by request_id
            existing = conn.execute(
                "SELECT data_json FROM risk_periods WHERE request_id = ?",
                (request_id,),
            ).fetchone()
            if existing:
                return RiskPeriod.model_validate_json(existing["data_json"])

            if predecessor_period_id:
                pred = conn.execute(
                    "SELECT status FROM risk_periods WHERE period_id = ?",
                    (predecessor_period_id,),
                ).fetchone()
                if not pred:
                    raise RiskPeriodError(f"PREDECESSOR_PERIOD_NOT_FOUND:{predecessor_period_id}")

            period_id = f"rp_{uuid.uuid4().hex[:12]}"
            now_utc = datetime.now(UTC)
            period = RiskPeriod(
                period_id=period_id,
                predecessor_period_id=predecessor_period_id,
                policy_id=policy_id,
                release_ref=release_ref,
                initial_equity=initial_equity,
                initial_peak_equity=initial_equity,
                allowance=allowance,
                portfolio_revision=revision,
                actor=actor,
                reason=reason,
                request_id=request_id,
                created_at_utc=now_utc,
                status="ACTIVE",
            )
            data_json = period.model_dump_json()

            conn.execute(
                """
                INSERT INTO risk_periods (
                    period_id, predecessor_period_id, policy_id, release_ref,
                    initial_equity, initial_peak_equity, allowance, portfolio_revision,
                    actor, reason, request_id, created_at_utc, status, data_json
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    period.period_id,
                    period.predecessor_period_id,
                    period.policy_id,
                    period.release_ref,
                    str(period.initial_equity),
                    str(period.initial_peak_equity),
                    str(period.allowance),
                    period.portfolio_revision,
                    period.actor,
                    period.reason,
                    period.request_id,
                    period.created_at_utc.isoformat(),
                    period.status,
                    data_json,
                ),
            )
            # Update active risk period in metadata
            conn.execute(
                """
                INSERT OR REPLACE INTO allocation_metadata (key, value, updated_at_utc)
                VALUES ('active_period_id', ?, ?)
                """,
                (period_id, now_utc.isoformat()),
            )
            # Clear breach state on new period creation
            conn.execute(
                "INSERT OR REPLACE INTO risk_state (key, value, updated_at_utc) "
                "VALUES ('is_breached', '0', ?)",
                (now_utc.isoformat(),),
            )
            return period

    def terminate_risk_period(
        self,
        period_id: str,
        *,
        terminal_equity: Decimal,
        realized_loss: Decimal,
    ) -> None:
        with self._lock, self._connect() as conn:
            row = conn.execute(
                "SELECT data_json FROM risk_periods WHERE period_id = ?",
                (period_id,),
            ).fetchone()
            if not row:
                raise RiskPeriodError(f"PERIOD_NOT_FOUND:{period_id}")
            period = RiskPeriod.model_validate_json(row["data_json"])
            updated = period.model_copy(
                update={
                    "status": "TERMINATED",
                    "terminal_equity": terminal_equity,
                    "realized_loss": realized_loss,
                }
            )
            conn.execute(
                """
                UPDATE risk_periods SET
                    status = 'TERMINATED',
                    terminal_equity = ?,
                    realized_loss = ?,
                    data_json = ?
                WHERE period_id = ?
                """,
                (str(terminal_equity), str(realized_loss), updated.model_dump_json(), period_id),
            )

    def get_risk_period(self, period_id: str) -> RiskPeriod | None:
        with self._lock, self._connect() as conn:
            row = conn.execute(
                "SELECT data_json FROM risk_periods WHERE period_id = ?",
                (period_id,),
            ).fetchone()
            if not row:
                return None
            return RiskPeriod.model_validate_json(row["data_json"])

    def get_active_risk_period(self) -> RiskPeriod | None:
        with self._lock, self._connect() as conn:
            meta = conn.execute(
                "SELECT value FROM allocation_metadata WHERE key = 'active_period_id'"
            ).fetchone()
            if not meta:
                return None
            return self.get_risk_period(meta["value"])

    def record_breach_intent(self, intent: FloorBreachIntent) -> None:
        with self._lock, self._connect() as conn:
            now_str = datetime.now(UTC).isoformat()
            conn.execute(
                """
                INSERT OR REPLACE INTO floor_breach_intents (
                    breach_id, period_id, portfolio_revision, adjusted_peak_equity,
                    active_floor, evaluated_equity, drawdown_amount, breached_at_utc,
                    reason, status, data_json
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    intent.breach_id,
                    intent.period_id,
                    intent.portfolio_revision,
                    str(intent.adjusted_peak_equity),
                    str(intent.active_floor),
                    str(intent.evaluated_equity),
                    str(intent.drawdown_amount),
                    intent.breached_at_utc.isoformat(),
                    intent.reason,
                    intent.status,
                    intent.model_dump_json(),
                ),
            )
            conn.execute(
                "INSERT OR REPLACE INTO risk_state (key, value, updated_at_utc) "
                "VALUES ('is_breached', '1', ?)",
                (now_str,),
            )

    def get_active_breach_intent(self) -> FloorBreachIntent | None:
        with self._lock, self._connect() as conn:
            row = conn.execute(
                """
                SELECT data_json FROM floor_breach_intents
                WHERE status = 'ACTIVE' ORDER BY breached_at_utc DESC LIMIT 1
                """
            ).fetchone()
            if not row:
                return None
            return FloorBreachIntent.model_validate_json(row["data_json"])

    def record_cash_flow(
        self,
        *,
        flow_id: str,
        amount: Decimal,
        flow_type: str,
        timestamp_utc: datetime,
        evidence_ref: str,
        actor: str,
        reason: str,
        currency: str = "IDR",
        valuation_rate: Decimal | None = None,
        transfer_fee: Decimal = Decimal("0"),
        idr_net: Decimal | None = None,
        status: str = "VERIFIED",
    ) -> Decimal:
        """Record external cash deposit/withdrawal. Returns cumulative VERIFIED IDR net.

        J6-3: ``amount`` is the gross in ``currency``; ``idr_net`` is the net
        IDR credited after venue valuation and transfer fees. Dedup is
        enforced with INSERT OR IGNORE so replaying a ``flow_id`` never
        double-counts. UNKNOWN flows persist with ``idr_net`` 0 and are
        excluded from the cumulative total until resolved.
        """
        net = Decimal(str(idr_net)) if idr_net is not None else Decimal(str(amount))
        with self._lock, self._connect() as conn:
            conn.execute(
                """
                INSERT OR IGNORE INTO cash_flows (
                    flow_id, amount, flow_type, timestamp_utc, evidence_ref, actor,
                    reason, currency, valuation_rate, transfer_fee, idr_net, status
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    flow_id,
                    str(amount),
                    flow_type,
                    timestamp_utc.isoformat(),
                    evidence_ref,
                    actor,
                    reason,
                    currency.upper(),
                    str(valuation_rate) if valuation_rate is not None else None,
                    str(transfer_fee),
                    str(net),
                    status,
                ),
            )
            rows = conn.execute(
                "SELECT idr_net FROM cash_flows WHERE status = 'VERIFIED'"
            ).fetchall()
            return sum(
                (Decimal(r["idr_net"]) for r in rows if r["idr_net"] is not None),
                Decimal("0"),
            )

    def has_cash_flow(self, flow_id: str) -> bool:
        """J6-3 dedup probe: True when ``flow_id`` was already recorded."""
        with self._lock, self._connect() as conn:
            row = conn.execute(
                "SELECT 1 FROM cash_flows WHERE flow_id = ?", (flow_id,)
            ).fetchone()
            return row is not None

    def get_cash_flow(self, flow_id: str) -> dict[str, str | None] | None:
        """Fetch a recorded flow row for UNKNOWN valuation resolution."""
        with self._lock, self._connect() as conn:
            row = conn.execute(
                "SELECT flow_id, amount, currency, valuation_rate, transfer_fee,"
                " idr_net, status FROM cash_flows WHERE flow_id = ?",
                (flow_id,),
            ).fetchone()
            return dict(row) if row is not None else None

    def mark_cash_flow_verified(
        self, flow_id: str, *, valuation_rate: Decimal, idr_net: Decimal
    ) -> None:
        """Resolve an UNKNOWN flow with its venue rate and net IDR credit."""
        with self._lock, self._connect() as conn:
            conn.execute(
                "UPDATE cash_flows SET status = 'VERIFIED', valuation_rate = ?,"
                " idr_net = ? WHERE flow_id = ?",
                (str(valuation_rate), str(idr_net), flow_id),
            )

    def count_unknown_cash_flows(self) -> int:
        """Number of recorded flows still awaiting valuation (J6-3 UNKNOWN)."""
        with self._lock, self._connect() as conn:
            row = conn.execute(
                "SELECT COUNT(*) AS n FROM cash_flows WHERE status = 'UNKNOWN'"
            ).fetchone()
            return int(row["n"]) if row else 0

    def get_total_cash_flows(self) -> Decimal:
        with self._lock, self._connect() as conn:
            rows = conn.execute(
                "SELECT idr_net FROM cash_flows WHERE status = 'VERIFIED'"
            ).fetchall()
            return sum(
                (Decimal(r["idr_net"]) for r in rows if r["idr_net"] is not None),
                Decimal("0"),
            )

    def save_risk_state(
        self,
        *,
        adjusted_peak_equity: Decimal | None = None,
        cumulative_trading_loss: Decimal | None = None,
        is_breached: bool | None = None,
        position_risks: Mapping[str, Decimal] | None = None,
        daily_stop_latched: bool | None = None,
        daily_stop_latched_date: date | str | None = None,
        cash_flow_unknown_count: int | None = None,
    ) -> None:
        with self._lock, self._connect() as conn:
            now_str = datetime.now(UTC).isoformat()
            if adjusted_peak_equity is not None:
                conn.execute(
                    "INSERT OR REPLACE INTO risk_state (key, value, updated_at_utc) "
                    "VALUES ('adjusted_peak_equity', ?, ?)",
                    (str(adjusted_peak_equity), now_str),
                )
            if cumulative_trading_loss is not None:
                conn.execute(
                    "INSERT OR REPLACE INTO risk_state (key, value, updated_at_utc) "
                    "VALUES ('cumulative_trading_loss', ?, ?)",
                    (str(cumulative_trading_loss), now_str),
                )
            if is_breached is not None:
                conn.execute(
                    "INSERT OR REPLACE INTO risk_state (key, value, updated_at_utc) "
                    "VALUES ('is_breached', ?, ?)",
                    ("1" if is_breached else "0", now_str),
                )
            if position_risks is not None:
                json_str = json.dumps({k: str(v) for k, v in position_risks.items()})
                conn.execute(
                    "INSERT OR REPLACE INTO risk_state (key, value, updated_at_utc) "
                    "VALUES ('position_risks_json', ?, ?)",
                    (json_str, now_str),
                )
            if daily_stop_latched is not None:
                conn.execute(
                    "INSERT OR REPLACE INTO risk_state (key, value, updated_at_utc) "
                    "VALUES ('daily_stop_latched', ?, ?)",
                    ("1" if daily_stop_latched else "0", now_str),
                )
            if daily_stop_latched_date is not None:
                conn.execute(
                    "INSERT OR REPLACE INTO risk_state (key, value, updated_at_utc) "
                    "VALUES ('daily_stop_latched_date', ?, ?)",
                    (str(daily_stop_latched_date), now_str),
                )
            if cash_flow_unknown_count is not None:
                conn.execute(
                    "INSERT OR REPLACE INTO risk_state (key, value, updated_at_utc) "
                    "VALUES ('cash_flow_unknown_count', ?, ?)",
                    (str(int(cash_flow_unknown_count)), now_str),
                )

    def load_risk_state(self) -> dict[str, str]:
        with self._lock, self._connect() as conn:
            rows = conn.execute("SELECT key, value FROM risk_state").fetchall()
            return {r["key"]: r["value"] for r in rows}


# ---------------------------------------------------------------------------
# Shared Allocation Manager
# ---------------------------------------------------------------------------


class SharedAllocationManager:
    """Central deterministic multi-strategy shared capital and stop risk allocator."""

    def __init__(
        self,
        *,
        store: AllocationStore | None = None,
        active_policy: AllocationPolicy | None = None,
        initial_equity: Decimal = Decimal("500000"),
        start_time: datetime | None = None,
        position_risks: Mapping[str, Decimal] | None = None,
    ) -> None:
        self.store = store
        self.active_policy = active_policy or (store.get_active_policy() if store else None)
        if self.active_policy is None:
            self.active_policy = AllocationPolicy(
                policy_id="default-qualified",
                version="1",
                is_qualified=True,
                cash_flow_rule_reviewed=True,
            )

        self.initial_equity = Decimal(str(initial_equity))
        self.start_time = start_time or datetime.now(UTC)
        self.position_risks: dict[str, Decimal] = {
            k.lower(): Decimal(str(v)) for k, v in (position_risks or {}).items()
        }

        # Check restored risk state if store exists
        loaded_state = self.store.load_risk_state() if self.store else {}
        if "adjusted_peak_equity" in loaded_state:
            self.adjusted_peak_equity = Decimal(loaded_state["adjusted_peak_equity"])
        else:
            self.adjusted_peak_equity = self.initial_equity

        self.is_breached: bool = loaded_state.get("is_breached") == "1"
        if "position_risks_json" in loaded_state and not self.position_risks:
            try:
                raw_risks = json.loads(loaded_state["position_risks_json"])
                self.position_risks = {k.lower(): Decimal(v) for k, v in raw_risks.items()}
            except Exception:
                pass

        self.daily_start_equity = self.initial_equity
        self.daily_start_date = self.start_time.date()
        # J6-2: the daily-stop latch survives restart; only explicit approval
        # opens it (never a date roll).
        self.daily_stop_latched: bool = loaded_state.get("daily_stop_latched") == "1"
        latched_raw = loaded_state.get("daily_stop_latched_date")
        self.daily_stop_latched_date: date | None = None
        if latched_raw:
            try:
                self.daily_stop_latched_date = date.fromisoformat(latched_raw)
            except ValueError:
                # Corrupt date: stay latched with a sentinel old date so the
                # latch can still only be opened by a fully gated approval.
                self.daily_stop_latched_date = date(1970, 1, 1)
        if self.daily_stop_latched and self.daily_stop_latched_date is None:
            self.daily_stop_latched_date = date(1970, 1, 1)
        # J6-3: UNKNOWN cash-flow valuations survive restart and block entry
        # until resolved (they never reset the drawdown). The DB count is
        # authoritative: always recount when a store exists, so a stale
        # risk_state value can never block entry forever after the DB was
        # resolved elsewhere (review #4). Without a store, keep the parsed
        # value (fail-closed: unknown count only ever blocks).
        raw_unknown = loaded_state.get("cash_flow_unknown_count")
        try:
            parsed_unknown = max(0, int(raw_unknown or 0))
        except ValueError:
            parsed_unknown = 0
        if self.store is not None:
            self._unknown_cash_flow_count: int = self.store.count_unknown_cash_flows()
        else:
            self._unknown_cash_flow_count = parsed_unknown
        self._unknown_cash_flows: dict[str, dict[str, Decimal | str]] = {}
        self.active_breach_intent: FloorBreachIntent | None = (
            self.store.get_active_breach_intent() if self.store else None
        )

    def get_position_risk(self, pair: str) -> Decimal:
        return self.position_risks.get(pair.lower(), Decimal("0"))

    def get_total_used_risk(self, state: PortfolioState) -> Decimal:
        pending_risk = sum(
            (r.reserved_risk for r in state.reservations if r.side == OrderSide.BUY),
            Decimal("0"),
        )
        return sum(self.position_risks.values(), Decimal("0")) + pending_risk

    def get_remaining_global_risk(self, state: PortfolioState) -> Decimal:
        used = self.get_total_used_risk(state)
        return max(Decimal("0"), self.active_policy.max_global_risk - used)

    def get_remaining_cluster_risk(self, state: PortfolioState) -> Decimal:
        cluster = self.active_policy.cluster_pair_set
        cluster_position_risk = sum(
            (risk for pair, risk in self.position_risks.items() if pair in cluster),
            Decimal("0"),
        )
        cluster_pending_risk = sum(
            (
                r.reserved_risk
                for r in state.reservations
                if r.side == OrderSide.BUY and r.pair.lower() in cluster
            ),
            Decimal("0"),
        )
        total_cluster_used = cluster_position_risk + cluster_pending_risk
        return max(Decimal("0"), self.active_policy.max_cluster_risk - total_cluster_used)

    def record_verified_cash_flow(
        self,
        *,
        flow_id: str,
        amount: Decimal,
        flow_type: str = "DEPOSIT",
        timestamp_utc: datetime | None = None,
        evidence_ref: str = "audit-evidence",
        actor: str = "operator",
        reason: str = "capital adjustment",
        transfer_fee: Decimal = Decimal("0"),
        currency: str = "IDR",
        valuation_rate: Decimal | None = None,
        reconciled: bool = True,
    ) -> None:
        """Apply verified external cash flow to adjust peak and equity basis equally.

        J6-3: the credited amount is the NET received after transfer fees
        (fees are never equity basis). Non-IDR flows are valued in IDR at the
        credit timestamp with the venue rate; without a rate the flow stays
        UNKNOWN, never touches the peak/drawdown, and blocks new entries
        until resolved. Reconciliation plus ``flow_id`` dedup are mandatory
        before any peak adjustment.
        """
        fee = Decimal(str(transfer_fee))
        if not fee.is_finite() or fee < Decimal("0"):
            raise AllocationError("CASH_FLOW_FEE_INVALID")
        if not reconciled:
            raise AllocationError("CASH_FLOW_UNRECONCILED")
        cur = currency.strip().upper() or "IDR"
        rate = Decimal(str(valuation_rate)) if valuation_rate is not None else None
        if rate is not None and (not rate.is_finite() or rate <= Decimal("0")):
            raise AllocationError("CASH_FLOW_VALUATION_INVALID")
        # Dedup before peak adjust: a replayed flow_id is idempotent.
        if self.store is not None and self.store.has_cash_flow(flow_id):
            return
        if cur != "IDR" and rate is None:
            ts = timestamp_utc or datetime.now(UTC)
            if self.store is not None:
                self.store.record_cash_flow(
                    flow_id=flow_id,
                    amount=Decimal(str(amount)),
                    flow_type=flow_type,
                    timestamp_utc=ts,
                    evidence_ref=evidence_ref,
                    actor=actor,
                    reason=reason,
                    currency=cur,
                    transfer_fee=fee,
                    idr_net=Decimal("0"),
                    status="UNKNOWN",
                )
            else:
                self._unknown_cash_flows[flow_id] = {
                    "amount": Decimal(str(amount)),
                    "currency": cur,
                    "transfer_fee": fee,
                }
            self._unknown_cash_flow_count += 1
            if self.store:
                self.store.save_risk_state(
                    cash_flow_unknown_count=self._unknown_cash_flow_count
                )
            raise AllocationError(
                f"CASH_FLOW_VALUATION_UNKNOWN:{cur} flow {flow_id} has no venue rate"
            )
        gross_idr = Decimal(str(amount)) * (rate if rate is not None else Decimal("1"))
        net = gross_idr - fee
        ts = timestamp_utc or datetime.now(UTC)
        if self.store:
            self.store.record_cash_flow(
                flow_id=flow_id,
                amount=Decimal(str(amount)),
                flow_type=flow_type,
                timestamp_utc=ts,
                evidence_ref=evidence_ref,
                actor=actor,
                reason=reason,
                currency=cur,
                valuation_rate=rate,
                transfer_fee=fee,
                idr_net=net,
                status="VERIFIED",
            )
        # Direct formula: adjust peak by the NET credited amount.
        self.adjusted_peak_equity += net
        if self.store:
            self.store.save_risk_state(adjusted_peak_equity=self.adjusted_peak_equity)

    def resolve_cash_flow_valuation(
        self, flow_id: str, valuation_rate: Decimal
    ) -> Decimal:
        """Value a pending UNKNOWN flow in IDR and credit its net to the peak.

        Returns the net IDR credited. The drawdown is never reset: only the
        verified net moves the peak, preserving any trading loss.
        """
        rate = Decimal(str(valuation_rate))
        if not rate.is_finite() or rate <= Decimal("0"):
            raise AllocationError("CASH_FLOW_VALUATION_INVALID")
        row = self.store.get_cash_flow(flow_id) if self.store is not None else None
        if row is None:
            pending = self._unknown_cash_flows.get(flow_id)
            if pending is None:
                raise AllocationError(f"CASH_FLOW_UNKNOWN_NOT_FOUND:{flow_id}")
            amount = Decimal(str(pending["amount"]))
            fee = Decimal(str(pending["transfer_fee"]))
        else:
            if row["status"] != "UNKNOWN":
                raise AllocationError(f"CASH_FLOW_NOT_UNKNOWN:{flow_id}")
            amount = Decimal(str(row["amount"]))
            fee = Decimal(str(row["transfer_fee"] or "0"))
        net = amount * rate - fee
        if self.store is not None:
            self.store.mark_cash_flow_verified(
                flow_id, valuation_rate=rate, idr_net=net
            )
        else:
            self._unknown_cash_flows.pop(flow_id, None)
        self._unknown_cash_flow_count = max(0, self._unknown_cash_flow_count - 1)
        self.adjusted_peak_equity += net
        if self.store:
            self.store.save_risk_state(
                adjusted_peak_equity=self.adjusted_peak_equity,
                cash_flow_unknown_count=self._unknown_cash_flow_count,
            )
        return net

    def evaluate_portfolio(
        self,
        state: PortfolioState,
        evaluation_time: datetime,
        *,
        exit_fee_rate: Decimal = Decimal("0.003"),
        mark_timestamps: Mapping[str, datetime] | None = None,
        max_mark_age: timedelta = timedelta(seconds=120),
    ) -> PortfolioValuationReport:
        """Calculate marked equity counting exit costs once and checking floor breach."""
        marks = state.mark_prices_by_pair
        positions = state.positions_by_pair

        # Missing mark validation
        for pair, pos in positions.items():
            if pos.base_qty > 0 and (pair not in marks or marks[pair] <= 0):
                raise AllocationError(f"MISSING_MARK_PRICE:{pair}")

        # Mark freshness check
        if mark_timestamps:
            for pair in positions:
                ts = mark_timestamps.get(pair)
                if ts is not None and (evaluation_time - ts) > max_mark_age:
                    raise AllocationError(f"STALE_MARK_PRICE:{pair}")

        gross_asset_val = sum(
            (pos.base_qty * marks[pair] for pair, pos in positions.items()), Decimal("0")
        )
        gross_equity = state.cash_balance + gross_asset_val

        # Exit costs counted ONCE
        exit_costs = (gross_asset_val * exit_fee_rate).quantize(Decimal("1"), rounding=ROUND_DOWN)
        net_equity = gross_equity - exit_costs

        # Roll daily loss period if needed
        if evaluation_time.date() > self.daily_start_date:
            self.daily_start_equity = net_equity
            self.daily_start_date = evaluation_time.date()

        daily_loss = max(Decimal("0"), self.daily_start_equity - net_equity)
        is_daily_breached = daily_loss >= self.active_policy.max_daily_loss

        # J6-2: a breached daily brake latches here and stays latched across
        # date rolls; only approve_daily_stop_reset() opens it again.
        if is_daily_breached and not self.daily_stop_latched:
            self.daily_stop_latched = True
            self.daily_stop_latched_date = evaluation_time.date()
            if self.store:
                self.store.save_risk_state(
                    daily_stop_latched=True,
                    daily_stop_latched_date=self.daily_stop_latched_date,
                )

        # Peak update (losses NEVER lower peak or floor)
        if net_equity > self.adjusted_peak_equity:
            self.adjusted_peak_equity = net_equity
            if self.store:
                self.store.save_risk_state(adjusted_peak_equity=self.adjusted_peak_equity)

        active_floor = self.adjusted_peak_equity - self.active_policy.absolute_drawdown_allowance
        drawdown = self.adjusted_peak_equity - net_equity
        drawdown_fraction = (
            (drawdown / self.adjusted_peak_equity)
            if self.adjusted_peak_equity > 0
            else Decimal("0")
        )
        floor_dist = net_equity - active_floor

        # Equality triggers durable close-out (AC8)
        is_floor_breached = net_equity <= active_floor
        if is_floor_breached and not self.is_breached:
            self.is_breached = True
            breach_intent = FloorBreachIntent(
                breach_id=f"breach_{uuid.uuid4().hex[:10]}",
                period_id=(
                    self.store.get_active_risk_period().period_id
                    if self.store and self.store.get_active_risk_period()
                    else "default_period"
                ),
                portfolio_revision=state.revision,
                adjusted_peak_equity=self.adjusted_peak_equity,
                active_floor=active_floor,
                evaluated_equity=net_equity,
                drawdown_amount=drawdown,
                breached_at_utc=evaluation_time,
                reason="PEAK_EQUITY_FLOOR_BREACH",
                status="ACTIVE",
            )
            self.active_breach_intent = breach_intent
            if self.store:
                self.store.record_breach_intent(breach_intent)

        total_flows = self.store.get_total_cash_flows() if self.store else Decimal("0")

        return PortfolioValuationReport(
            gross_equity=gross_equity,
            estimated_exit_costs=exit_costs,
            net_equity=net_equity,
            adjusted_peak_equity=self.adjusted_peak_equity,
            active_floor=active_floor,
            peak_drawdown=drawdown,
            peak_drawdown_fraction=drawdown_fraction,
            floor_distance=floor_dist,
            is_floor_breached=self.is_breached,
            daily_start_equity=self.daily_start_equity,
            daily_loss=daily_loss,
            is_daily_loss_breached=is_daily_breached,
            daily_stop_latched=self.daily_stop_latched,
            total_verified_cash_flows=total_flows,
        )

    def assess_intent(
        self,
        intent: SignalIntent,
        state: PortfolioState,
        evaluation_time: datetime,
        *,
        estimated_fee_rate: Decimal | None = None,
        fee_precision: int | None = None,
        quantity_precision: int | None = None,
        mark_timestamps: Mapping[str, datetime] | None = None,
        max_mark_age: timedelta = timedelta(seconds=120),
    ) -> AllocationAssessment:
        """Centrally evaluate an intent against shared cash and risk headroom."""
        # 1. Floor breach check
        if self.is_breached:
            return AllocationAssessment(
                approved=False,
                intent_id=intent.intent_id,
                strategy_id=intent.strategy_id,
                pair=intent.pair,
                side=intent.side,
                reason_code="DRAWDOWN_BREACH_HALT",
                rejection_reason="Drawdown floor breach has halted new trading entries.",
                portfolio_revision=state.revision,
            )

        # 1b. Daily-stop latch (J6-2: only explicit approval re-opens it).
        # The latch is no-NEW-entry: exits (SELL) stay eligible so positions
        # can always be reduced while entry is halted (Risk Policy §2).
        if self.daily_stop_latched and intent.side != OrderSide.SELL:
            return AllocationAssessment(
                approved=False,
                intent_id=intent.intent_id,
                strategy_id=intent.strategy_id,
                pair=intent.pair,
                side=intent.side,
                reason_code="DAILY_STOP_LATCHED",
                rejection_reason=(
                    "Daily loss brake is latched; explicit approve_daily_stop_reset "
                    "required before new entries."
                ),
                portfolio_revision=state.revision,
            )

        # 1c. UNKNOWN cash-flow valuation (J6-3: no valuation, no new entry).
        # The UNKNOWN flow never resets the drawdown; exits stay eligible so
        # positions can always be reduced while entry is halted.
        if self._unknown_cash_flow_count > 0 and intent.side != OrderSide.SELL:
            return AllocationAssessment(
                approved=False,
                intent_id=intent.intent_id,
                strategy_id=intent.strategy_id,
                pair=intent.pair,
                side=intent.side,
                reason_code="CASH_FLOW_VALUATION_UNKNOWN",
                rejection_reason=(
                    "A non-IDR cash flow lacks venue valuation; resolve it via"
                    " resolve_cash_flow_valuation before new entries."
                ),
                portfolio_revision=state.revision,
            )

        # 2. Pair ownership check
        pair = intent.pair.lower()
        if self.active_policy.pair_owners:
            owner = self.active_policy.pair_owner_map.get(pair)
            if owner is not None and owner != intent.strategy_id:
                return AllocationAssessment(
                    approved=False,
                    intent_id=intent.intent_id,
                    strategy_id=intent.strategy_id,
                    pair=intent.pair,
                    side=intent.side,
                    reason_code="PAIR_OWNERSHIP_VIOLATION",
                    rejection_reason=f"Pair {pair} is exclusively owned by {owner}",
                    portfolio_revision=state.revision,
                )

        # 3. Mark price checks
        marks = state.mark_prices_by_pair
        if pair not in marks or marks[pair] is None or marks[pair] <= Decimal("0"):
            return AllocationAssessment(
                approved=False,
                intent_id=intent.intent_id,
                strategy_id=intent.strategy_id,
                pair=intent.pair,
                side=intent.side,
                reason_code="MISSING_MARK_PRICE",
                rejection_reason=f"Missing or invalid mark price for {pair}",
                portfolio_revision=state.revision,
            )
        price = marks[pair]

        # Check for held positions without mark prices
        for held_pair, pos in state.positions_by_pair.items():
            if pos.base_qty > 0 and held_pair not in marks:
                return AllocationAssessment(
                    approved=False,
                    intent_id=intent.intent_id,
                    strategy_id=intent.strategy_id,
                    pair=intent.pair,
                    side=intent.side,
                    reason_code="MISSING_MARK_PRICE",
                    rejection_reason=f"Held position {held_pair} lacks mark price",
                    portfolio_revision=state.revision,
                )

        # Check mark freshness
        if mark_timestamps and pair in mark_timestamps:
            mark_age = evaluation_time - mark_timestamps[pair]
            if mark_age > max_mark_age:
                return AllocationAssessment(
                    approved=False,
                    intent_id=intent.intent_id,
                    strategy_id=intent.strategy_id,
                    pair=intent.pair,
                    side=intent.side,
                    reason_code="STALE_MARK_PRICE",
                    rejection_reason=f"Mark price age {mark_age.total_seconds()}s exceeds limit",
                    portfolio_revision=state.revision,
                )

        # 4. SELL intent evaluation
        if intent.side == OrderSide.SELL:
            pos = state.positions_by_pair.get(pair)
            held_qty = pos.base_qty if pos else Decimal("0")
            pending_sell = state.pending_sell_qty_by_pair.get(pair, Decimal("0"))
            available_qty = max(Decimal("0"), held_qty - pending_sell)
            q_prec = quantity_precision if quantity_precision is not None else 8
            sell_qty = min(intent.desired_qty, available_qty).quantize(
                Decimal(10) ** -q_prec, rounding=ROUND_DOWN
            )
            if sell_qty <= Decimal("0"):
                return AllocationAssessment(
                    approved=False,
                    intent_id=intent.intent_id,
                    strategy_id=intent.strategy_id,
                    pair=intent.pair,
                    side=intent.side,
                    reason_code="NO_POSITION_TO_SELL",
                    rejection_reason="No available position to sell.",
                    portfolio_revision=state.revision,
                )
            sell_notional = sell_qty * price
            if sell_notional < self.active_policy.min_order_notional:
                return AllocationAssessment(
                    approved=False,
                    intent_id=intent.intent_id,
                    strategy_id=intent.strategy_id,
                    pair=intent.pair,
                    side=intent.side,
                    reason_code="BELOW_MIN_SIZE_REJECTED",
                    rejection_reason=(
                        f"Sell notional {sell_notional} below min "
                        f"{self.active_policy.min_order_notional}"
                    ),
                    portfolio_revision=state.revision,
                )
            return AllocationAssessment(
                approved=True,
                intent_id=intent.intent_id,
                strategy_id=intent.strategy_id,
                pair=intent.pair,
                side=intent.side,
                approved_qty=sell_qty,
                approved_notional=sell_notional,
                reason_code="APPROVED",
                portfolio_revision=state.revision,
            )

        # 5. BUY intent evaluation
        # Check required costs and precisions
        if estimated_fee_rate is None or fee_precision is None:
            return AllocationAssessment(
                approved=False,
                intent_id=intent.intent_id,
                strategy_id=intent.strategy_id,
                pair=intent.pair,
                side=intent.side,
                reason_code="COST_AND_PRECISION_REQUIRED",
                rejection_reason="Entry requires explicit fee rate and fee precision.",
                portfolio_revision=state.revision,
            )
        q_prec = quantity_precision if quantity_precision is not None else 8

        # Check required stop loss
        if (
            intent.stop_loss is None
            or intent.stop_loss <= Decimal("0")
            or intent.stop_loss >= price
        ):
            return AllocationAssessment(
                approved=False,
                intent_id=intent.intent_id,
                strategy_id=intent.strategy_id,
                pair=intent.pair,
                side=intent.side,
                reason_code="MISSING_OR_INVALID_STOP",
                rejection_reason=(
                    "A BUY intent requires a positive stop loss below the entry mark price."
                ),
                portfolio_revision=state.revision,
            )

        # Check occupied pair slots
        open_pairs = {
            p for p, pos in state.positions_by_pair.items() if pos.base_qty > Decimal("0")
        }
        open_pairs.update(r.pair.lower() for r in state.reservations if r.side == OrderSide.BUY)
        if pair not in open_pairs and len(open_pairs) >= self.active_policy.max_pair_slots:
            return AllocationAssessment(
                approved=False,
                intent_id=intent.intent_id,
                strategy_id=intent.strategy_id,
                pair=intent.pair,
                side=intent.side,
                reason_code="MAX_POSITIONS_REACHED",
                rejection_reason=(
                    f"Reached maximum occupied pair slots {self.active_policy.max_pair_slots}"
                ),
                portfolio_revision=state.revision,
            )

        # Sizing & Headroom calculations
        current_equity = state.equity
        fee_quantum = Decimal(10) ** -fee_precision

        # J6-1: remaining risk per unit = stop-distance loss + 0.3% cost
        # allowance + 0.5% slippage allowance on notional. Trailing stops
        # recompute from the current stop each evaluation (pure function).
        # NOTE on fees: `reserved_fee` (below) reserves CASH at the estimated
        # venue rate; the 0.3% here sizes RISK headroom. Separate pools, no
        # double count — one bounds cash, the other bounds modeled loss.
        risk_per_unit = recompute_trailing_risk(price, intent.stop_loss)
        if risk_per_unit <= Decimal("0"):
            return AllocationAssessment(
                approved=False,
                intent_id=intent.intent_id,
                strategy_id=intent.strategy_id,
                pair=intent.pair,
                side=intent.side,
                reason_code="INVALID_STOP_RISK",
                rejection_reason=(
                    "Stop implies non-positive modeled risk "
                    f"(risk_per_unit={risk_per_unit}); check stop side/level."
                ),
                portfolio_revision=state.revision,
            )

        # Risk allowances
        rem_global_risk = self.get_remaining_global_risk(state)
        rem_cluster_risk = (
            self.get_remaining_cluster_risk(state)
            if pair in self.active_policy.cluster_pair_set
            else rem_global_risk
        )
        effective_max_risk = min(
            self.active_policy.max_risk_per_trade,
            rem_global_risk,
            rem_cluster_risk,
        )

        if effective_max_risk <= Decimal("0"):
            return AllocationAssessment(
                approved=False,
                intent_id=intent.intent_id,
                strategy_id=intent.strategy_id,
                pair=intent.pair,
                side=intent.side,
                reason_code="RISK_HEADROOM_EXHAUSTED",
                rejection_reason="No remaining portfolio risk headroom.",
                portfolio_revision=state.revision,
            )

        risk_max_qty = effective_max_risk / risk_per_unit

        # Exposure headroom
        pos = state.positions_by_pair.get(pair)
        held_pair_notional = pos.base_qty * price if pos else Decimal("0")
        pending_pair_notional = state.pending_exposure_by_pair.get(pair, Decimal("0"))
        current_pair_notional = held_pair_notional + pending_pair_notional

        max_pair_notional = current_equity * self.active_policy.max_pair_exposure_fraction
        rem_pair_capacity = max(Decimal("0"), max_pair_notional - current_pair_notional)

        total_held_notional = sum(
            (
                p.base_qty * marks.get(p_name, Decimal("0"))
                for p_name, p in state.positions_by_pair.items()
            ),
            Decimal("0"),
        )
        total_pending_notional = sum(state.pending_exposure_by_pair.values(), Decimal("0"))
        current_total_notional = total_held_notional + total_pending_notional

        max_total_notional = current_equity * self.active_policy.max_total_exposure_fraction
        rem_total_capacity = max(Decimal("0"), max_total_notional - current_total_notional)

        if rem_pair_capacity <= Decimal("0") or rem_total_capacity <= Decimal("0"):
            return AllocationAssessment(
                approved=False,
                intent_id=intent.intent_id,
                strategy_id=intent.strategy_id,
                pair=intent.pair,
                side=intent.side,
                reason_code="EXPOSURE_LIMIT_EXCEEDED",
                rejection_reason="Pair or total exposure capacity exhausted.",
                portfolio_revision=state.revision,
            )

        # Cash headroom
        fee_buffer = Decimal(10) ** -fee_precision if estimated_fee_rate else Decimal("0")
        cash_capacity = max(Decimal("0"), state.available_cash - fee_buffer) / (
            Decimal("1") + estimated_fee_rate
        )

        # Combine allowed notional
        allowed_notional = min(
            intent.desired_qty * price,
            risk_max_qty * price,
            rem_pair_capacity,
            rem_total_capacity,
            cash_capacity,
        )

        approved_qty = (allowed_notional / price).quantize(
            Decimal(10) ** -q_prec, rounding=ROUND_DOWN
        )
        approved_notional = approved_qty * price

        # Verify stop risk does not exceed headroom after rounding.
        # J6-1: recorded risk is qty * risk_per_unit (stop-distance loss +
        # cost + slippage allowances), consistent with sizing above.
        # entry_fee stays for cash reservation (reserved_fee is separate).
        entry_fee = (approved_notional * estimated_fee_rate).quantize(fee_quantum)
        actual_risk = approved_qty * risk_per_unit

        if actual_risk > effective_max_risk:
            approved_qty = (effective_max_risk / risk_per_unit).quantize(
                Decimal(10) ** -q_prec, rounding=ROUND_DOWN
            )
            approved_notional = approved_qty * price
            entry_fee = (approved_notional * estimated_fee_rate).quantize(fee_quantum)
            actual_risk = approved_qty * risk_per_unit

        # Venue min size checks (PM-08-AC4: never round up or tighten stop!)
        if approved_notional < self.active_policy.min_order_notional or approved_qty <= Decimal(
            "0"
        ):
            return AllocationAssessment(
                approved=False,
                intent_id=intent.intent_id,
                strategy_id=intent.strategy_id,
                pair=intent.pair,
                side=intent.side,
                reason_code="BELOW_MIN_SIZE_REJECTED",
                rejection_reason=(
                    f"Approved notional {approved_notional} below min "
                    f"{self.active_policy.min_order_notional}"
                ),
                portfolio_revision=state.revision,
            )

        # Planned exit constraint check at planned stop loss
        planned_exit_notional = approved_qty * intent.stop_loss
        if planned_exit_notional < self.active_policy.min_order_notional:
            return AllocationAssessment(
                approved=False,
                intent_id=intent.intent_id,
                strategy_id=intent.strategy_id,
                pair=intent.pair,
                side=intent.side,
                reason_code="PLANNED_EXIT_BELOW_MIN_SIZE",
                rejection_reason=(
                    f"Planned exit notional at stop {planned_exit_notional} is below venue min "
                    f"{self.active_policy.min_order_notional}"
                ),
                portfolio_revision=state.revision,
            )

        return AllocationAssessment(
            approved=True,
            intent_id=intent.intent_id,
            strategy_id=intent.strategy_id,
            pair=intent.pair,
            side=intent.side,
            approved_qty=approved_qty,
            approved_notional=approved_notional,
            reserved_fee=entry_fee,
            reserved_risk=actual_risk,
            reason_code="APPROVED",
            portfolio_revision=state.revision,
        )

    def assess_and_reserve(
        self,
        intent: SignalIntent,
        state: PortfolioState,
        evaluation_time: datetime,
        *,
        estimated_fee_rate: Decimal = Decimal("0.003"),
        fee_precision: int = 0,
        quantity_precision: int = 8,
        mark_timestamps: Mapping[str, datetime] | None = None,
        max_mark_age: timedelta = timedelta(seconds=120),
    ) -> tuple[AllocationAssessment, PortfolioState]:
        """Atomically evaluate intent and reserve headroom against one portfolio revision."""
        assessment = self.assess_intent(
            intent,
            state,
            evaluation_time,
            estimated_fee_rate=estimated_fee_rate,
            fee_precision=fee_precision,
            quantity_precision=quantity_precision,
            mark_timestamps=mark_timestamps,
            max_mark_age=max_mark_age,
        )

        if not assessment.approved:
            return assessment, state

        if assessment.side == OrderSide.BUY:
            reservation = PendingReservation(
                order_id=intent.intent_id,
                strategy_id=intent.strategy_id,
                pair=intent.pair,
                side=intent.side,
                remaining_qty=assessment.approved_qty,
                reserved_notional=assessment.approved_notional,
                reserved_fee=assessment.reserved_fee,
                reserved_risk=assessment.reserved_risk,
            )
            new_reservations = state.reservations + (reservation,)
            new_state = PortfolioState(
                valuation_currency=state.valuation_currency,
                cash_balance=state.cash_balance,
                positions=state.positions,
                mark_prices=state.mark_prices,
                reservations=new_reservations,
                revision=state.revision + 1,
            )
            return assessment.model_copy(
                update={"portfolio_revision": new_state.revision}
            ), new_state
        else:
            reservation = PendingReservation(
                order_id=intent.intent_id,
                strategy_id=intent.strategy_id,
                pair=intent.pair,
                side=intent.side,
                remaining_qty=assessment.approved_qty,
                reserved_notional=assessment.approved_notional,
                reserved_fee=Decimal("0"),
                reserved_risk=Decimal("0"),
            )
            new_reservations = state.reservations + (reservation,)
            new_state = PortfolioState(
                valuation_currency=state.valuation_currency,
                cash_balance=state.cash_balance,
                positions=state.positions,
                mark_prices=state.mark_prices,
                reservations=new_reservations,
                revision=state.revision + 1,
            )
            return assessment.model_copy(
                update={"portfolio_revision": new_state.revision}
            ), new_state

    def allocate_batch(
        self,
        intents: Sequence[SignalIntent],
        state: PortfolioState,
        evaluation_time: datetime,
        *,
        estimated_fee_rate: Decimal = Decimal("0.003"),
        fee_precision: int = 0,
        quantity_precision: int = 8,
        mark_timestamps: Mapping[str, datetime] | None = None,
        max_mark_age: timedelta = timedelta(seconds=120),
    ) -> tuple[tuple[AllocationAssessment, ...], PortfolioState]:
        """Deterministically sort, arbitrate, and batch-reserve concurrent strategy intents."""
        priorities = self.active_policy.priority_map

        # 1. Resolve same-pair contention first
        by_pair: dict[str, list[SignalIntent]] = {}
        for intent in intents:
            by_pair.setdefault(intent.pair.lower(), []).append(intent)

        winning_intents: list[SignalIntent] = []
        for _pair, pair_intents in by_pair.items():
            winner = min(
                pair_intents,
                key=lambda it: (
                    -priorities.get(it.strategy_id, 0),
                    it.strategy_id,
                    it.intent_id,
                ),
            )
            winning_intents.append(winner)

        # 2. Sort winning intents deterministically across pairs
        sorted_intents = sorted(
            winning_intents,
            key=lambda it: (
                -priorities.get(it.strategy_id, 0),
                it.strategy_id,
                it.intent_id,
                it.pair.lower(),
            ),
        )

        assessments: list[AllocationAssessment] = []
        curr_state = state
        for it in sorted_intents:
            assessment, next_state = self.assess_and_reserve(
                it,
                curr_state,
                evaluation_time,
                estimated_fee_rate=estimated_fee_rate,
                fee_precision=fee_precision,
                quantity_precision=quantity_precision,
                mark_timestamps=mark_timestamps,
                max_mark_age=max_mark_age,
            )
            assessments.append(assessment)
            curr_state = next_state

        return tuple(assessments), curr_state

    def apply_fill(
        self,
        state: PortfolioState,
        *,
        order_id: str,
        filled_qty: Decimal,
        fill_price: Decimal,
        fee: Decimal,
    ) -> PortfolioState:
        """Atomically transfer pending risk to position risk on fills (PM-08-AC13)."""
        reservation: PendingReservation | None = None
        rem_reservations: list[PendingReservation] = []
        for r in state.reservations:
            if r.order_id == order_id:
                reservation = r
            else:
                rem_reservations.append(r)

        if reservation is None:
            raise ReservationConflictError(f"RESERVATION_NOT_FOUND:{order_id}")

        pair = reservation.pair.lower()
        if filled_qty > reservation.remaining_qty:
            raise ReservationConflictError("FILL_EXCEEDS_REMAINING_QTY")

        # Proportional transfer of risk
        fill_fraction = filled_qty / reservation.remaining_qty
        transferred_risk = reservation.reserved_risk * fill_fraction

        if reservation.side == OrderSide.BUY:
            # Transfer to position risk
            self.position_risks[pair] = (
                self.position_risks.get(pair, Decimal("0")) + transferred_risk
            )
            # Update held position
            existing_pos = state.positions_by_pair.get(pair)
            new_qty = (existing_pos.base_qty if existing_pos else Decimal("0")) + filled_qty
            cost = filled_qty * fill_price + fee
            new_cost = (existing_pos.cost_basis if existing_pos else Decimal("0")) + cost

            new_positions = [p for p in state.positions if p.pair.lower() != pair]
            new_positions.append(
                PortfolioPosition(pair=pair, base_qty=new_qty, cost_basis=new_cost)
            )

            # Deduct cash
            new_cash = state.cash_balance - (filled_qty * fill_price + fee)
        else:
            # Sell reduces position
            existing_pos = state.positions_by_pair.get(pair)
            cur_qty = existing_pos.base_qty if existing_pos else Decimal("0")
            new_qty = max(Decimal("0"), cur_qty - filled_qty)
            new_positions = [p for p in state.positions if p.pair.lower() != pair]
            if new_qty > Decimal("0"):
                new_positions.append(
                    PortfolioPosition(
                        pair=pair,
                        base_qty=new_qty,
                        cost_basis=existing_pos.cost_basis if existing_pos else Decimal("0"),
                    )
                )
            new_cash = state.cash_balance + (filled_qty * fill_price - fee)

        # Handle partial fill remainder
        unfilled_qty = reservation.remaining_qty - filled_qty
        if unfilled_qty > Decimal("0"):
            unfilled_notional = reservation.reserved_notional * (1 - fill_fraction)
            unfilled_fee = reservation.reserved_fee * (1 - fill_fraction)
            unfilled_risk = reservation.reserved_risk - transferred_risk
            rem_reservations.append(
                PendingReservation(
                    order_id=reservation.order_id,
                    strategy_id=reservation.strategy_id,
                    pair=reservation.pair,
                    side=reservation.side,
                    remaining_qty=unfilled_qty,
                    reserved_notional=unfilled_notional,
                    reserved_fee=unfilled_fee,
                    reserved_risk=unfilled_risk,
                )
            )

        if self.store:
            self.store.save_risk_state(position_risks=self.position_risks)

        return PortfolioState(
            valuation_currency=state.valuation_currency,
            cash_balance=new_cash,
            positions=tuple(new_positions),
            mark_prices=state.mark_prices,
            reservations=tuple(rem_reservations),
            revision=state.revision + 1,
        )

    def resume_trading(self) -> None:
        """Attempt manual trading resume, blocked under active breaches."""
        if self.is_breached:
            raise AllocationError(
                "CANNOT_RESUME_BREACHED_PERIOD: separately approved new risk period required"
            )
        if self.daily_stop_latched:
            raise AllocationError(
                "DAILY_STOP_LATCHED: explicit approve_daily_stop_reset required"
            )

    def approve_daily_stop_reset(
        self,
        *,
        reconciliation_healthy: bool,
        unknown_count: int,
        approval_ref: str,
        as_of: datetime,
    ) -> None:
        """Open the daily-stop latch by explicit operator approval (J6-2).

        Allowed only with fresh HEALTHY reconciliation, zero UNKNOWN, a
        non-empty approval reference, and on a later UTC day than the latch.
        Never opens a drawdown breach or any other halt.
        """
        if not self.daily_stop_latched:
            return
        if not approval_ref or not approval_ref.strip():
            raise AllocationError("DAILY_RESET_APPROVAL_REF_REQUIRED")
        if not reconciliation_healthy:
            raise AllocationError("DAILY_RESET_RECONCILIATION_UNHEALTHY")
        if unknown_count != 0:
            raise AllocationError("DAILY_RESET_UNKNOWN_PRESENT")
        if as_of.tzinfo is None or as_of.utcoffset() != timedelta(0):
            raise AllocationError("DAILY_RESET_NON_UTC_TIME")
        latched_date = self.daily_stop_latched_date
        if latched_date is not None and as_of.date() <= latched_date:
            raise AllocationError("DAILY_RESET_SAME_DAY")
        self.daily_stop_latched = False
        self.daily_stop_latched_date = None
        if self.store:
            self.store.save_risk_state(
                daily_stop_latched=False,
                daily_stop_latched_date=None,
            )
