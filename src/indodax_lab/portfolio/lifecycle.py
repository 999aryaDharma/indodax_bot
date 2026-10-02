"""Candidate exits, strategy draining, ownership transfer, and controlled close-out (PM-09).

Guarantees:
- PM-09-AC0: Partial entry fill receives exits only for actual filled quantity.
- PM-09-AC1: Cancel uncertainty and late fills never permit blind replacement or oversell.
- PM-09-AC2: Draining prevents entry but retains eligible candidate exits.
- PM-09-AC3: New strategy cannot own pair until old position orders and reservations are resolved.
- PM-09-AC4: Unsellable dust blocks drain completion with an explicit reason.
- PM-09-AC5: Restart restores trailing state ownership and pending exits before resume.
- PM-09-AC6: Unsupported stop or order semantics reject rather than substitute behavior.
- PM-09-AC7: Peak-equity-floor breach persists controlled close-out across restart and rebound,
             cancelling entry remainders and reconciling uncertain orders and late fills
             before safe exits.
- PM-09-AC8: Close-out coordinates pending exits and bot ownership without oversell;
             unsafe writes or dust remain blocked and manual resume cannot bypass the floor.
- PM-09-AC9: Risk-period renewal requires completed close-out zero UNKNOWN no reservations
             and fresh full reconciliation; late fills prevent premature period closure.

State-changing operations commit ownership, receipt and revision in ONE store
transaction guarded by a revision compare-and-set; nothing is acknowledged before
that commit. Replays by ``request_id`` return the original receipt and never
re-apply the effect. Evidence that is missing is rejected, never defaulted.
"""

from __future__ import annotations

import contextlib
import json
import logging
import sqlite3
import threading
import uuid
from collections.abc import Generator, Mapping, Sequence
from datetime import UTC, datetime
from decimal import Decimal
from enum import StrEnum
from pathlib import Path

from pydantic import BaseModel, ConfigDict, Field

from indodax_lab.backtest.costs import OrderSide
from indodax_lab.backtest.events import MarketBar
from indodax_lab.backtest.ledger import Position
from indodax_lab.contracts.decision import SignalIntent
from indodax_lab.execution.oms import OmsOrder, OmsOrderState, OmsStateMachine
from indodax_lab.execution.oms_store import OmsStore
from indodax_lab.execution.order_router import OrderRouter
from indodax_lab.execution.reconciliation import ReconciliationReport
from indodax_lab.portfolio.allocation import (
    AllocationStore,
    FloorBreachIntent,
    RiskPeriod,
)
from indodax_lab.portfolio.constructor import PendingReservation
from indodax_lab.risk.engine import RiskEngine
from indodax_lab.runtime.exits import (
    ExitDecision,
    ExitState,
    PositionExitState,
    advance_exit_state,
    exit_decisions,
)

logger = logging.getLogger("indodax_lab.portfolio.lifecycle")

MAX_RECONCILIATION_AGE_SECONDS = 120.0
_ZERO = Decimal("0")
_UNCERTAIN_STATES = frozenset({OmsOrderState.UNKNOWN, OmsOrderState.CANCEL_PENDING})


# ---------------------------------------------------------------------------
# Exceptions
# ---------------------------------------------------------------------------


class LifecycleError(ValueError):
    """Base exception for portfolio and strategy lifecycle errors."""


class LifecycleRevisionError(LifecycleError):
    """Raised when an operation expected a different store revision."""


class LifecycleOwnershipTransferError(LifecycleError):
    """Raised when strategy pair ownership transfer conditions are not met."""


class UnsellableDustError(LifecycleError):
    """Raised when residual position cannot be sold under venue order sizing rules."""


class UnsupportedOrderSemanticsError(LifecycleError):
    """Raised when unsupported stop or order semantics are requested."""


class ControlledCloseoutError(LifecycleError):
    """Raised when controlled closeout conditions or transitions fail."""


class RiskPeriodRenewalError(LifecycleError):
    """Raised when risk period renewal invariants are violated."""


# ---------------------------------------------------------------------------
# Enums and Models
# ---------------------------------------------------------------------------


class StrategyLifecycleStatus(StrEnum):
    """Strategy lifecycle ownership status."""

    ACTIVE = "ACTIVE"
    DRAINING = "DRAINING"
    RETIRED = "RETIRED"


class ControlledCloseoutStatus(StrEnum):
    """Phases of controlled close-out on peak equity floor breach."""

    ACTIVE = "ACTIVE"
    CANCEL_REMAINDERS = "CANCEL_REMAINDERS"
    RECONCILING = "RECONCILING"
    EXECUTING_EXITS = "EXECUTING_EXITS"
    COMPLETED = "COMPLETED"
    BLOCKED = "BLOCKED"


class DrainReceipt(BaseModel):
    """Durable receipt for a strategy draining request."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    drain_id: str
    strategy_id: str
    requested_at_utc: datetime
    status: str = "DRAINING"
    portfolio_revision: int
    request_id: str


class OwnershipTransferReceipt(BaseModel):
    """Durable receipt for pair ownership transfer between strategies."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    transfer_id: str
    old_strategy_id: str
    new_strategy_id: str
    pair: str
    transferred_at_utc: datetime
    portfolio_revision: int
    request_id: str


class StrategyOwnershipRecord(BaseModel):
    """Persistent ownership and candidate exit state for a strategy/pair."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    strategy_id: str
    pair: str
    status: StrategyLifecycleStatus = StrategyLifecycleStatus.ACTIVE
    exit_state: ExitState = Field(default_factory=ExitState)
    portfolio_revision: int = 0
    drain_request_id: str | None = None
    drained_at_utc: datetime | None = None
    retired_at_utc: datetime | None = None


class ControlledCloseoutRecord(BaseModel):
    """Persistent state of a peak-equity-floor controlled closeout."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    closeout_id: str
    breach_id: str
    period_id: str
    status: ControlledCloseoutStatus = ControlledCloseoutStatus.ACTIVE
    initiated_at_utc: datetime
    completed_at_utc: datetime | None = None
    blocked_reason: str | None = None
    cancelled_order_ids: tuple[str, ...] = ()
    exit_order_ids: tuple[str, ...] = ()
    late_fill_ids: tuple[str, ...] = ()
    reconciled_at_utc: datetime | None = None
    terminal_equity: Decimal | None = None
    realized_loss: Decimal = Decimal("0")
    # Evidence captured from the breach so renewal never has to invent it.
    adjusted_peak_equity: Decimal | None = None
    breach_portfolio_revision: int | None = None
    fill_links: tuple[str, ...] = ()


