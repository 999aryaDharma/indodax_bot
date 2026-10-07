"""FAKE-venue-only Production write composition (J1 composition root + M3 approval bridge).

Deliberately separate from the read-only ``control_plane.py``: nothing here is
imported by the read-only API, and nothing here can resolve a real venue.
Chain proven here, FAKE venue only:

agent intent -> ProposalEmitter -> hash-bound ManualApprovalStore
-> ApprovalTelegramBridge (FAKE transport, first decision wins)
-> PreWriteGate (named reasons) -> J6-7 liquidity + J6-5 price drift (entries)
-> TradingPipeline.execute_approved_proposal
-> DeterministicFakeVenue -> AtomicSettlement (ledger + OMS mirror + audit in
ONE sqlite transaction) -> reconcile.

Kill switches armed at any settlement boundary roll back the whole transaction,
and tx_id idempotency plus venue client-order dedupe keep exactly one
financial effect across kill + retry.
"""

from __future__ import annotations

import sqlite3
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path
from typing import Any

from indodax_lab.backtest.costs import OrderSide
from indodax_lab.control.approval import ManualApprovalStore, approval_binding_hash
from indodax_lab.control.approval_telegram import ApprovalTelegramBridge
from indodax_lab.control.mode import ExecutionMode
from indodax_lab.control.pipeline import TradingPipeline
from indodax_lab.control.proposal_emitter import ProposalEmitter
from indodax_lab.execution.entry_ttl import check_entry_price_drift
from indodax_lab.execution.fake_venue import DeterministicFakeVenue
from indodax_lab.execution.oms import OmsOrder, OmsOrderState, OmsStore
from indodax_lab.execution.order_router import OrderRouter
from indodax_lab.execution.reconciliation import ReconciliationReport
from indodax_lab.market.gateway import MarketGateway
from indodax_lab.market.health import UNSAFE_TRADING_STATES
from indodax_lab.market.quality import TickerSnapshot
from indodax_lab.portfolio.constructor import PortfolioConstructor
from indodax_lab.risk.engine import RiskEngine
from indodax_lab.risk.liquidity_gate import OrderBookSnapshot, evaluate_liquidity
from indodax_lab.runtimes.production.read_sources import TRADING_CREDENTIAL_NAMES

KILL_POINTS = frozenset({"BEFORE_LEDGER", "BEFORE_OMS", "BEFORE_AUDIT", "BEFORE_COMMIT"})


class KillArmedError(RuntimeError):
    """A kill switch armed at a transaction boundary aborted the settlement."""


class GateBlockedError(ValueError):
    """Pre-write gate refusal carrying a machine-readable named reason."""

    def __init__(self, reason: str) -> None:
        super().__init__(reason)
        self.reason = reason


class BindingMismatchError(PermissionError):
    """The operator-approved content hash no longer matches the live proposal."""


@dataclass(frozen=True)
class ProductionWriteConfig:
    """Explicit opt-in write composition. Defaults are non-writing."""

    state_dir: Path
    namespace: str = "production"
    venue: str = "fake"
    enable_write: bool = False
    allowed_chat_ids: tuple[str, ...] = ()
    allowed_user_ids: tuple[str, ...] = ()
    ttl_seconds: int = 600


@dataclass(frozen=True)
class ProductionWriteCapability:
    """Opaque marker: only `resolve_production_write` can mint it."""

    namespace: str
    venue: str = "fake"


def resolve_production_write(
    config: ProductionWriteConfig, environ: Mapping[str, str]
) -> ProductionWriteCapability:
    """Mint the Production write capability or refuse with a named reason."""
    if any((environ.get(name) or "").strip() for name in TRADING_CREDENTIAL_NAMES):
        raise ValueError("TRADING_CREDENTIALS_PRESENT")
    if config.namespace != "production":
        raise ValueError(f"PRODUCTION_WRITE_DENIED_FOR_NAMESPACE:{config.namespace}")
    if config.venue != "fake":
        raise ValueError(f"REAL_VENUE_FORBIDDEN:{config.venue}")
    return ProductionWriteCapability(namespace=config.namespace, venue="fake")


