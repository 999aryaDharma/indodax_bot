"""Safety batch A: fail-closed reconciliation/risk/ledger/fill gates (A01/A03/A04/A05/A08).

Review 1.2 verdict FAIL (blocking A01, A03) + Important A04/A05/A08.
Each test pins the fail-closed behavior with a named reason; temp DB/data only.
"""

from __future__ import annotations

import sqlite3
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from pathlib import Path

import pytest

from indodax_lab.backtest.costs import OrderRole, OrderSide
from indodax_lab.backtest.ledger import ResearchLedger
from indodax_lab.backtest.risk import PortfolioRiskManager, RiskPolicy
from indodax_lab.control.mode import ExecutionMode
from indodax_lab.control.pipeline import TradingPipeline
from indodax_lab.execution.fake_venue import DeterministicFakeVenue
from indodax_lab.execution.fill_ingestion import (
    FillIngestionStatus,
    VenueFillIngester,
)
from indodax_lab.execution.indodax_readonly import VenueFill
from indodax_lab.execution.ledger_store import (
    LedgerIntegrityError,
    ProductionLedgerStore,
)
from indodax_lab.execution.oms import OmsOrderState, OmsStateMachine
from indodax_lab.execution.oms_store import OmsStore
from indodax_lab.execution.order_router import OrderRouter
from indodax_lab.execution.reconciliation import ReconciliationReport, ReconciliationStatus
from indodax_lab.market.gateway import MarketGateway
from indodax_lab.portfolio.constructor import PortfolioConstructor
from indodax_lab.risk.engine import RiskEngine

NOW = datetime(2026, 9, 21, 10, 0, tzinfo=UTC)


def _pipeline(tmp_path: Path, *, mode: ExecutionMode = ExecutionMode.MANUAL_APPROVAL,
              risk_engine: RiskEngine | None = None) -> TradingPipeline:
    gateway = MarketGateway()
    risk_manager = PortfolioRiskManager(
        policy=RiskPolicy(
            policy_id="pol_a",
            version="1.0",
            max_position_fraction=Decimal("0.50"),
            max_open_positions=3,
            min_order_notional=Decimal("10000"),
        ),
        initial_equity=Decimal("100000000"),
        start_time=NOW,
    )
    engine = risk_engine if risk_engine is not None else RiskEngine(risk_manager=risk_manager)
    oms_store = OmsStore(tmp_path / "oms.sqlite3")
    router = OrderRouter(oms_store=oms_store, venue=DeterministicFakeVenue())
    return TradingPipeline(
        mode=mode,
        gateway=gateway,
        constructor=PortfolioConstructor(),
        risk_engine=engine,
        oms_store=oms_store,
        order_router=router,
        approval_store=None,
        estimated_fee_rate=Decimal("0.003"),
        fee_precision=8,
        quantity_precision=8,
    )


def _healthy_report(at: datetime = NOW) -> ReconciliationReport:
    return ReconciliationReport(
        status=ReconciliationStatus.HEALTHY,
        evaluated_at=at,
        issues=(),
    )


def test_a01_step_blocks_when_reconciliation_report_absent(tmp_path: Path) -> None:
    """A01: no report (and no coordinator) blocks venue writes, never passes."""
    pipeline = _pipeline(tmp_path)
    report = pipeline.step(
        [],
        current_positions={},
        available_cash=Decimal("100000000"),
        current_equity=Decimal("100000000"),
        now=NOW,
    )
    assert report.approved_count == 0
    assert report.rejected_reasons == ("RECONCILIATION_UNKNOWN",)


def test_a01_execute_approved_raises_when_report_absent(tmp_path: Path) -> None:
    """A01: execute path raises RECONCILIATION_UNKNOWN instead of executing."""
    from indodax_lab.control.approval import ManualApprovalStore

    pipeline = _pipeline(tmp_path)
    pipeline.approval_store = ManualApprovalStore()
    order = OmsStateMachine.create(
        internal_order_id="ord_a01",
        client_order_id="cl_a01",
        pair="btc_idr",
        side=OrderSide.BUY,
        desired_qty=Decimal("0.01"),
        limit_price=Decimal("1000000000"),
        created_at=NOW,
    )
    prop = pipeline.approval_store.propose(order, at=NOW, ttl_seconds=300)
    pipeline.approval_store.approve(prop.proposal_id, operator_id="op", at=NOW)
    with pytest.raises(RuntimeError, match="RECONCILIATION_UNKNOWN"):
        pipeline.execute_approved_proposal(prop.proposal_id, at=NOW)