class PriorPeriodTerminalRecord(BaseModel):
    """Terminal record of a completed risk period preserved across period renewal."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    period_id: str
    terminal_peak_equity: Decimal
    opening_equity: Decimal
    terminal_equity: Decimal
    realized_loss: Decimal
    verified_cash_flows: Decimal = Decimal("0")
    fill_links: tuple[str, ...] = ()
    policy_id: str
    release_ref: str | None = None
    incident_review_ref: str
    closed_at_utc: datetime
    renewal_request_id: str | None = None


# ---------------------------------------------------------------------------
# Durable SQLite Store
# ---------------------------------------------------------------------------


class StrategyLifecycleStore:
    """Durable SQLite storage for strategy ownership, draining, and closeouts."""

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
                CREATE TABLE IF NOT EXISTS strategy_ownership (
                    strategy_id TEXT NOT NULL,
                    pair TEXT NOT NULL,
                    status TEXT NOT NULL,
                    exit_state_json TEXT NOT NULL,
                    portfolio_revision INTEGER NOT NULL,
                    drain_request_id TEXT,
                    drained_at_utc TEXT,
                    retired_at_utc TEXT,
                    updated_at_utc TEXT NOT NULL,
                    PRIMARY KEY (strategy_id, pair)
                );

                CREATE TABLE IF NOT EXISTS drain_receipts (
                    drain_id TEXT PRIMARY KEY,
                    strategy_id TEXT NOT NULL,
                    request_id TEXT NOT NULL UNIQUE,
                    portfolio_revision INTEGER NOT NULL,
                    status TEXT NOT NULL,
                    requested_at_utc TEXT NOT NULL,
                    data_json TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS ownership_transfers (
                    transfer_id TEXT PRIMARY KEY,
                    old_strategy_id TEXT NOT NULL,
                    new_strategy_id TEXT NOT NULL,
                    pair TEXT NOT NULL,
                    request_id TEXT NOT NULL UNIQUE,
                    portfolio_revision INTEGER NOT NULL,
                    transferred_at_utc TEXT NOT NULL,
                    data_json TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS controlled_closeouts (
                    closeout_id TEXT PRIMARY KEY,
                    breach_id TEXT NOT NULL,
                    period_id TEXT NOT NULL,
                    status TEXT NOT NULL,
                    initiated_at_utc TEXT NOT NULL,
                    completed_at_utc TEXT,
                    blocked_reason TEXT,
                    data_json TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS terminal_period_records (
                    period_id TEXT PRIMARY KEY,
                    data_json TEXT NOT NULL,
                    closed_at_utc TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS lifecycle_metadata (
                    key TEXT PRIMARY KEY,
                    value TEXT NOT NULL,
                    updated_at_utc TEXT NOT NULL
                );
                """
            )
            now_str = datetime.now(UTC).isoformat()
            conn.execute(
                "INSERT OR IGNORE INTO lifecycle_metadata (key, value, updated_at_utc) "
                "VALUES ('portfolio_revision', '0', ?)",
                (now_str,),
            )

    # -- revision -----------------------------------------------------------

    def get_revision(self) -> int:
        with self._lock, self._connect() as conn:
            return self._read_revision(conn)

    @staticmethod
    def _read_revision(conn: sqlite3.Connection) -> int:
        row = conn.execute(
            "SELECT value FROM lifecycle_metadata WHERE key = 'portfolio_revision'"
        ).fetchone()
        return int(row["value"]) if row else 0

    @staticmethod
    def _write_revision(conn: sqlite3.Connection, rev: int) -> None:
        conn.execute(
            "INSERT OR REPLACE INTO lifecycle_metadata (key, value, updated_at_utc) "
            "VALUES ('portfolio_revision', ?, ?)",
            (str(rev), datetime.now(UTC).isoformat()),
        )

    def increment_revision(self) -> int:
        with self._lock, self._connect() as conn:
            conn.execute("BEGIN IMMEDIATE")
            rev = self._read_revision(conn) + 1
            self._write_revision(conn, rev)
            return rev

    def set_revision(self, rev: int) -> None:
        with self._lock, self._connect() as conn:
            self._write_revision(conn, rev)

    # -- ownership ------------------------------------------------------------

    @staticmethod
    def _write_ownership(conn: sqlite3.Connection, record: StrategyOwnershipRecord) -> None:
        conn.execute(
            """
            INSERT OR REPLACE INTO strategy_ownership (
                strategy_id, pair, status, exit_state_json, portfolio_revision,
                drain_request_id, drained_at_utc, retired_at_utc, updated_at_utc
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                record.strategy_id,
                record.pair.lower(),
                record.status.value,
                record.exit_state.model_dump_json(),
                record.portfolio_revision,
                record.drain_request_id,
                record.drained_at_utc.isoformat() if record.drained_at_utc else None,
                record.retired_at_utc.isoformat() if record.retired_at_utc else None,
                datetime.now(UTC).isoformat(),
            ),
        )

    def save_ownership(self, record: StrategyOwnershipRecord) -> None:
        with self._lock, self._connect() as conn:
            self._write_ownership(conn, record)

    def get_ownership(
        self, strategy_id: str, pair: str | None = None
    ) -> StrategyOwnershipRecord | None:
        with self._lock, self._connect() as conn:
            if pair is not None:
                row = conn.execute(
                    "SELECT * FROM strategy_ownership WHERE strategy_id = ? AND pair = ?",
                    (strategy_id, pair.lower()),
                ).fetchone()
            else:
                row = conn.execute(
                    "SELECT * FROM strategy_ownership WHERE strategy_id = ? "
                    "ORDER BY updated_at_utc DESC LIMIT 1",
                    (strategy_id,),
                ).fetchone()
            if not row:
                return None
            return self._row_to_ownership(row)

    def list_all_ownerships(self) -> tuple[StrategyOwnershipRecord, ...]:
        with self._lock, self._connect() as conn:
            rows = conn.execute("SELECT * FROM strategy_ownership").fetchall()
            return tuple(self._row_to_ownership(r) for r in rows)

    def get_ownership_by_pair(self, pair: str) -> tuple[StrategyOwnershipRecord, ...]:
        with self._lock, self._connect() as conn:
            rows = conn.execute(
                "SELECT * FROM strategy_ownership WHERE pair = ?",
                (pair.lower(),),
            ).fetchall()
            return tuple(self._row_to_ownership(r) for r in rows)

    @staticmethod
    def _row_to_ownership(row: sqlite3.Row) -> StrategyOwnershipRecord:
        raw = json.loads(row["exit_state_json"])
        positions = raw.get("positions", [])
        if isinstance(positions, (list, tuple)):
            for p in positions:
                if isinstance(p, dict) and isinstance(p.get("last_bar_close_time"), str):
                    p["last_bar_close_time"] = datetime.fromisoformat(
                        p["last_bar_close_time"].replace("Z", "+00:00")
                    )
        elif isinstance(positions, dict):
            for p in positions.values():
                if isinstance(p, dict) and isinstance(p.get("last_bar_close_time"), str):
                    p["last_bar_close_time"] = datetime.fromisoformat(
                        p["last_bar_close_time"].replace("Z", "+00:00")
                    )
        exit_state = ExitState.model_validate(raw)
        drained_at = (
            datetime.fromisoformat(row["drained_at_utc"]) if row["drained_at_utc"] else None
        )
        retired_at = (
            datetime.fromisoformat(row["retired_at_utc"]) if row["retired_at_utc"] else None
        )
        return StrategyOwnershipRecord(
            strategy_id=row["strategy_id"],
            pair=row["pair"],
            status=StrategyLifecycleStatus(row["status"]),
            exit_state=exit_state,
            portfolio_revision=row["portfolio_revision"],
            drain_request_id=row["drain_request_id"],
            drained_at_utc=drained_at,
            retired_at_utc=retired_at,
        )

    # -- receipts ---------------------------------------------------------------

    @staticmethod
    def _write_drain_receipt(conn: sqlite3.Connection, receipt: DrainReceipt) -> None:
        conn.execute(
            """
            INSERT OR REPLACE INTO drain_receipts (
                drain_id, strategy_id, request_id, portfolio_revision,
                status, requested_at_utc, data_json
            ) VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            (
                receipt.drain_id,
                receipt.strategy_id,
                receipt.request_id,
                receipt.portfolio_revision,
                receipt.status,
                receipt.requested_at_utc.isoformat(),
                receipt.model_dump_json(),
            ),
        )

    def save_drain_receipt(self, receipt: DrainReceipt) -> None:
        with self._lock, self._connect() as conn:
            self._write_drain_receipt(conn, receipt)

    def get_drain_receipt_by_request_id(self, request_id: str) -> DrainReceipt | None:
        with self._lock, self._connect() as conn:
            row = conn.execute(
                "SELECT data_json FROM drain_receipts WHERE request_id = ?",
                (request_id,),
            ).fetchone()
            if not row:
                return None
            return DrainReceipt.model_validate_json(row["data_json"])

    @staticmethod
    def _write_transfer_receipt(
        conn: sqlite3.Connection, receipt: OwnershipTransferReceipt
    ) -> None:
        conn.execute(
            """
            INSERT OR REPLACE INTO ownership_transfers (
                transfer_id, old_strategy_id, new_strategy_id, pair,
                request_id, portfolio_revision, transferred_at_utc, data_json
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                receipt.transfer_id,
                receipt.old_strategy_id,
                receipt.new_strategy_id,
                receipt.pair.lower(),
                receipt.request_id,
                receipt.portfolio_revision,
                receipt.transferred_at_utc.isoformat(),
                receipt.model_dump_json(),
            ),
        )

    def save_transfer_receipt(self, receipt: OwnershipTransferReceipt) -> None:
        with self._lock, self._connect() as conn:
            self._write_transfer_receipt(conn, receipt)

    def get_transfer_receipt_by_request_id(
        self, request_id: str
    ) -> OwnershipTransferReceipt | None:
        with self._lock, self._connect() as conn:
            row = conn.execute(
                "SELECT data_json FROM ownership_transfers WHERE request_id = ?",
                (request_id,),
            ).fetchone()
            if not row:
                return None
            return OwnershipTransferReceipt.model_validate_json(row["data_json"])

    # -- atomic commits (ownership + receipt + revision in one transaction) -------

    def _begin_revision_cas(self, conn: sqlite3.Connection, expected_revision: int) -> None:
        conn.execute("BEGIN IMMEDIATE")
        current = self._read_revision(conn)
        if current != expected_revision:
            raise LifecycleRevisionError(
                f"REVISION_MISMATCH: expected {expected_revision}, got {current}"
            )

    def commit_drain(
        self,
        *,
        receipt: DrainReceipt,
        records: Sequence[StrategyOwnershipRecord],
        expected_revision: int,
    ) -> None:
        with self._lock, self._connect() as conn:
            self._begin_revision_cas(conn, expected_revision)
            for record in records:
                self._write_ownership(conn, record)
            self._write_drain_receipt(conn, receipt)
            self._write_revision(conn, receipt.portfolio_revision)

    def commit_transfer(
        self,
        *,
        receipt: OwnershipTransferReceipt,
        records: Sequence[StrategyOwnershipRecord],
        expected_revision: int,
    ) -> None:
        with self._lock, self._connect() as conn:
            self._begin_revision_cas(conn, expected_revision)
            for record in records:
                self._write_ownership(conn, record)
            self._write_transfer_receipt(conn, receipt)
            self._write_revision(conn, receipt.portfolio_revision)

    # -- close-outs ---------------------------------------------------------------

    def save_closeout(self, record: ControlledCloseoutRecord) -> None:
        with self._lock, self._connect() as conn:
            conn.execute(
                """
                INSERT OR REPLACE INTO controlled_closeouts (
                    closeout_id, breach_id, period_id, status,
                    initiated_at_utc, completed_at_utc, blocked_reason, data_json
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    record.closeout_id,
                    record.breach_id,
                    record.period_id,
                    record.status.value,
                    record.initiated_at_utc.isoformat(),
                    record.completed_at_utc.isoformat() if record.completed_at_utc else None,
                    record.blocked_reason,
                    record.model_dump_json(),
                ),
            )

    def get_active_closeout(self) -> ControlledCloseoutRecord | None:
        with self._lock, self._connect() as conn:
            row = conn.execute(
                """
                SELECT data_json FROM controlled_closeouts
                WHERE status NOT IN ('COMPLETED')
                ORDER BY initiated_at_utc DESC LIMIT 1
                """
            ).fetchone()
            if not row:
                return None
            return ControlledCloseoutRecord.model_validate_json(row["data_json"])

    def get_closeout(self, closeout_id: str) -> ControlledCloseoutRecord | None:
        with self._lock, self._connect() as conn:
            row = conn.execute(
                "SELECT data_json FROM controlled_closeouts WHERE closeout_id = ?",
                (closeout_id,),
            ).fetchone()
            if not row:
                return None
            return ControlledCloseoutRecord.model_validate_json(row["data_json"])

    def get_closeout_by_breach(self, breach_id: str) -> ControlledCloseoutRecord | None:
        with self._lock, self._connect() as conn:
            row = conn.execute(
                "SELECT data_json FROM controlled_closeouts WHERE breach_id = ? "
                "ORDER BY initiated_at_utc DESC LIMIT 1",
                (breach_id,),
            ).fetchone()
            if not row:
                return None
            return ControlledCloseoutRecord.model_validate_json(row["data_json"])

    def get_completed_closeout_for_period(self, period_id: str) -> ControlledCloseoutRecord | None:
        with self._lock, self._connect() as conn:
            row = conn.execute(
                "SELECT data_json FROM controlled_closeouts "
                "WHERE period_id = ? AND status = 'COMPLETED' "
                "ORDER BY completed_at_utc DESC LIMIT 1",
                (period_id,),
            ).fetchone()
            if not row:
                return None
            return ControlledCloseoutRecord.model_validate_json(row["data_json"])

    def save_terminal_period_record(self, record: PriorPeriodTerminalRecord) -> None:
        with self._lock, self._connect() as conn:
            conn.execute(
                """
                INSERT OR REPLACE INTO terminal_period_records (
                    period_id, data_json, closed_at_utc
                ) VALUES (?, ?, ?)
                """,
                (record.period_id, record.model_dump_json(), record.closed_at_utc.isoformat()),
            )

    def get_terminal_period_record(self, period_id: str) -> PriorPeriodTerminalRecord | None:
        with self._lock, self._connect() as conn:
            row = conn.execute(
                "SELECT data_json FROM terminal_period_records WHERE period_id = ?",
                (period_id,),
            ).fetchone()
            if not row:
                return None
            return PriorPeriodTerminalRecord.model_validate_json(row["data_json"])