class PreWriteGate:
    """Fail-closed pre-write checks; every refusal carries a NAMED reason."""

    @staticmethod
    def check(
        *,
        mode: ExecutionMode,
        clock_ok: bool,
        feed_ok: bool,
        reconciliation_ok: bool,
        unknown_count: int,
        risk_ok: bool,
    ) -> None:
        if mode != ExecutionMode.MANUAL_APPROVAL:
            raise GateBlockedError("MODE_NOT_WRITABLE")
        if not clock_ok:
            raise GateBlockedError("CLOCK_UNCERTAIN")
        if not feed_ok:
            raise GateBlockedError("FEED_UNHEALTHY")
        if not reconciliation_ok:
            raise GateBlockedError("RECON_UNHEALTHY_OR_STALE")
        if unknown_count > 0:
            raise GateBlockedError("UNRESOLVED_UNKNOWN_ORDERS")
        if not risk_ok:
            raise GateBlockedError("RISK_REJECTED")

    @staticmethod
    def check_entry_market(
        order: OmsOrder,
        *,
        order_book: OrderBookSnapshot | None,
        bar_available_at: datetime | None,
        now: datetime,
    ) -> None:
        """J6-7 liquidity then J6-5 submit-price drift, BUY entries only.

        SELL exits are risk-reducing and are never blocked by these
        entry-only rules (Risk Policy v1.2).
        """
        if order.side != OrderSide.BUY:
            return
        limit_price = order.limit_price
        if limit_price is None or limit_price <= 0:
            raise GateBlockedError("ENTRY_PRICE_REFERENCE_UNAVAILABLE")
        decision = evaluate_liquidity(
            order_book,
            side=order.side,
            order_notional_idr=order.desired_qty * limit_price,
            risk_reducing=False,
            bar_available_at=bar_available_at,
            now=now,
        )
        if not decision.eligible:
            raise GateBlockedError("LIQUIDITY_INELIGIBLE:" + ",".join(decision.reasons))
        if order_book is None:  # pragma: no cover - eligible implies a book
            raise GateBlockedError("LIQUIDITY_INELIGIBLE:BOOK_UNAVAILABLE")
        try:
            check_entry_price_drift(limit_price, order_book.asks[0].price)
        except ValueError as exc:
            raise GateBlockedError(str(exc)) from exc


@dataclass(frozen=True)
class SettlementReceipt:
    tx_id: str
    order_id: str
    duplicate: bool


@dataclass(frozen=True)
class ReconciliationResult:
    healthy: bool
    reason: str


@dataclass(frozen=True)
class ExecuteReceipt:
    proposal_id: str
    order_state: OmsOrderState
    tx_id: str
    reconciled: bool
    duplicate: bool = False