def test_a01_promote_raises_without_report(tmp_path: Path) -> None:
    """A01: mode promotion without a report is refused with a named reason."""
    pipeline = _pipeline(tmp_path, mode=ExecutionMode.READ_ONLY)
    with pytest.raises(RuntimeError, match="CANNOT_PROMOTE_WITHOUT_RECONCILIATION"):
        pipeline.recover_and_promote(ExecutionMode.SHADOW, now=NOW)


def test_a08_corrupt_risk_state_blocks_venue_writes(tmp_path: Path) -> None:
    """A08: unverifiable throttle history blocks the write path (recovery design kept)."""
    throttle = tmp_path / "throttle.json"
    throttle.write_text("{corrupt_json: invalid", encoding="utf-8")
    risk_manager = PortfolioRiskManager(
        policy=RiskPolicy(
            policy_id="pol_a08",
            version="1.0",
            max_position_fraction=Decimal("0.50"),
            max_open_positions=3,
            min_order_notional=Decimal("10000"),
        ),
        initial_equity=Decimal("100000000"),
        start_time=NOW,
    )
    engine = RiskEngine(risk_manager=risk_manager, throttle_history_path=throttle)
    assert engine.verify_risk_state_integrity() is False
    pipeline = _pipeline(tmp_path, risk_engine=engine)
    report = pipeline.step(
        [],
        current_positions={},
        available_cash=Decimal("100000000"),
        current_equity=Decimal("100000000"),
        now=NOW,
        reconciliation_report=_healthy_report(),
    )
    assert report.approved_count == 0
    assert report.rejected_reasons == ("RISK_STATE_UNVERIFIED",)


def test_a05_load_refuses_broken_chain(tmp_path: Path) -> None:
    """A05: snapshot sha alone is not enough; load verifies the chain too."""
    db_path = tmp_path / "ledger.sqlite3"
    store = ProductionLedgerStore(db_path)
    ledger = store.initialize_if_empty(
        initial_cash=Decimal("10000000"), valuation_currency="IDR", init_timestamp=NOW
    )
    ingester = VenueFillIngester(ledger=ledger, ledger_store=store)
    ingester.ingest_fill(
        VenueFill(
            fill_id="f_chain",
            order_id="ord_c",
            client_order_id="cl_c",
            pair="btc_idr",
            side=OrderSide.BUY,
            role=OrderRole.TAKER,
            price=Decimal("500000000"),
            qty=Decimal("0.01"),
            quote_qty=Decimal("5000000"),
            commission=Decimal("5000"),
            commission_asset="idr",
            timestamp=NOW + timedelta(seconds=1),
        )
    )
    with sqlite3.connect(str(db_path)) as conn:
        conn.execute(
            "UPDATE ledger_transactions SET base_qty_delta = '999.0' WHERE fill_id = 'f_chain'"
        )
        conn.commit()
    with pytest.raises(LedgerIntegrityError):
        ProductionLedgerStore(db_path).load_ledger()


def _cancelled_order_with_late_fill(tmp_path: Path):
    from indodax_lab.execution.fill_normalizer import normalize_venue_fill  # noqa: F401

    store = OmsStore(tmp_path / "oms_a04.db")
    ledger = ResearchLedger(initial_cash=Decimal("100000000"), init_timestamp=NOW)
    ingester = VenueFillIngester(ledger=ledger, oms_store=store)
    order = OmsStateMachine.create(
        internal_order_id="ord_cancelled",
        client_order_id="cl_cancel_1",
        pair="btc_idr",
        side=OrderSide.BUY,
        desired_qty=Decimal("0.05"),
        limit_price=Decimal("1000000000"),
        created_at=NOW,
    )
    store.create_order(order, event_id="evt_init_a04")
    for state, evt in (
        (OmsOrderState.SUBMITTING, "evt_sub_a04"),
        (OmsOrderState.ACKNOWLEDGED, "evt_ack_a04"),
    ):
        nxt = OmsStateMachine.transition(order, state, at=NOW, reason="T",
                                         venue_order_id="venue_cancel_1")
        store.apply_transition(order, nxt, event_id=evt)
        order = nxt
    cancelled = OmsStateMachine.transition(order, OmsOrderState.CANCELLED, at=NOW, reason="T")
    store.apply_transition(order, cancelled, event_id="evt_cancel_a04")
    fill = VenueFill(
        fill_id="fill_late_1",
        order_id="venue_cancel_1",
        client_order_id="cl_cancel_1",
        pair="btc_idr",
        side=OrderSide.BUY,
        role=OrderRole.TAKER,
        qty=Decimal("0.02"),
        quote_qty=Decimal("20000000"),
        price=Decimal("1000000000"),
        commission=Decimal("20000"),
        commission_asset="idr",
        timestamp=NOW,
    )
    return store, ledger, ingester, fill