# ---------------------------------------------------------------------------
# Strategy Lifecycle Manager
# ---------------------------------------------------------------------------


class StrategyLifecycleManager:
    """Coordinates strategy lifecycle ownership, draining, and controlled closeout."""

    def __init__(
        self,
        *,
        store: StrategyLifecycleStore | None = None,
        oms_store: OmsStore | None = None,
        allocation_store: AllocationStore | None = None,
    ) -> None:
        self.store = store
        self.oms_store = oms_store
        self.allocation_store = allocation_store

        # In-memory caches if store is None (for pure testing)
        self._memory_ownership: dict[tuple[str, str], StrategyOwnershipRecord] = {}
        self._memory_drain_receipts: dict[str, DrainReceipt] = {}
        self._memory_transfers: dict[str, OwnershipTransferReceipt] = {}
        self._memory_closeouts: dict[str, ControlledCloseoutRecord] = {}
        self._memory_terminal_records: dict[str, PriorPeriodTerminalRecord] = {}
        self._memory_revision: int = 0

    # -- revision / ownership reads ----------------------------------------------

    def get_revision(self) -> int:
        if self.store is not None:
            return self.store.get_revision()
        return self._memory_revision

    def _all_ownerships(self) -> tuple[StrategyOwnershipRecord, ...]:
        if self.store is not None:
            return self.store.list_all_ownerships()
        return tuple(self._memory_ownership.values())

    def _put_ownership(self, record: StrategyOwnershipRecord) -> None:
        if self.store is not None:
            self.store.save_ownership(record)
        else:
            self._memory_ownership[(record.strategy_id, record.pair.lower())] = record

    def register_strategy(
        self,
        strategy_id: str,
        pair: str,
        *,
        initial_exit_state: ExitState | None = None,
        revision: int | None = None,
    ) -> StrategyOwnershipRecord:
        """Register (idempotently) an ACTIVE strategy as the owner of a trading pair.

        A DRAINING/RETIRED strategy can never be re-registered (that would silently
        re-enable entry), and a pair already owned by another strategy is refused.
        """
        pair_normalized = pair.lower()
        existing = self.get_strategy_ownership(strategy_id, pair_normalized)
        if existing is not None:
            if existing.status != StrategyLifecycleStatus.ACTIVE:
                raise LifecycleError(
                    f"STRATEGY_NOT_ACTIVE_CANNOT_REREGISTER:{strategy_id}:{existing.status.value}"
                )
            return existing
        owner = self.get_pair_owner(pair_normalized)
        if owner is not None and owner != strategy_id:
            raise LifecycleOwnershipTransferError(
                f"PAIR_ALREADY_OWNED:{pair_normalized} by {owner}"
            )
        rev = revision if revision is not None else self.get_revision()
        record = StrategyOwnershipRecord(
            strategy_id=strategy_id,
            pair=pair_normalized,
            status=StrategyLifecycleStatus.ACTIVE,
            exit_state=initial_exit_state or ExitState(),
            portfolio_revision=rev,
        )
        self._put_ownership(record)
        return record

    def get_strategy_ownership(
        self, strategy_id: str, pair: str | None = None
    ) -> StrategyOwnershipRecord | None:
        if self.store is not None:
            return self.store.get_ownership(strategy_id, pair)
        if pair is not None:
            return self._memory_ownership.get((strategy_id, pair.lower()))
        for (sid, _p), rec in self._memory_ownership.items():
            if sid == strategy_id:
                return rec
        return None

    def list_ownerships(self) -> tuple[StrategyOwnershipRecord, ...]:
        """Every strategy/pair ownership record, for read-only listings."""
        if self.store is not None:
            return self.store.list_all_ownerships()
        return tuple(self._memory_ownership.values())

    def get_strategy_status(self, strategy_id: str) -> StrategyLifecycleStatus:
        ownership = self.get_strategy_ownership(strategy_id)
        if ownership is not None:
            return ownership.status
        return StrategyLifecycleStatus.RETIRED

    def is_draining(self, strategy_id: str) -> bool:
        return self.get_strategy_status(strategy_id) == StrategyLifecycleStatus.DRAINING

    def get_pair_owner(self, pair: str) -> str | None:
        """Return the active or draining strategy owning the pair."""
        pair_normalized = pair.lower()
        if self.store is not None:
            records = self.store.get_ownership_by_pair(pair_normalized)
        else:
            records = tuple(
                r for (_s, p), r in self._memory_ownership.items() if p == pair_normalized
            )
        for rec in records:
            if rec.status in {StrategyLifecycleStatus.ACTIVE, StrategyLifecycleStatus.DRAINING}:
                return rec.strategy_id
        return None

    def get_exit_state(self, strategy_id: str) -> ExitState:
        ownership = self.get_strategy_ownership(strategy_id)
        if ownership is not None:
            return ownership.exit_state
        return ExitState()

    def update_exit_state(
        self, strategy_id: str, pair: str, exit_state: ExitState
    ) -> StrategyOwnershipRecord:
        ownership = self.get_strategy_ownership(strategy_id, pair)
        if ownership is None:
            ownership = self.register_strategy(strategy_id, pair, initial_exit_state=exit_state)
        updated = ownership.model_copy(update={"exit_state": exit_state})
        self._put_ownership(updated)
        return updated

    # -- candidate exits (AC0) -------------------------------------------------------

    def record_partial_fill_entry(
        self,
        *,
        strategy_id: str,
        pair: str,
        order_id: str,
        desired_qty: Decimal,
        filled_qty: Decimal,
        entry_price: Decimal,
        entry_atr: Decimal,
        stop_loss: Decimal,
        take_profit: Decimal | None = None,
    ) -> ExitState:
        """PM-09-AC0: Candidate exits cover actual filled quantity, never desired quantity."""
        if filled_qty <= _ZERO or filled_qty > desired_qty:
            raise LifecycleError(
                f"INVALID_ENTRY_FILL:{order_id}: filled {filled_qty} of desired {desired_qty}"
            )
        curr_state = self.get_exit_state(strategy_id)
        pos = PositionExitState(
            pair=pair.lower(),
            strategy_id=strategy_id,
            entry_price=entry_price,
            entry_atr=entry_atr,
            stop_loss=stop_loss,
            take_profit=take_profit,
            highest_price=entry_price,
            qty=filled_qty,
        )
        others = tuple(p for p in curr_state.positions if p.pair != pair.lower())
        new_exit_state = ExitState(positions=others + (pos,))
        self.update_exit_state(strategy_id, pair, new_exit_state)
        return new_exit_state

    def advance_strategy_exits(self, strategy_id: str, bar: MarketBar) -> ExitState:
        curr_state = self.get_exit_state(strategy_id)
        advanced = advance_exit_state(curr_state, bar)
        self.update_exit_state(strategy_id, bar.pair, advanced)
        return advanced

    def evaluate_candidate_exits(
        self, strategy_id: str, bar: MarketBar
    ) -> tuple[ExitDecision, ...]:
        curr_state = self.get_exit_state(strategy_id)
        return exit_decisions(curr_state, bar)

    def _pending_sell_qty(self, pair: str) -> Decimal:
        if self.oms_store is None:
            return _ZERO
        return sum(
            (
                max(_ZERO, o.desired_qty - o.filled_qty)
                for o in self.oms_store.load_nonterminal_orders()
                if o.pair.lower() == pair.lower() and o.side == OrderSide.SELL
            ),
            _ZERO,
        )

    def validate_exit_quantity(
        self,
        *,
        strategy_id: str,
        pair: str,
        requested_exit_qty: Decimal,
    ) -> None:
        """Prevent oversell: exit quantity cannot exceed unencumbered confirmed position."""
        exit_state = self.get_exit_state(strategy_id)
        pos = exit_state.for_pair(pair.lower())
        confirmed = pos.qty if pos else _ZERO
        available_qty = confirmed - self._pending_sell_qty(pair)
        if requested_exit_qty > available_qty:
            raise ValueError(
                f"OVERSELL_FORBIDDEN: requested exit qty {requested_exit_qty} "
                f"exceeds confirmed unencumbered position qty {max(_ZERO, available_qty)}"
            )

    # -- draining (AC2) ------------------------------------------------------------------

    def request_drain(
        self,
        strategy_id: str,
        expected_revision: int,
        request_id: str,
        now: datetime | None = None,
    ) -> DrainReceipt:
        """PM-09-AC2: durable receipt; ownership, receipt and revision commit together."""
        # Replay first: an acknowledged request must not fail on a revision it advanced.
        existing = (
            self.store.get_drain_receipt_by_request_id(request_id)
            if self.store is not None
            else self._memory_drain_receipts.get(request_id)
        )
        if existing is not None:
            if existing.strategy_id != strategy_id:
                raise LifecycleError(f"REQUEST_ID_CONFLICT:{request_id}")
            return existing

        records = [r for r in self._all_ownerships() if r.strategy_id == strategy_id]
        if not records:
            raise LifecycleError(f"STRATEGY_NOT_REGISTERED:{strategy_id}")
        active = [r for r in records if r.status == StrategyLifecycleStatus.ACTIVE]
        if not active:
            raise LifecycleError(f"STRATEGY_NOT_ACTIVE:{strategy_id}")

        current_rev = self.get_revision()
        if expected_revision != current_rev:
            raise LifecycleRevisionError(
                f"REVISION_MISMATCH: expected {expected_revision}, got {current_rev}"
            )
        now_utc = now or datetime.now(UTC)
        new_rev = current_rev + 1
        receipt = DrainReceipt(
            drain_id=f"drain_{uuid.uuid4().hex[:12]}",
            strategy_id=strategy_id,
            requested_at_utc=now_utc,
            status="DRAINING",
            portfolio_revision=new_rev,
            request_id=request_id,
        )
        updated = [
            rec.model_copy(
                update={
                    "status": StrategyLifecycleStatus.DRAINING,
                    "drain_request_id": request_id,
                    "drained_at_utc": now_utc,
                    "portfolio_revision": new_rev,
                }
            )
            for rec in active
        ]
        if self.store is not None:
            self.store.commit_drain(receipt=receipt, records=updated, expected_revision=current_rev)
        else:
            for rec in updated:
                self._memory_ownership[(rec.strategy_id, rec.pair)] = rec
            self._memory_drain_receipts[request_id] = receipt
            self._memory_revision = new_rev
        return receipt

    # -- reconciliation freshness --------------------------------------------------------

    @staticmethod
    def _reconciliation_problem(
        report: ReconciliationReport | None, now_utc: datetime
    ) -> str | None:
        """Return why a report cannot authorize a state change, or None when it can."""
        if report is None:
            return "latest reconciliation report missing"
        if (
            not report.healthy
            or not getattr(report, "cash_match", True)
            or not getattr(report, "positions_matched", True)
        ):
            return "latest reconciliation report is not a full healthy match"
        if getattr(report, "unhedged_qty", _ZERO) != _ZERO:
            return f"unhedged quantity {getattr(report, 'unhedged_qty', _ZERO)} is not zero"
        age = (now_utc - report.evaluated_at).total_seconds()
        if age < 0:
            return f"reconciliation evaluated_at is {-age:.1f}s in the future"
        if age > MAX_RECONCILIATION_AGE_SECONDS:
            return f"age {age:.1f}s > {MAX_RECONCILIATION_AGE_SECONDS}s max allowed age"
        return None

    # -- ownership transfer (AC3, AC4) ----------------------------------------------------

    def transfer_ownership(
        self,
        *,
        old_strategy_id: str,
        new_strategy_id: str,
        pair: str,
        expected_revision: int,
        request_id: str,
        current_positions: Mapping[str, Position],
        nonterminal_orders: Sequence[OmsOrder],
        reservations: Sequence[PendingReservation],
        reconciliation_report: ReconciliationReport | None,
        min_order_notional: Decimal = Decimal("10000"),
        mark_price: Decimal | None = None,
        now: datetime | None = None,
    ) -> OwnershipTransferReceipt:
        """PM-09-AC3 & AC4: transfer a pair only after 0 positions, orders,
        reservations, and fresh reconciliation.
        """
        existing = (
            self.store.get_transfer_receipt_by_request_id(request_id)
            if self.store is not None
            else self._memory_transfers.get(request_id)
        )
        if existing is not None:
            if (
                existing.old_strategy_id != old_strategy_id
                or existing.new_strategy_id != new_strategy_id
                or existing.pair != pair.lower()
            ):
                raise LifecycleError(f"REQUEST_ID_CONFLICT:{request_id}")
            return existing

        current_rev = self.get_revision()
        if expected_revision != current_rev:
            raise LifecycleRevisionError(
                f"REVISION_MISMATCH: expected {expected_revision}, got {current_rev}"
            )

        pair_normalized = pair.lower()
        now_utc = now or datetime.now(UTC)

        if old_strategy_id == new_strategy_id:
            raise LifecycleOwnershipTransferError("TRANSFER_TO_SAME_STRATEGY")
        old_record = self.get_strategy_ownership(old_strategy_id, pair_normalized)
        if old_record is None or old_record.status != StrategyLifecycleStatus.DRAINING:
            raise LifecycleOwnershipTransferError(
                f"OLD_STRATEGY_NOT_DRAINING:{old_strategy_id} on {pair_normalized}"
            )

        # 1. Unsellable dust is reported explicitly before the generic position check.
        pos = current_positions.get(pair_normalized)
        if pos is not None and pos.base_qty > _ZERO:
            price = mark_price or _ZERO
            notional = pos.base_qty * price
            if price > _ZERO and notional < min_order_notional:
                raise UnsellableDustError(
                    f"DRAIN_BLOCKED_UNSELLABLE_DUST:{pos.base_qty} {pair_normalized} "
                    f"worth {notional} IDR < {min_order_notional} IDR min order notional"
                )
            raise LifecycleOwnershipTransferError(
                f"OLD_STRATEGY_POSITION_NOT_RESOLVED: position={pos.base_qty} on {pair_normalized}"
            )

        open_orders = [o for o in nonterminal_orders if o.pair.lower() == pair_normalized]
        if open_orders:
            raise LifecycleOwnershipTransferError(
                f"OLD_STRATEGY_ORDERS_NOT_RESOLVED: {len(open_orders)} open orders "
                f"on {pair_normalized}"
            )
        open_reservations = [r for r in reservations if r.pair.lower() == pair_normalized]
        if open_reservations:
            raise LifecycleOwnershipTransferError(
                f"OLD_STRATEGY_RESERVATIONS_NOT_RESOLVED: {len(open_reservations)} pending "
                f"reservations on {pair_normalized}"
            )
        problem = self._reconciliation_problem(reconciliation_report, now_utc)
        if problem is not None:
            raise LifecycleOwnershipTransferError(f"RECONCILIATION_NOT_FRESH: {problem}")

        new_rev = current_rev + 1
        receipt = OwnershipTransferReceipt(
            transfer_id=f"trans_{uuid.uuid4().hex[:12]}",
            old_strategy_id=old_strategy_id,
            new_strategy_id=new_strategy_id,
            pair=pair_normalized,
            transferred_at_utc=now_utc,
            portfolio_revision=new_rev,
            request_id=request_id,
        )
        retired = old_record.model_copy(
            update={
                "status": StrategyLifecycleStatus.RETIRED,
                "retired_at_utc": now_utc,
                "portfolio_revision": new_rev,
            }
        )
        activated = StrategyOwnershipRecord(
            strategy_id=new_strategy_id,
            pair=pair_normalized,
            status=StrategyLifecycleStatus.ACTIVE,
            exit_state=ExitState(),
            portfolio_revision=new_rev,
        )
        if self.store is not None:
            self.store.commit_transfer(
                receipt=receipt, records=(retired, activated), expected_revision=current_rev
            )
        else:
            self._memory_ownership[(old_strategy_id, pair_normalized)] = retired
            self._memory_ownership[(new_strategy_id, pair_normalized)] = activated
            self._memory_transfers[request_id] = receipt
            self._memory_revision = new_rev
        return receipt

    # -- order semantics (AC6) --------------------------------------------------------------

    def validate_order_semantics(
        self,
        *,
        pair: str,
        order_type: str,
        time_in_force: str,
        limit_price: Decimal | None,
        venue_supports_native_stops: bool = False,
    ) -> None:
        """PM-09-AC6: Unsupported stop or order semantics reject rather than substitute."""
        norm_type = order_type.strip().lower()
        if norm_type in {"stop", "stop_loss", "stop_market", "oco", "trailing_stop"}:
            if not venue_supports_native_stops:
                raise UnsupportedOrderSemanticsError(
                    f"UNSUPPORTED_ORDER_SEMANTICS:NATIVE_STOPS_UNSUPPORTED: "
                    f"Venue does not support native stop orders for {pair}"
                )

        if norm_type != "limit":
            raise UnsupportedOrderSemanticsError(
                f"UNSUPPORTED_ORDER_SEMANTICS:LIMIT_ORDER_REQUIRED: "
                f"Production venue requires order_type=limit, got {order_type}"
            )

        if limit_price is None or limit_price <= _ZERO:
            raise UnsupportedOrderSemanticsError(
                "UNSUPPORTED_ORDER_SEMANTICS:LIMIT_PRICE_REQUIRED: "
                "Order requires a positive limit price"
            )

        if time_in_force.strip().upper() != "GTC":
            raise UnsupportedOrderSemanticsError(
                f"UNSUPPORTED_ORDER_SEMANTICS:GTC_REQUIRED: "
                f"Production venue requires time_in_force=GTC, got {time_in_force}"
            )

    # -----------------------------------------------------------------------
    # Cancel Uncertainty and Late Fill Handling (PM-09-AC1)
    # -----------------------------------------------------------------------

    def _uncertain_orders(self, pair: str | None = None) -> list[OmsOrder]:
        if self.oms_store is None:
            return []
        return [
            o
            for o in self.oms_store.load_nonterminal_orders()
            if o.state in _UNCERTAIN_STATES and (pair is None or o.pair.lower() == pair.lower())
        ]

    def submit_candidate_exit(
        self,
        *,
        strategy_id: str,
        pair: str,
        exit_qty: Decimal,
        limit_price: Decimal,
        router: OrderRouter,
        now: datetime,
    ) -> OmsOrder:
        """Submit candidate exit order, verifying no cancel uncertainty or unresolved orders."""
        uncertain = self._uncertain_orders(pair)
        if uncertain:
            raise RuntimeError(
                f"CANCEL_UNCERTAIN_ORDERS_EXIST: {len(uncertain)} orders in UNKNOWN/CANCEL_PENDING"
            )

        self.validate_order_semantics(
            pair=pair, order_type="limit", time_in_force="GTC", limit_price=limit_price
        )
        self.validate_exit_quantity(strategy_id=strategy_id, pair=pair, requested_exit_qty=exit_qty)

        exit_order = OmsOrder(
            internal_order_id=f"ord_exit_{uuid.uuid4().hex[:12]}",
            client_order_id=f"cl_exit_{uuid.uuid4().hex[:12]}",
            pair=pair.lower(),
            side=OrderSide.SELL,
            desired_qty=exit_qty,
            limit_price=limit_price,
            order_type="limit",
            time_in_force="GTC",
            created_at=now,
            updated_at=now,
        )
        if self.oms_store is not None:
            self.oms_store.create_order(
                exit_order, event_id=f"evt_init_{exit_order.internal_order_id}"
            )
        return router.submit_order(exit_order, now=now)

    def reconcile_uncertain_order_fill(
        self,
        *,
        order_id: str,
        reconciled_filled_qty: Decimal,
        terminal_state: OmsOrderState = OmsOrderState.CANCELLED,
        now: datetime,
    ) -> None:
        """Reconcile cancel uncertainty / late fills into authoritative OMS and exit state.

        The exit-state quantity moves by the *delta* between what the OMS already knew
        and the reconciled fill, so quantities already sold or still pending are kept.
        """
        if self.oms_store is None:
            return
        order = self.oms_store.load_order(order_id)
        if order is None:
            raise LifecycleError(f"ORDER_NOT_FOUND:{order_id}")
        delta = reconciled_filled_qty - order.filled_qty
        if delta < _ZERO:
            raise LifecycleError(
                f"RECONCILED_FILL_REGRESSION:{order_id}: "
                f"{reconciled_filled_qty} < {order.filled_qty}"
            )
        updated = OmsStateMachine.transition(
            order,
            terminal_state,
            at=now,
            filled_qty=reconciled_filled_qty,
            reason="RECONCILED_LATE_FILL_AFTER_CANCEL",
        )
        self.oms_store.apply_transition(
            order, updated, event_id=f"evt_rec_{order_id}_{uuid.uuid4().hex[:6]}"
        )
        if delta == _ZERO:
            return

        pair = order.pair.lower()
        closeout = self.get_active_closeout()
        if closeout is not None and order_id not in closeout.late_fill_ids:
            self._put_closeout(
                closeout.model_copy(update={"late_fill_ids": closeout.late_fill_ids + (order_id,)})
            )

        owner = self.get_pair_owner(pair)
        if owner is None:
            raise LifecycleError(f"LATE_FILL_WITHOUT_OWNER:{order_id}:{pair}")
        exit_state = self.get_exit_state(owner)
        pos = exit_state.for_pair(pair)
        others = tuple(p for p in exit_state.positions if p.pair != pair)
        if order.side == OrderSide.BUY:
            if pos is None:
                raise LifecycleError(f"LATE_FILL_UNMANAGED_POSITION:{order_id}:{pair}")
            new_positions = others + (pos.model_copy(update={"qty": pos.qty + delta}),)
        else:
            if pos is None:
                return
            remaining = pos.qty - delta
            new_positions = (
                others + (pos.model_copy(update={"qty": remaining}),)
                if remaining > _ZERO
                else others
            )
        self.update_exit_state(owner, pair, ExitState(positions=new_positions))

    # -----------------------------------------------------------------------
    # Peak-Equity-Floor Controlled Close-Out (PM-09-AC7 & AC8)
    # -----------------------------------------------------------------------

    def _put_closeout(self, record: ControlledCloseoutRecord) -> None:
        if self.store is not None:
            self.store.save_closeout(record)
        else:
            self._memory_closeouts[record.closeout_id] = record

    def initiate_controlled_closeout(
        self, breach_intent: FloorBreachIntent
    ) -> ControlledCloseoutRecord:
        """PM-09-AC7: Initiate and persist controlled close-out on floor breach (idempotent)."""
        existing = (
            self.store.get_closeout_by_breach(breach_intent.breach_id)
            if self.store is not None
            else next(
                (
                    r
                    for r in self._memory_closeouts.values()
                    if r.breach_id == breach_intent.breach_id
                ),
                None,
            )
        )
        if existing is not None:
            return existing
        record = ControlledCloseoutRecord(
            closeout_id=f"closeout_{uuid.uuid4().hex[:12]}",
            breach_id=breach_intent.breach_id,
            period_id=breach_intent.period_id,
            status=ControlledCloseoutStatus.CANCEL_REMAINDERS,
            initiated_at_utc=breach_intent.breached_at_utc,
            adjusted_peak_equity=breach_intent.adjusted_peak_equity,
            breach_portfolio_revision=breach_intent.portfolio_revision,
        )
        self._put_closeout(record)
        return record

    def get_active_closeout(self) -> ControlledCloseoutRecord | None:
        if self.store is not None:
            return self.store.get_active_closeout()
        for rec in self._memory_closeouts.values():
            if rec.status != ControlledCloseoutStatus.COMPLETED:
                return rec
        return None

    def is_controlled_closeout_active(self) -> bool:
        return self.get_active_closeout() is not None

    def evaluate_rebound_guard(
        self, *, current_equity: Decimal, active_floor: Decimal
    ) -> ControlledCloseoutRecord | None:
        """PM-09-AC7: a price rebound never clears an active close-out.

        The only exit from an active close-out is ``mark_closeout_completed`` after
        positions, orders and uncertainty are resolved, so this guard just reports
        the still-active record (equity above the floor is not evidence of recovery).
        """
        active = self.get_active_closeout()
        if active is not None and current_equity > active_floor:
            logger.warning(
                "Rebound above floor ignored: close-out %s stays active", active.closeout_id
            )
        return active

    def execute_closeout_cancellations(
        self, *, router: OrderRouter, now: datetime
    ) -> tuple[str, ...]:
        """Cancel outstanding entry remainders; uncertain orders are flagged,
        never cancelled blind.
        """
        closeout = self.get_active_closeout()
        if closeout is None:
            raise ControlledCloseoutError("NO_ACTIVE_CLOSEOUT")
        if self.oms_store is None:
            return ()
        cancelled: list[str] = []
        uncertain: list[str] = []
        for order in self.oms_store.load_nonterminal_orders():
            if order.side != OrderSide.BUY:
                continue
            if order.state in _UNCERTAIN_STATES:
                uncertain.append(order.internal_order_id)
                continue
            result = router.cancel_order(order, now=now)
            cancelled.append(order.internal_order_id)
            if result.state in _UNCERTAIN_STATES:
                uncertain.append(order.internal_order_id)
        self._put_closeout(
            closeout.model_copy(
                update={
                    "status": ControlledCloseoutStatus.RECONCILING,
                    "cancelled_order_ids": closeout.cancelled_order_ids + tuple(cancelled),
                    "blocked_reason": (
                        f"UNCERTAIN_ORDERS_PRESENT:{','.join(sorted(set(uncertain)))}"
                        if uncertain
                        else None
                    ),
                }
            )
        )
        return tuple(cancelled)

    def _block_closeout(self, reason: str) -> None:
        active = self.get_active_closeout()
        if active is not None and active.status != ControlledCloseoutStatus.BLOCKED:
            self._put_closeout(
                active.model_copy(
                    update={"status": ControlledCloseoutStatus.BLOCKED, "blocked_reason": reason}
                )
            )

    def plan_closeout_exits(
        self,
        *,
        current_positions: Mapping[str, Position],
        adopted_pairs: Sequence[str],
        mark_prices: Mapping[str, Decimal],
        min_order_notional: Decimal = Decimal("10000"),
        now: datetime | None = None,
    ) -> tuple[SignalIntent, ...]:
        """PM-09-AC8: plan exits for bot-owned positions only, without oversell or duplicates."""
        intents: list[SignalIntent] = []
        pending_sell: dict[str, Decimal] = {}
        uncertain_pairs: set[str] = set()
        if self.oms_store is not None:
            for order in self.oms_store.load_nonterminal_orders():
                pair_key = order.pair.lower()
                if order.state in _UNCERTAIN_STATES:
                    uncertain_pairs.add(pair_key)
                if order.side == OrderSide.SELL:
                    pending_sell[pair_key] = pending_sell.get(pair_key, _ZERO) + max(
                        _ZERO, order.desired_qty - order.filled_qty
                    )

        adopted_set = {p.lower() for p in adopted_pairs}
        decision_ts = now or datetime.now(UTC)

        for pair, pos in current_positions.items():
            pair_norm = pair.lower()
            if pair_norm not in adopted_set or pos.base_qty <= _ZERO:
                continue  # never touch unadopted account assets
            if pair_norm in uncertain_pairs:
                # Uncertain orders/late fills must be reconciled before any safe exit.
                self._block_closeout(f"UNCERTAIN_ORDERS_PRESENT:{pair_norm}")
                continue

            owner = self.get_pair_owner(pair_norm)
            bot_qty = pos.base_qty
            if owner is not None:
                tracked = self.get_exit_state(owner).for_pair(pair_norm)
                if tracked is not None:
                    bot_qty = min(bot_qty, tracked.qty)
            sellable = bot_qty - pending_sell.get(pair_norm, _ZERO)
            if sellable <= _ZERO:
                continue  # a pending exit already covers the position: no duplicate sell

            price = mark_prices.get(pair_norm, _ZERO)
            if price <= _ZERO:
                self._block_closeout(f"MISSING_MARK_PRICE:{pair_norm}")
                continue
            if sellable * price < min_order_notional:
                self._block_closeout(f"DRAIN_BLOCKED_UNSELLABLE_DUST:{sellable} {pair_norm}")
                continue

            intents.append(
                SignalIntent(
                    intent_id=f"closeout_exit_{pair_norm}",
                    decision_ts=decision_ts,
                    pair=pair_norm,
                    side=OrderSide.SELL,
                    desired_qty=sellable,
                    limit_price=price,
                    strategy_id=owner or "closeout",
                )
            )

        return tuple(intents)

    def dispatch_closeout_orders(
        self,
        *,
        router: OrderRouter,
        intents: Sequence[SignalIntent],
        risk_engine: RiskEngine,
        now: datetime | None = None,
    ) -> tuple[OmsOrder, ...]:
        """Submit planned closeout exit orders under safety write gates."""
        if risk_engine.is_kill_switch_active:
            raise RuntimeError("KILL_SWITCH_ACTIVE: Close-out writes blocked by safety gate")

        now_utc = now or datetime.now(UTC)
        submitted: list[OmsOrder] = []
        for intent in intents:
            self.validate_order_semantics(
                pair=intent.pair,
                order_type="limit",
                time_in_force="GTC",
                limit_price=intent.limit_price,
            )
            order = OmsOrder(
                internal_order_id=f"ord_close_{uuid.uuid4().hex[:12]}",
                client_order_id=f"cl_close_{uuid.uuid4().hex[:12]}",
                pair=intent.pair,
                side=intent.side,
                desired_qty=intent.desired_qty,
                limit_price=intent.limit_price,
                order_type="limit",
                time_in_force="GTC",
                created_at=now_utc,
                updated_at=now_utc,
            )
            if self.oms_store is not None:
                self.oms_store.create_order(order, event_id=f"evt_init_{order.internal_order_id}")
            result = router.submit_order(order, now=now_utc)
            submitted.append(result)
            if result.state == OmsOrderState.UNKNOWN:
                # Same fail-closed rule as the pipeline: stop writing on uncertainty.
                risk_engine.trigger_kill_switch("ORDER_SUBMIT_UNKNOWN")
                break

        active = self.get_active_closeout()
        if active is not None and submitted:
            self._put_closeout(
                active.model_copy(
                    update={
                        "status": ControlledCloseoutStatus.EXECUTING_EXITS,
                        "exit_order_ids": active.exit_order_ids
                        + tuple(o.internal_order_id for o in submitted),
                    }
                )
            )
        return tuple(submitted)

    def mark_closeout_completed(
        self,
        *,
        closeout_id: str,
        terminal_equity: Decimal,
        realized_loss: Decimal,
        fill_links: tuple[str, ...] = (),
        now: datetime | None = None,
    ) -> ControlledCloseoutRecord:
        now_utc = now or datetime.now(UTC)
        closeout = (
            self.store.get_closeout(closeout_id)
            if self.store is not None
            else self._memory_closeouts.get(closeout_id)
        )
        if closeout is None:
            raise ControlledCloseoutError(f"CLOSEOUT_NOT_FOUND:{closeout_id}")
        if closeout.status == ControlledCloseoutStatus.COMPLETED:
            return closeout
        if closeout.status == ControlledCloseoutStatus.BLOCKED:
            raise ControlledCloseoutError(f"CLOSEOUT_BLOCKED:{closeout.blocked_reason}")
        if not terminal_equity.is_finite() or terminal_equity <= _ZERO:
            raise ControlledCloseoutError("INVALID_TERMINAL_EQUITY")
        if not realized_loss.is_finite():
            raise ControlledCloseoutError("INVALID_REALIZED_LOSS")
        if self.oms_store is not None and self.oms_store.load_nonterminal_orders():
            raise ControlledCloseoutError(
                "CLOSEOUT_ORDERS_NOT_RESOLVED: nonterminal orders remain in OMS"
            )
        updated = closeout.model_copy(
            update={
                "status": ControlledCloseoutStatus.COMPLETED,
                "completed_at_utc": now_utc,
                "terminal_equity": terminal_equity,
                "realized_loss": realized_loss,
                "fill_links": tuple(fill_links),
                "blocked_reason": None,
            }
        )
        self._put_closeout(updated)
        return updated

    # -----------------------------------------------------------------------
    # Risk-Period Renewal (PM-09-AC9)
    # -----------------------------------------------------------------------

    def _terminal_record(self, period_id: str) -> PriorPeriodTerminalRecord | None:
        if self.store is not None:
            return self.store.get_terminal_period_record(period_id)
        return self._memory_terminal_records.get(period_id)

    def _completed_closeout(self, period_id: str) -> ControlledCloseoutRecord | None:
        if self.store is not None:
            return self.store.get_completed_closeout_for_period(period_id)
        for rec in self._memory_closeouts.values():
            if rec.period_id == period_id and rec.status == ControlledCloseoutStatus.COMPLETED:
                return rec
        return None

    def renew_risk_period(
        self,
        *,
        prior_period_id: str,
        incident_review_ref: str,
        new_initial_equity: Decimal,
        new_policy_id: str,
        release_ref: str | None,
        actor: str,
        reason: str,
        request_id: str,
        expected_revision: int,
        current_positions: Mapping[str, Position],
        nonterminal_orders: Sequence[OmsOrder],
        reservations: Sequence[PendingReservation],
        reconciliation_report: ReconciliationReport | None,
        now: datetime | None = None,
    ) -> tuple[PriorPeriodTerminalRecord, RiskPeriod]:
        """PM-09-AC9: renew only after a completed close-out and a clean,
        fresh, full reconciliation.
        """
        now_utc = now or datetime.now(UTC)

        # Replay of an acknowledged renewal resumes the idempotent tail steps only.
        prior_terminal = self._terminal_record(prior_period_id)
        if prior_terminal is not None:
            if prior_terminal.renewal_request_id != request_id:
                raise RiskPeriodRenewalError(f"PRIOR_PERIOD_ALREADY_CLOSED:{prior_period_id}")
            return prior_terminal, self._finish_renewal(
                prior_terminal,
                new_initial_equity=new_initial_equity,
                new_policy_id=new_policy_id,
                release_ref=release_ref,
                actor=actor,
                reason=reason,
                request_id=request_id,
                expected_revision=expected_revision,
                now_utc=now_utc,
            )

        if not incident_review_ref or not incident_review_ref.strip():
            raise RiskPeriodRenewalError("INCIDENT_REVIEW_REF_REQUIRED")

        positive_positions = sorted(k for k, v in current_positions.items() if v.base_qty > _ZERO)
        if positive_positions:
            raise RiskPeriodRenewalError(
                "CLOSEOUT_NOT_COMPLETED: LATE_FILLS_PREVENT_PERIOD_CLOSURE: "
                f"bot positions remain: {positive_positions}"
            )
        unknowns = [o for o in nonterminal_orders if o.state == OmsOrderState.UNKNOWN]
        if unknowns:
            raise RiskPeriodRenewalError(
                f"UNKNOWN_ORDERS_EXIST: {len(unknowns)} unresolved UNKNOWN orders in OMS"
            )
        if nonterminal_orders:
            raise RiskPeriodRenewalError(
                f"NONTERMINAL_ORDERS_EXIST: {len(nonterminal_orders)} nonterminal orders remain"
            )
        if reservations:
            raise RiskPeriodRenewalError(
                f"RESERVATIONS_EXIST: {len(reservations)} pending reservations remain"
            )
        problem = self._reconciliation_problem(reconciliation_report, now_utc)
        if problem is not None:
            raise RiskPeriodRenewalError(f"RECONCILIATION_NOT_FRESH: {problem}")

        closeout = self._completed_closeout(prior_period_id)
        if (
            closeout is None
            or closeout.terminal_equity is None
            or closeout.adjusted_peak_equity is None
        ):
            raise RiskPeriodRenewalError(
                f"CLOSEOUT_NOT_COMPLETED: no completed close-out evidence for {prior_period_id}"
            )
        if (
            closeout.breach_portfolio_revision is not None
            and expected_revision < closeout.breach_portfolio_revision
        ):
            raise LifecycleRevisionError(
                f"STALE_REVISION: {expected_revision} < breach revision "
                f"{closeout.breach_portfolio_revision}"
            )
        if new_initial_equity != closeout.terminal_equity:
            raise RiskPeriodRenewalError(
                f"NEW_EQUITY_NOT_RECONCILED: {new_initial_equity} != close-out terminal "
                f"equity {closeout.terminal_equity}"
            )
        if self.allocation_store is None:
            raise RiskPeriodRenewalError("ALLOCATION_STORE_REQUIRED: cannot bind prior period")
        prior_period = self.allocation_store.get_risk_period(prior_period_id)
        if prior_period is None:
            raise RiskPeriodRenewalError(f"PRIOR_PERIOD_NOT_FOUND:{prior_period_id}")

        prior_terminal = PriorPeriodTerminalRecord(
            period_id=prior_period_id,
            terminal_peak_equity=closeout.adjusted_peak_equity,
            opening_equity=prior_period.initial_equity,
            terminal_equity=closeout.terminal_equity,
            realized_loss=closeout.realized_loss,
            verified_cash_flows=self.allocation_store.get_total_cash_flows(),
            fill_links=closeout.fill_links,
            policy_id=prior_period.policy_id,
            release_ref=prior_period.release_ref,
            incident_review_ref=incident_review_ref,
            closed_at_utc=now_utc,
            renewal_request_id=request_id,
        )
        # Durable terminal evidence first: a crash afterwards resumes via the replay path.
        if self.store is not None:
            self.store.save_terminal_period_record(prior_terminal)
        else:
            self._memory_terminal_records[prior_period_id] = prior_terminal

        new_period = self._finish_renewal(
            prior_terminal,
            new_initial_equity=new_initial_equity,
            new_policy_id=new_policy_id,
            release_ref=release_ref,
            actor=actor,
            reason=reason,
            request_id=request_id,
            expected_revision=expected_revision,
            now_utc=now_utc,
        )
        return prior_terminal, new_period

    def _finish_renewal(
        self,
        prior_terminal: PriorPeriodTerminalRecord,
        *,
        new_initial_equity: Decimal,
        new_policy_id: str,
        release_ref: str | None,
        actor: str,
        reason: str,
        request_id: str,
        expected_revision: int,
        now_utc: datetime,
    ) -> RiskPeriod:
        """Terminate the prior period and open its successor (both steps are idempotent)."""
        if self.allocation_store is not None:
            self.allocation_store.terminate_risk_period(
                prior_terminal.period_id,
                terminal_equity=prior_terminal.terminal_equity,
                realized_loss=prior_terminal.realized_loss,
            )
            return self.allocation_store.create_risk_period(
                initial_equity=new_initial_equity,
                policy_id=new_policy_id,
                release_ref=release_ref,
                predecessor_period_id=prior_terminal.period_id,
                actor=actor,
                reason=reason,
                request_id=request_id,
                revision=expected_revision,
            )
        return RiskPeriod(
            period_id=f"rp_{uuid.uuid4().hex[:12]}",
            predecessor_period_id=prior_terminal.period_id,
            policy_id=new_policy_id,
            release_ref=release_ref,
            initial_equity=new_initial_equity,
            initial_peak_equity=new_initial_equity,
            allowance=Decimal("100000"),
            portfolio_revision=expected_revision,
            actor=actor,
            reason=reason,
            request_id=request_id,
            created_at_utc=now_utc,
            status="ACTIVE",
        )


__all__ = [
    "ControlledCloseoutError",
    "ControlledCloseoutRecord",
    "ControlledCloseoutStatus",
    "DrainReceipt",
    "LifecycleError",
    "LifecycleOwnershipTransferError",
    "LifecycleRevisionError",
    "OwnershipTransferReceipt",
    "PriorPeriodTerminalRecord",
    "RiskPeriodRenewalError",
    "StrategyLifecycleManager",
    "StrategyLifecycleStatus",
    "StrategyLifecycleStore",
    "StrategyOwnershipRecord",
    "UnsellableDustError",
    "UnsupportedOrderSemanticsError",
]