class AtomicSettlement:
    """Ledger + OMS mirror + audit committed in ONE sqlite transaction.

    `tx_id` is the idempotency key: a repeat settle with the same id is a
    no-op returning ``duplicate=True``, so kill + retry yields exactly one
    financial effect. Armed kill points raise before commit; the implicit
    transaction rolls everything back.
    """

    def __init__(self, path: Path) -> None:
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._armed: set[str] = set()
        self._init_schema()

    def arm_kill(self, points: set[str]) -> None:
        unknown = set(points) - KILL_POINTS
        if unknown:
            raise ValueError(f"UNKNOWN_KILL_POINT:{sorted(unknown)}")
        self._armed = set(points)

    def disarm_kill(self) -> None:
        self._armed = set()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.path, timeout=30)
        conn.execute("PRAGMA foreign_keys=ON")
        return conn

    def _init_schema(self) -> None:
        conn = self._connect()
        try:
            with conn:
                conn.executescript(
                    """
                    CREATE TABLE IF NOT EXISTS settlement_tx (
                        tx_id TEXT PRIMARY KEY,
                        order_id TEXT NOT NULL,
                        qty TEXT NOT NULL,
                        price TEXT NOT NULL,
                        oms_state TEXT NOT NULL,
                        decided_by TEXT NOT NULL,
                        created_at_utc TEXT NOT NULL
                    );
                    CREATE TABLE IF NOT EXISTS ledger_postings (
                        tx_id TEXT NOT NULL REFERENCES settlement_tx(tx_id),
                        account TEXT NOT NULL,
                        amount TEXT NOT NULL,
                        currency TEXT NOT NULL
                    );
                    CREATE TABLE IF NOT EXISTS oms_mirror (
                        order_id TEXT NOT NULL,
                        tx_id TEXT NOT NULL REFERENCES settlement_tx(tx_id),
                        state TEXT NOT NULL
                    );
                    CREATE TABLE IF NOT EXISTS audit_events (
                        tx_id TEXT NOT NULL REFERENCES settlement_tx(tx_id),
                        event TEXT NOT NULL,
                        detail TEXT NOT NULL
                    );
                    """
                )
        finally:
            conn.close()

    def _kill(self, point: str, kill: set[str]) -> None:
        if point in kill or point in self._armed:
            raise KillArmedError(f"KILL_ARMED_AT:{point}")

    def get_tx(self, tx_id: str) -> SettlementReceipt | None:
        conn = self._connect()
        try:
            row = conn.execute(
                "SELECT tx_id, order_id FROM settlement_tx WHERE tx_id = ?", (tx_id,)
            ).fetchone()
        finally:
            conn.close()
        if row is None:
            return None
        return SettlementReceipt(tx_id=row[0], order_id=row[1], duplicate=True)

    def settle(
        self,
        tx_id: str,
        order: OmsOrder,
        fill_qty: Decimal,
        fill_price: Decimal,
        *,
        oms_state: str = "ACKNOWLEDGED",
        decided_by: str = "unknown",
        at: datetime | None = None,
        kill: set[str] | None = None,
    ) -> SettlementReceipt:
        if fill_qty <= 0 or fill_price <= 0:
            raise ValueError(f"NON_POSITIVE_FILL:{fill_qty}:{fill_price}")
        kill_points = set(kill or ())
        unknown = kill_points - KILL_POINTS
        if unknown:
            raise ValueError(f"UNKNOWN_KILL_POINT:{sorted(unknown)}")
        existing = self.get_tx(tx_id)
        if existing is not None:
            return existing
        stamp = (at or datetime.now(UTC)).isoformat()
        notional = fill_qty * fill_price
        conn = self._connect()
        try:
            self._kill("BEFORE_LEDGER", kill_points)
            with conn:
                conn.execute(
                    "INSERT INTO settlement_tx VALUES (?, ?, ?, ?, ?, ?, ?)",
                    (
                        tx_id,
                        order.internal_order_id,
                        str(fill_qty),
                        str(fill_price),
                        oms_state,
                        decided_by,
                        stamp,
                    ),
                )
                if order.side.value.lower() == "buy":
                    postings = (("asset", notional), ("cash", -notional))
                else:
                    postings = (("cash", notional), ("asset", -notional))
                self._kill("BEFORE_OMS", kill_points)
                for account, amount in postings:
                    conn.execute(
                        "INSERT INTO ledger_postings VALUES (?, ?, ?, ?)",
                        (tx_id, account, str(amount), "IDR"),
                    )
                conn.execute(
                    "INSERT INTO oms_mirror VALUES (?, ?, ?)",
                    (order.internal_order_id, tx_id, oms_state),
                )
                self._kill("BEFORE_AUDIT", kill_points)
                conn.execute(
                    "INSERT INTO audit_events VALUES (?, ?, ?)",
                    (tx_id, "SETTLED", f"decided_by={decided_by} state={oms_state}"),
                )
                self._kill("BEFORE_COMMIT", kill_points)
        finally:
            conn.close()
        return SettlementReceipt(
            tx_id=tx_id, order_id=order.internal_order_id, duplicate=False
        )

    def count_transactions(self) -> int:
        conn = self._connect()
        try:
            return conn.execute("SELECT COUNT(*) FROM settlement_tx").fetchone()[0]
        finally:
            conn.close()

    def count_postings(self, tx_id: str) -> int:
        conn = self._connect()
        try:
            return conn.execute(
                "SELECT COUNT(*) FROM ledger_postings WHERE tx_id = ?", (tx_id,)
            ).fetchone()[0]
        finally:
            conn.close()


class FakeApprovalTransport:
    """In-memory Telegram transport. Failures raise and never mark delivery."""

    def __init__(self, *, fail_sends: bool = False) -> None:
        self.fail_sends = fail_sends
        self.sent: list[dict[str, Any]] = []
        self.answered: list[tuple[str, str]] = []
        self.edited: list[tuple[str, int, str]] = []
        self._next_id = 0

    def send_message(
        self, chat_id: str, text: str, reply_markup: dict | None = None,
        parse_mode: str = "HTML",
    ) -> Any:
        if self.fail_sends:
            raise RuntimeError("TELEGRAM_SEND_FAILED:FakeTransport")
        self._next_id += 1
        self.sent.append({"chat_id": chat_id, "text": text})
        return {"message_id": self._next_id}

    def answer_callback(self, callback_id: str, text: str) -> None:
        self.answered.append((callback_id, text))

    def edit_message(self, chat_id: str, message_id: int, text: str) -> None:
        self.edited.append((chat_id, message_id, text))