def test_a04_terminal_late_fill_converges_quantities(tmp_path: Path) -> None:
    """A04: late fill on CANCELLED keeps the terminal fact but converges qty/avg."""
    store, ledger, ingester, fill = _cancelled_order_with_late_fill(tmp_path)
    res = ingester.ingest_fill(fill)
    assert res.status == FillIngestionStatus.INGESTED
    assert res.oms_order is not None
    assert res.oms_order.state == OmsOrderState.CANCELLED
    assert res.oms_order.filled_qty == Decimal("0.02")
    assert store.is_fill_applied("fill_late_1", "ord_cancelled") is True
    reloaded = store.load_order("ord_cancelled")
    assert reloaded is not None and reloaded.filled_qty == Decimal("0.02")


def test_a03_kill_between_persist_and_sync_recovers_exactly_once(tmp_path: Path) -> None:
    """A03: crash after ledger persist, before OMS sync -> redelivery converges, one posting."""
    db_path = tmp_path / "ledger_a03.sqlite3"
    ledger_store = ProductionLedgerStore(db_path)
    ledger = ledger_store.initialize_if_empty(
        initial_cash=Decimal("100000000"), valuation_currency="IDR", init_timestamp=NOW
    )
    store = OmsStore(tmp_path / "oms_a03.db")
    ingester = VenueFillIngester(ledger=ledger, ledger_store=ledger_store, oms_store=store)
    order = OmsStateMachine.create(
        internal_order_id="ord_crash",
        client_order_id="cl_crash_1",
        pair="btc_idr",
        side=OrderSide.BUY,
        desired_qty=Decimal("0.05"),
        limit_price=Decimal("1000000000"),
        created_at=NOW,
    )
    store.create_order(order, event_id="evt_init_crash")
    sub = OmsStateMachine.transition(order, OmsOrderState.SUBMITTING, at=NOW, reason="T")
    store.apply_transition(order, sub, event_id="evt_sub_crash")
    acked = OmsStateMachine.transition(
        sub, OmsOrderState.ACKNOWLEDGED, at=NOW, reason="T", venue_order_id="venue_crash_1",
    )
    store.apply_transition(sub, acked, event_id="evt_ack_crash")
    fill = VenueFill(
        fill_id="fill_crash_1",
        order_id="venue_crash_1",
        client_order_id="cl_crash_1",
        pair="btc_idr",
        side=OrderSide.BUY,
        role=OrderRole.TAKER,
        qty=Decimal("0.05"),
        quote_qty=Decimal("50000000"),
        price=Decimal("1000000000"),
        commission=Decimal("50000"),
        commission_asset="idr",
        timestamp=NOW,
    )

    calls = {"n": 0}
    real_sync = ingester._sync_oms_order

    def _kill_once(norm_fill, venue_fill):
        calls["n"] += 1
        if calls["n"] == 1:
            raise RuntimeError("SIMULATED_KILL_BETWEEN_PERSIST_AND_SYNC")
        return real_sync(norm_fill, venue_fill)

    ingester._sync_oms_order = _kill_once  # type: ignore[method-assign]
    with pytest.raises(RuntimeError, match="SIMULATED_KILL"):
        ingester.ingest_fill(fill)
    # Ledger already posted once; OMS still stale.
    assert store.is_fill_applied("fill_crash_1", "ord_crash") is False

    res = ingester.ingest_fill(fill)
    assert res.status == FillIngestionStatus.DUPLICATE_SKIPPED
    assert store.is_fill_applied("fill_crash_1", "ord_crash") is True
    reloaded = store.load_order("ord_crash")
    assert reloaded is not None and reloaded.filled_qty == Decimal("0.05")

    with sqlite3.connect(str(db_path)) as conn:
        rows = conn.execute(
            "SELECT COUNT(*) FROM ledger_transactions WHERE fill_id = 'fill_crash_1'"
        ).fetchone()
    assert rows[0] == 1