@dataclass
class FakeProductionComposition:
    capability: ProductionWriteCapability
    venue: DeterministicFakeVenue
    oms_store: OmsStore
    approval_store: ManualApprovalStore
    emitter: ProposalEmitter
    pipeline: TradingPipeline
    bridge: ApprovalTelegramBridge
    transport: FakeApprovalTransport
    settlement: AtomicSettlement
    gateway: MarketGateway

    def execute_approved(
        self,
        proposal_id: str,
        *,
        expected_binding_hash: str,
        now: datetime,
        current_equity: Decimal,
        available_cash: Decimal,
        reconciliation_ok: bool | None = None,
        reconciliation_report: ReconciliationReport | None = None,
        order_book: OrderBookSnapshot | None = None,
        bar_available_at: datetime | None = None,
    ) -> ExecuteReceipt:
        # Gate order is load-bearing: mode first (no proposal lookup, no market
        # read, no venue touch when the mode cannot write).
        if self.pipeline.mode != ExecutionMode.MANUAL_APPROVAL:
            raise GateBlockedError("MODE_NOT_WRITABLE")
        # A01: no reconciliation report, no execution. The composer's boolean
        # cannot substitute for the report the pipeline gate inspects.
        if reconciliation_report is None:
            raise GateBlockedError("RECON_UNHEALTHY_OR_STALE")
        nonterminal = self.oms_store.load_nonterminal_orders()
        unknown = [o for o in nonterminal if o.state == OmsOrderState.UNKNOWN]
        proposal = self.approval_store.get(proposal_id)
        if proposal is None:
            raise KeyError(f"PROPOSAL_NOT_FOUND:{proposal_id}")
        live_hash = approval_binding_hash(proposal)
        if live_hash != expected_binding_hash:
            raise BindingMismatchError(f"BINDING_MISMATCH:{proposal_id}")
        order = proposal.order
        snapshot = self.gateway.get_market_snapshot(
            pair=order.pair,
            as_of_utc=now,
            ticker_override=TickerSnapshot(
                pair=order.pair,
                bid=order.limit_price or Decimal("1"),
                ask=order.limit_price or Decimal("1"),
                last_price=order.limit_price or Decimal("1"),
                timestamp_utc=now,
            ),
        )
        feed_ok = snapshot.health.is_clean and (
            snapshot.health.state not in UNSAFE_TRADING_STATES
        )
        PreWriteGate.check(
            mode=self.pipeline.mode,
            clock_ok=now.tzinfo is not None,
            feed_ok=feed_ok,
            reconciliation_ok=(
                reconciliation_ok if reconciliation_ok is not None else not unknown
            ),
            unknown_count=len(unknown),
            risk_ok=not self.pipeline.risk_engine.is_kill_switch_active,
        )
        venue_existing = (
            self.venue.orders_by_client_id.get(order.client_order_id)
            if order.client_order_id
            else None
        )
        tx_id = f"settled:{order.internal_order_id}:{venue_existing.order_id}" if (
            venue_existing is not None
        ) else None
        if tx_id is not None and self.settlement.get_tx(tx_id) is not None:
            stored = self.oms_store.load_order(order.internal_order_id)
            if stored is None:  # pragma: no cover - defensive, router always persists
                raise RuntimeError("OMS_ROW_MISSING_AFTER_VENUE_SUBMIT")
            result = self.reconcile(stored.internal_order_id)
            return ExecuteReceipt(
                proposal_id=proposal_id,
                order_state=stored.state,
                tx_id=tx_id,
                reconciled=result.healthy,
                duplicate=True,
            )
        if venue_existing is None:
            # Market gates apply only before a NEW venue write; a retry of an
            # order already at the venue must still settle and reconcile.
            PreWriteGate.check_entry_market(
                order,
                order_book=order_book,
                bar_available_at=bar_available_at,
                now=now,
            )
            submitted = self.pipeline.execute_approved_proposal(
                proposal_id,
                at=now,
                market_snapshot=snapshot,
                current_equity=current_equity,
                available_cash=available_cash,
                reconciliation_report=reconciliation_report,
            )
            venue_order = self.venue.orders_by_client_id.get(order.client_order_id or "")
            venue_order_id = venue_order.order_id if venue_order is not None else "noack"
        else:
            stored = self.oms_store.load_order(order.internal_order_id)
            if stored is None:  # pragma: no cover - defensive, router always persists
                raise RuntimeError("OMS_ROW_MISSING_AFTER_VENUE_SUBMIT")
            submitted = stored
            venue_order_id = venue_existing.order_id
        tx_id = f"settled:{submitted.internal_order_id}:{venue_order_id}"
        self.settlement.settle(
            tx_id,
            submitted,
            submitted.desired_qty,
            submitted.limit_price or snapshot.last_price,
            oms_state=submitted.state.value,
            decided_by=proposal.decided_by or "unknown",
            at=now,
        )
        result = self.reconcile(submitted.internal_order_id)
        return ExecuteReceipt(
            proposal_id=proposal_id,
            order_state=submitted.state,
            tx_id=tx_id,
            reconciled=result.healthy,
            duplicate=False,
        )

    def reconcile(self, internal_order_id: str) -> ReconciliationResult:
        stored = self.oms_store.load_order(internal_order_id)
        if stored is None:
            return ReconciliationResult(False, "OMS_MISSING")
        venue_order = (
            self.venue.orders_by_client_id.get(stored.client_order_id or "")
            if stored.client_order_id
            else None
        )
        if venue_order is None:
            return ReconciliationResult(False, "VENUE_MISSING")
        tx_id = f"settled:{stored.internal_order_id}:{venue_order.order_id}"
        if self.settlement.get_tx(tx_id) is None:
            return ReconciliationResult(False, "SETTLEMENT_MISSING")
        if stored.state not in {
            OmsOrderState.ACKNOWLEDGED,
            OmsOrderState.FILLED,
            OmsOrderState.PARTIALLY_FILLED,
        }:
            return ReconciliationResult(False, f"OMS_STATE_NOT_SUBMITTED:{stored.state.value}")
        return ReconciliationResult(True, "RECONCILED")


def compose_fake_production(
    config: ProductionWriteConfig,
    environ: Mapping[str, str],
    *,
    risk_engine: Any | None = None,
    gateway: MarketGateway | None = None,
    constructor: PortfolioConstructor | None = None,
) -> FakeProductionComposition:
    """Compose the FAKE-only Production write stack. Defaults to DISABLED."""
    capability = resolve_production_write(config, environ)
    root = Path(config.state_dir)
    root.mkdir(parents=True, exist_ok=True)
    venue = DeterministicFakeVenue()
    oms_store = OmsStore(root / "oms.sqlite3")
    approval_store = ManualApprovalStore(persistence_path=root / "approvals.json")
    emitter = ProposalEmitter(approval_store, ttl_seconds=config.ttl_seconds)
    router = OrderRouter(oms_store=oms_store, venue=venue)
    transport = FakeApprovalTransport()
    bridge = ApprovalTelegramBridge(
        approval_store,
        transport,
        allowed_chat_ids=config.allowed_chat_ids,
        allowed_user_ids=config.allowed_user_ids,
        sandbox=True,
    )
    settlement = AtomicSettlement(root / "settlement.sqlite3")
    mode = ExecutionMode.MANUAL_APPROVAL if config.enable_write else ExecutionMode.DISABLED
    pipeline = TradingPipeline(
        mode=mode,
        gateway=gateway or MarketGateway(),
        constructor=constructor or PortfolioConstructor(),
        risk_engine=risk_engine or RiskEngine(),
        oms_store=oms_store,
        order_router=router,
        approval_store=approval_store,
        estimated_fee_rate=Decimal("0.003"),
        fee_precision=8,
        quantity_precision=8,
    )
    return FakeProductionComposition(
        capability=capability,
        venue=venue,
        oms_store=oms_store,
        approval_store=approval_store,
        emitter=emitter,
        pipeline=pipeline,
        bridge=bridge,
        transport=transport,
        settlement=settlement,
        gateway=pipeline.gateway,
    )
