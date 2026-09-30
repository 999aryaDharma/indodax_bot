"""Integration tests for Sprint PM-09: Candidate exits and draining strategy replacement.

Covers:
- test_pm_09_0: Partial entry fill receives exits only for actual filled quantity.
- test_pm_09_1: Cancel uncertainty and late fills never permit blind replacement or oversell.
- test_pm_09_2: Draining prevents entry but retains eligible candidate exits.
- test_pm_09_3: New strategy cannot own pair until old position orders and
  reservations are resolved.
- test_pm_09_4: Unsellable dust blocks drain completion with an explicit reason.
- test_pm_09_5: Restart restores trailing state ownership and pending exits before resume.
- test_pm_09_6: Unsupported stop or order semantics reject rather than substitute behavior.
- test_pm_09_7: Peak-equity-floor breach persists controlled close-out across restart and rebound,
                cancelling remainders and reconciling uncertain orders
                before safe exits.
- test_pm_09_8: Close-out coordinates pending exits and bot ownership without oversell;
                unsafe writes remain blocked and manual resume cannot bypass
                the peak-equity floor.
- test_pm_09_9: Risk-period renewal requires completed close-out zero UNKNOWN no reservations
                and fresh full reconciliation; late fills prevent premature period closure.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from decimal import Decimal
from pathlib import Path

import pytest

from indodax_lab.backtest.costs import OrderSide
from indodax_lab.backtest.events import MarketBar
from indodax_lab.backtest.ledger import Position
from indodax_lab.backtest.risk import PortfolioRiskManager, RiskPolicy
from indodax_lab.contracts.decision import SignalIntent
from indodax_lab.control.approval import ManualApprovalStore
from indodax_lab.control.mode import AutonomousLimits, ExecutionMode
from indodax_lab.control.pipeline import TradingPipeline
from indodax_lab.execution.fake_venue import DeterministicFakeVenue
from indodax_lab.execution.indodax_readonly import VenueOrder
from indodax_lab.execution.oms import OmsOrder, OmsOrderState
from indodax_lab.execution.oms_store import OmsStore
from indodax_lab.execution.order_router import OrderRouter
from indodax_lab.execution.reconciliation import (
    ReconciliationIssue,
    ReconciliationReport,
    ReconciliationStatus,
)
from indodax_lab.market.gateway import MarketGateway
from indodax_lab.market.quality import TickerSnapshot
from indodax_lab.portfolio.allocation import (
    AllocationStore,
    FloorBreachIntent,
    RiskPeriod,
)
from indodax_lab.portfolio.constructor import (
    PendingReservation,
    PortfolioConstructor,
)
from indodax_lab.portfolio.lifecycle import (
    ControlledCloseoutStatus,
    DrainReceipt,
    LifecycleOwnershipTransferError,
    PriorPeriodTerminalRecord,
    RiskPeriodRenewalError,
    StrategyLifecycleManager,
    StrategyLifecycleStatus,
    StrategyLifecycleStore,
    UnsellableDustError,
    UnsupportedOrderSemanticsError,
)
from indodax_lab.risk.engine import RiskEngine

NOW = datetime(2026, 9, 30, 10, 0, 0, tzinfo=UTC)


def _make_reconciliation_report(
    *,
    evaluated_at: datetime = NOW,
    healthy: bool = True,
    cash_match: bool = True,
    positions_matched: bool = True,
    unhedged_qty: Decimal = Decimal("0"),
) -> ReconciliationReport:
    issues = (
        ()
        if (healthy and cash_match and positions_matched and unhedged_qty == Decimal("0"))
        else (ReconciliationIssue(code="DISCREPANCY_TEST", detail="test"),)
    )
    status = (
        ReconciliationStatus.HEALTHY
        if (healthy and cash_match and positions_matched and unhedged_qty == Decimal("0"))
        else ReconciliationStatus.HALT_NEW_ORDERS
    )
    rep = ReconciliationReport(
        status=status,
        evaluated_at=evaluated_at,
        issues=issues,
    )
    object.__setattr__(rep, "cash_match", cash_match)
    object.__setattr__(rep, "positions_matched", positions_matched)
    object.__setattr__(rep, "unhedged_qty", unhedged_qty)
    return rep


def _make_bar(
    pair: str,
    open: Decimal,
    high: Decimal,
    low: Decimal,
    close: Decimal,
    volume: Decimal = Decimal("1.0"),
    close_time: datetime = NOW + timedelta(minutes=15),
    open_time: datetime | None = None,
) -> MarketBar:
    return MarketBar(
        pair=pair,
        open_time=open_time or (close_time - timedelta(minutes=15)),
        close_time=close_time,
        open=open,
        high=high,
        low=low,
        close=close,
        base_volume=volume,
        quote_volume=volume * close,
    )


def _setup_pipeline(tmp_path: Path):
    gateway = MarketGateway()
    ticker = TickerSnapshot(
        pair="btc_idr",
        bid=Decimal("499900000"),
        ask=Decimal("500100000"),
        last_price=Decimal("500000000"),
        timestamp_utc=NOW,
        high_24h=Decimal("510000000"),
        low_24h=Decimal("490000000"),
        volume_24h=Decimal("10.0"),
    )
    constructor = PortfolioConstructor()
    risk_policy = RiskPolicy(
        policy_id="pol_pm09",
        version="1.0",
        max_position_fraction=Decimal("0.50"),
        max_open_positions=3,
        min_order_notional=Decimal("10000"),
    )
    risk_manager = PortfolioRiskManager(
        policy=risk_policy,
        initial_equity=Decimal("100000000"),
        start_time=NOW,
    )
    risk_engine = RiskEngine(risk_manager=risk_manager)
    oms_store = OmsStore(tmp_path / "oms.sqlite3")
    fake_venue = DeterministicFakeVenue()
    order_router = OrderRouter(oms_store=oms_store, venue=fake_venue)
    approval_store = ManualApprovalStore()
    autonomous_limits = AutonomousLimits(
        max_single_order_notional=Decimal("10000000"),
        allowed_pairs=("btc_idr", "eth_idr", "sol_idr"),
    )
    lifecycle_store = StrategyLifecycleStore(tmp_path / "lifecycle.sqlite3")
    lifecycle_manager = StrategyLifecycleManager(store=lifecycle_store, oms_store=oms_store)

    pipeline = TradingPipeline(
        mode=ExecutionMode.AUTONOMOUS_LIMITED,
        gateway=gateway,
        constructor=constructor,
        risk_engine=risk_engine,
        oms_store=oms_store,
        order_router=order_router,
        approval_store=approval_store,
        autonomous_limits=autonomous_limits,
        estimated_fee_rate=Decimal("0.003"),
        fee_precision=8,
        quantity_precision=8,
        lifecycle_manager=lifecycle_manager,
    )
    return (
        pipeline,
        fake_venue,
        oms_store,
        approval_store,
        risk_engine,
        lifecycle_manager,
        lifecycle_store,
        ticker,
    )


def test_pm_09_0(tmp_path: Path) -> None:
    """PM-09-AC0: Partial entry fill receives exits only for actual filled quantity."""
    store = StrategyLifecycleStore(tmp_path / "lifecycle.sqlite3")
    manager = StrategyLifecycleManager(store=store)

    manager.register_strategy(
        strategy_id="strat_c02",
        pair="btc_idr",
        revision=0,
    )

    # Entry order intended 0.010 BTC, but venue only partially fills 0.004 BTC
    entry_order_id = "ord_entry_1"
    desired_qty = Decimal("0.010")
    filled_qty = Decimal("0.004")
    entry_price = Decimal("500000000")
    entry_atr = Decimal("10000000")
    stop_loss = Decimal("480000000")
    take_profit = Decimal("540000000")

    # Record partial fill in lifecycle manager
    updated_exit_state = manager.record_partial_fill_entry(
        strategy_id="strat_c02",
        pair="btc_idr",
        order_id=entry_order_id,
        desired_qty=desired_qty,
        filled_qty=filled_qty,
        entry_price=entry_price,
        entry_atr=entry_atr,
        stop_loss=stop_loss,
        take_profit=take_profit,
    )

    pos_exit = updated_exit_state.for_pair("btc_idr")
    assert pos_exit is not None
    # Invariant: exit state tracks ONLY actual filled quantity, NEVER desired quantity!
    assert pos_exit.qty == Decimal("0.004")
    assert pos_exit.qty != desired_qty

    # Trigger exit decision via low bar hitting stop loss
    exit_bar = _make_bar(
        pair="btc_idr",
        open=Decimal("490000000"),
        high=Decimal("495000000"),
        low=Decimal("475000000"),  # breaches stop_loss 480,000,000
        close=Decimal("478000000"),
        volume=Decimal("1.5"),
        close_time=NOW + timedelta(minutes=15),
    )

    decisions = manager.evaluate_candidate_exits("strat_c02", exit_bar)
    assert len(decisions) == 1
    decision = decisions[0]
    assert decision.side == OrderSide.SELL
    # Invariant: exit decision covers ONLY actual filled quantity (0.004), preventing oversell!
    assert decision.qty == Decimal("0.004")
    assert decision.qty <= filled_qty


def test_pm_09_1(tmp_path: Path) -> None:
    """PM-09-AC1: Cancel uncertainty and late fills never permit blind replacement or oversell."""
    oms_store = OmsStore(tmp_path / "oms.sqlite3")
    fake_venue = DeterministicFakeVenue()
    router = OrderRouter(oms_store=oms_store, venue=fake_venue)
    lifecycle_store = StrategyLifecycleStore(tmp_path / "lifecycle.sqlite3")
    manager = StrategyLifecycleManager(store=lifecycle_store, oms_store=oms_store)

    manager.register_strategy("strat_c02", "btc_idr", revision=0)

    # 1. Create entry order with desired_qty 0.010, partially filled 0.004
    entry_order = OmsOrder(
        internal_order_id="ord_entry_part",
        client_order_id="cl_entry_part",
        pair="btc_idr",
        side=OrderSide.BUY,
        desired_qty=Decimal("0.010"),
        limit_price=Decimal("500000000"),
        order_type="limit",
        time_in_force="GTC",
        state=OmsOrderState.PARTIALLY_FILLED,
        venue_order_id="venue_1001",
        filled_qty=Decimal("0.004"),
        average_fill_price=Decimal("500000000"),
        created_at=NOW,
        updated_at=NOW,
        version=1,
    )
    oms_store.create_order(entry_order, event_id="evt_init_entry")
    fake_venue.orders["venue_1001"] = VenueOrder(
        order_id="venue_1001",
        client_order_id="cl_entry_part",
        pair="btc_idr",
        side=OrderSide.BUY,
        order_type="limit",
        price=Decimal("500000000"),
        original_qty=Decimal("0.010"),
        remaining_qty=Decimal("0.006"),
        executed_qty=Decimal("0.004"),
        status="open",
        submitted_at=NOW,
    )

    manager.record_partial_fill_entry(
        strategy_id="strat_c02",
        pair="btc_idr",
        order_id=entry_order.internal_order_id,
        desired_qty=entry_order.desired_qty,
        filled_qty=entry_order.filled_qty,
        entry_price=Decimal("500000000"),
        entry_atr=Decimal("10000000"),
        stop_loss=Decimal("480000000"),
    )

    # 2. On exit trigger, request cancellation of remainder (0.006)
    # Simulate network timeout during cancel dispatch -> cancel uncertainty
    fake_venue.cancel_scenario = "TIMEOUT"
    cancelled_order = router.cancel_order(entry_order, now=NOW + timedelta(seconds=1))

    # Invariant: order transitions to UNKNOWN due to cancel uncertainty
    assert cancelled_order.state == OmsOrderState.UNKNOWN

    # Invariant: cancel uncertainty prohibits blind replacement or submitting new orders
    with pytest.raises(Exception) as exc_info:
        manager.submit_candidate_exit(
            strategy_id="strat_c02",
            pair="btc_idr",
            exit_qty=Decimal("0.004"),
            limit_price=Decimal("480000000"),
            router=router,
            now=NOW + timedelta(seconds=2),
        )
    assert "UNCERTAIN" in str(exc_info.value).upper() or "UNKNOWN" in str(exc_info.value).upper()

    # 3. Simulate reconciliation of late fill: venue actually filled 0.003 before cancel
    # Total filled is now 0.007, remaining 0.003 cancelled.
    manager.reconcile_uncertain_order_fill(
        order_id=entry_order.internal_order_id,
        reconciled_filled_qty=Decimal("0.007"),
        terminal_state=OmsOrderState.CANCELLED,
        now=NOW + timedelta(seconds=5),
    )

    # Invariant: after reconciliation, exit state covers exactly reconciled filled qty (0.007)
    pos_exit = manager.get_exit_state("strat_c02").for_pair("btc_idr")
    assert pos_exit is not None
    assert pos_exit.qty == Decimal("0.007")

    # Exit cannot oversell beyond 0.007
    with pytest.raises(ValueError) as oversell_exc:
        manager.validate_exit_quantity(
            strategy_id="strat_c02",
            pair="btc_idr",
            requested_exit_qty=Decimal("0.010"),
        )
    assert "OVERSELL" in str(oversell_exc.value).upper()


def test_pm_09_2(tmp_path: Path) -> None:
    """PM-09-AC2: Draining prevents entry but retains eligible candidate exits."""
    (
        pipeline,
        fake_venue,
        oms_store,
        _,
        _,
        lifecycle_manager,
        lifecycle_store,
        ticker,
    ) = _setup_pipeline(tmp_path)

    lifecycle_manager.register_strategy("strat_drain_test", "btc_idr", revision=0)
    current_positions = {
        "btc_idr": Position(
            pair="btc_idr",
            base_qty=Decimal("0.005"),
            cost_basis=Decimal("2500000"),
        )
    }

    # Request drain for strategy
    drain_receipt = lifecycle_manager.request_drain(
        strategy_id="strat_drain_test",
        expected_revision=0,
        request_id="req_drain_test_1",
    )
    assert isinstance(drain_receipt, DrainReceipt)
    assert drain_receipt.status == "DRAINING"
    assert lifecycle_manager.is_draining("strat_drain_test")

    # 1. Attempt NEW ENTRY while draining -> MUST be rejected!
    entry_intent = SignalIntent(
        intent_id="intent_entry_drain",
        decision_ts=NOW,
        pair="btc_idr",
        side=OrderSide.BUY,
        desired_qty=Decimal("0.001"),
        limit_price=Decimal("500000000"),
        strategy_id="strat_drain_test",
    )
    rec_report = _make_reconciliation_report()

    report_entry = pipeline.step(
        [entry_intent],
        current_positions=current_positions,
        available_cash=Decimal("50000000"),
        current_equity=Decimal("52500000"),
        now=NOW,
        ticker_overrides={"btc_idr": ticker},
        reconciliation_report=rec_report,
    )
    assert report_entry.approved_count == 0
    assert any("DRAINING" in reason for reason in report_entry.rejected_reasons)

    # 2. Attempt CANDIDATE EXIT while draining -> MUST be retained and approved!
    exit_intent = SignalIntent(
        intent_id="intent_exit_drain",
        decision_ts=NOW,
        pair="btc_idr",
        side=OrderSide.SELL,
        desired_qty=Decimal("0.005"),
        limit_price=Decimal("500000000"),
        strategy_id="strat_drain_test",
    )
    report_exit = pipeline.step(
        [exit_intent],
        current_positions=current_positions,
        available_cash=Decimal("50000000"),
        current_equity=Decimal("52500000"),
        now=NOW,
        ticker_overrides={"btc_idr": ticker},
        reconciliation_report=rec_report,
    )
    assert report_exit.approved_count == 1
    assert len(report_exit.submitted_orders) == 1
    assert report_exit.submitted_orders[0].side == OrderSide.SELL


def test_pm_09_3(tmp_path: Path) -> None:
    """PM-09-AC3: New strategy cannot own pair until old position orders
    and reservations are resolved.
    """
    store = StrategyLifecycleStore(tmp_path / "lifecycle.sqlite3")
    oms_store = OmsStore(tmp_path / "oms.sqlite3")
    manager = StrategyLifecycleManager(store=store, oms_store=oms_store)

    manager.register_strategy("strat_old", "btc_idr", revision=0)
    manager.request_drain("strat_old", expected_revision=0, request_id="drain_old_1")

    pos_with_asset = {
        "btc_idr": Position(
            pair="btc_idr", base_qty=Decimal("0.005"), cost_basis=Decimal("2500000")
        )
    }
    pos_zero: dict[str, Position] = {}
    fresh_rec = _make_reconciliation_report(evaluated_at=NOW, healthy=True)

    # Attempt 1: Old position is non-zero
    with pytest.raises(LifecycleOwnershipTransferError) as exc_pos:
        manager.transfer_ownership(
            old_strategy_id="strat_old",
            new_strategy_id="strat_new",
            pair="btc_idr",
            expected_revision=1,
            request_id="trans_1",
            current_positions=pos_with_asset,
            nonterminal_orders=(),
            reservations=(),
            reconciliation_report=fresh_rec,
            now=NOW,
        )
    assert "OLD_STRATEGY_POSITION_NOT_RESOLVED" in str(exc_pos.value)

    # Attempt 2: Position is zero, but nonterminal order remains in OMS
    open_order = OmsOrder(
        internal_order_id="ord_open_1",
        client_order_id="cl_open_1",
        pair="btc_idr",
        side=OrderSide.SELL,
        desired_qty=Decimal("0.005"),
        limit_price=Decimal("500000000"),
        state=OmsOrderState.ACKNOWLEDGED,
        venue_order_id="venue_open_1",
        created_at=NOW,
        updated_at=NOW,
    )
    with pytest.raises(LifecycleOwnershipTransferError) as exc_ord:
        manager.transfer_ownership(
            old_strategy_id="strat_old",
            new_strategy_id="strat_new",
            pair="btc_idr",
            expected_revision=1,
            request_id="trans_2",
            current_positions=pos_zero,
            nonterminal_orders=(open_order,),
            reservations=(),
            reconciliation_report=fresh_rec,
            now=NOW,
        )
    assert "OLD_STRATEGY_ORDERS_NOT_RESOLVED" in str(exc_ord.value)

    # Attempt 3: Position zero, orders zero, but reservation remains
    reservation = PendingReservation(
        order_id="res_1",
        strategy_id="strat_old",
        pair="btc_idr",
        side=OrderSide.BUY,
        remaining_qty=Decimal("0.001"),
        reserved_notional=Decimal("500000"),
        reserved_fee=Decimal("1500"),
        reserved_risk=Decimal("4000"),
    )
    with pytest.raises(LifecycleOwnershipTransferError) as exc_res:
        manager.transfer_ownership(
            old_strategy_id="strat_old",
            new_strategy_id="strat_new",
            pair="btc_idr",
            expected_revision=1,
            request_id="trans_3",
            current_positions=pos_zero,
            nonterminal_orders=(),
            reservations=(reservation,),
            reconciliation_report=fresh_rec,
            now=NOW,
        )
    assert "OLD_STRATEGY_RESERVATIONS_NOT_RESOLVED" in str(exc_res.value)

    # Attempt 4: Reconciliation is stale
    stale_rec = _make_reconciliation_report(evaluated_at=NOW - timedelta(seconds=300), healthy=True)
    with pytest.raises(LifecycleOwnershipTransferError) as exc_rec:
        manager.transfer_ownership(
            old_strategy_id="strat_old",
            new_strategy_id="strat_new",
            pair="btc_idr",
            expected_revision=1,
            request_id="trans_4",
            current_positions=pos_zero,
            nonterminal_orders=(),
            reservations=(),
            reconciliation_report=stale_rec,
            now=NOW,
        )
    assert "RECONCILIATION_NOT_FRESH" in str(exc_rec.value)

    # Attempt 5: All resolved with fresh reconciliation -> Transfer succeeds!
    transfer_receipt = manager.transfer_ownership(
        old_strategy_id="strat_old",
        new_strategy_id="strat_new",
        pair="btc_idr",
        expected_revision=1,
        request_id="trans_5",
        current_positions=pos_zero,
        nonterminal_orders=(),
        reservations=(),
        reconciliation_report=fresh_rec,
        now=NOW,
    )
    assert transfer_receipt.old_strategy_id == "strat_old"
    assert transfer_receipt.new_strategy_id == "strat_new"
    assert manager.get_strategy_status("strat_old") == StrategyLifecycleStatus.RETIRED
    assert manager.get_strategy_status("strat_new") == StrategyLifecycleStatus.ACTIVE
    assert manager.get_pair_owner("btc_idr") == "strat_new"


def test_pm_09_4(tmp_path: Path) -> None:
    """PM-09-AC4: Unsellable dust blocks drain completion with an explicit reason."""
    store = StrategyLifecycleStore(tmp_path / "lifecycle.sqlite3")
    manager = StrategyLifecycleManager(store=store)

    manager.register_strategy("strat_dust", "btc_idr", revision=0)
    manager.request_drain("strat_dust", expected_revision=0, request_id="drain_dust_1")

    # Residual dust: 0.000001 BTC worth 500 IDR at 500,000,000 mark price.
    # Minimum venue order notional is 10,000 IDR.
    dust_position = {
        "btc_idr": Position(
            pair="btc_idr",
            base_qty=Decimal("0.000001"),
            cost_basis=Decimal("500"),
        )
    }
    fresh_rec = _make_reconciliation_report()

    with pytest.raises(UnsellableDustError) as exc_dust:
        manager.transfer_ownership(
            old_strategy_id="strat_dust",
            new_strategy_id="strat_next",
            pair="btc_idr",
            expected_revision=1,
            request_id="transfer_dust_attempt",
            current_positions=dust_position,
            nonterminal_orders=(),
            reservations=(),
            reconciliation_report=fresh_rec,
            min_order_notional=Decimal("10000"),
            mark_price=Decimal("500000000"),
            now=NOW,
        )
    assert "DRAIN_BLOCKED_UNSELLABLE_DUST" in str(exc_dust.value)


def test_pm_09_5(tmp_path: Path) -> None:
    """PM-09-AC5: Restart restores trailing state ownership and pending exits before resume."""
    db_path = tmp_path / "lifecycle.sqlite3"
    store1 = StrategyLifecycleStore(db_path)
    manager1 = StrategyLifecycleManager(store=store1)

    manager1.register_strategy("strat_trail", "btc_idr", revision=0)
    # Record initial position
    manager1.record_partial_fill_entry(
        strategy_id="strat_trail",
        pair="btc_idr",
        order_id="ord_trail_init",
        desired_qty=Decimal("0.002"),
        filled_qty=Decimal("0.002"),
        entry_price=Decimal("500000000"),
        entry_atr=Decimal("10000000"),
        stop_loss=Decimal("480000000"),
    )
    # Ratchet trailing stop with higher bar: high=560M -> trailing_sl=540M
    bar = _make_bar(
        pair="btc_idr",
        open=Decimal("510000000"),
        high=Decimal("560000000"),
        low=Decimal("505000000"),
        close=Decimal("555000000"),
        volume=Decimal("2.0"),
        close_time=NOW + timedelta(minutes=15),
    )
    manager1.advance_strategy_exits("strat_trail", bar)
    manager1.request_drain("strat_trail", expected_revision=0, request_id="drain_trail_1")

    state_before_restart = manager1.get_exit_state("strat_trail").for_pair("btc_idr")
    assert state_before_restart is not None
    assert state_before_restart.highest_price == Decimal("560000000")
    assert state_before_restart.stop_loss == Decimal("540000000")

    # Simulate restart by re-opening store and manager from disk
    del manager1
    del store1

    store2 = StrategyLifecycleStore(db_path)
    manager2 = StrategyLifecycleManager(store=store2)

    # Invariant: ownership status and trailing state are fully restored before resume
    assert manager2.get_strategy_status("strat_trail") == StrategyLifecycleStatus.DRAINING
    restored_exit = manager2.get_exit_state("strat_trail").for_pair("btc_idr")
    assert restored_exit is not None
    assert restored_exit.highest_price == Decimal("560000000")
    assert restored_exit.stop_loss == Decimal("540000000")
    assert restored_exit.qty == Decimal("0.002")


def test_pm_09_6(tmp_path: Path) -> None:
    """PM-09-AC6: Unsupported stop or order semantics reject rather than substitute behavior."""
    store = StrategyLifecycleStore(tmp_path / "lifecycle.sqlite3")
    manager = StrategyLifecycleManager(store=store)
    manager.register_strategy("strat_semantics", "btc_idr", revision=0)

    # Attempt 1: Native stop order requested on venue that does not support native stop orders
    with pytest.raises(UnsupportedOrderSemanticsError) as exc_stop:
        manager.validate_order_semantics(
            pair="btc_idr",
            order_type="stop_market",
            time_in_force="GTC",
            limit_price=Decimal("480000000"),
            venue_supports_native_stops=False,
        )
    assert "UNSUPPORTED_ORDER_SEMANTICS:NATIVE_STOPS_UNSUPPORTED" in str(exc_stop.value)

    # Attempt 2: Market order on Indodax venue requiring Limit + positive limit price
    with pytest.raises(UnsupportedOrderSemanticsError) as exc_market:
        manager.validate_order_semantics(
            pair="btc_idr",
            order_type="market",
            time_in_force="GTC",
            limit_price=None,
            venue_supports_native_stops=False,
        )
    assert "UNSUPPORTED_ORDER_SEMANTICS:LIMIT_ORDER_REQUIRED" in str(exc_market.value)

    # Attempt 3: Non-GTC time-in-force (e.g. IOC)
    with pytest.raises(UnsupportedOrderSemanticsError) as exc_tif:
        manager.validate_order_semantics(
            pair="btc_idr",
            order_type="limit",
            time_in_force="IOC",
            limit_price=Decimal("480000000"),
            venue_supports_native_stops=False,
        )
    assert "UNSUPPORTED_ORDER_SEMANTICS:GTC_REQUIRED" in str(exc_tif.value)


def test_pm_09_7(tmp_path: Path) -> None:
    """PM-09-AC7: Peak-equity-floor breach persists controlled close-out
    across restart and rebound.
    """
    db_path = tmp_path / "lifecycle.sqlite3"
    store = StrategyLifecycleStore(db_path)
    oms_store = OmsStore(tmp_path / "oms.sqlite3")
    fake_venue = DeterministicFakeVenue()
    router = OrderRouter(oms_store=oms_store, venue=fake_venue)
    manager = StrategyLifecycleManager(store=store, oms_store=oms_store)

    manager.register_strategy("strat_c02", "btc_idr", revision=0)

    # Open entry remainder order in OMS
    open_entry = OmsOrder(
        internal_order_id="ord_entry_floor",
        client_order_id="cl_entry_floor",
        pair="btc_idr",
        side=OrderSide.BUY,
        desired_qty=Decimal("0.005"),
        limit_price=Decimal("500000000"),
        state=OmsOrderState.ACKNOWLEDGED,
        venue_order_id="venue_1002",
        created_at=NOW,
        updated_at=NOW,
    )
    oms_store.create_order(open_entry, event_id="evt_init_floor")
    fake_venue.orders["venue_1002"] = VenueOrder(
        order_id="venue_1002",
        client_order_id="cl_entry_floor",
        pair="btc_idr",
        side=OrderSide.BUY,
        order_type="limit",
        price=Decimal("500000000"),
        original_qty=Decimal("0.005"),
        remaining_qty=Decimal("0.005"),
        executed_qty=Decimal("0"),
        status="open",
        submitted_at=NOW,
    )

    # Floor breach occurs: adjusted peak 500,000 -> floor 400,000. Equity drops to 390,000.
    breach_intent = FloorBreachIntent(
        breach_id="breach_001",
        period_id="rp_001",
        portfolio_revision=1,
        adjusted_peak_equity=Decimal("500000"),
        active_floor=Decimal("400000"),
        evaluated_equity=Decimal("390000"),
        drawdown_amount=Decimal("110000"),
        breached_at_utc=NOW,
    )

    closeout = manager.initiate_controlled_closeout(breach_intent)
    assert closeout.status in {
        ControlledCloseoutStatus.ACTIVE,
        ControlledCloseoutStatus.CANCEL_REMAINDERS,
    }
    assert manager.is_controlled_closeout_active()

    # Close-out execution: cancel entry remainders
    manager.execute_closeout_cancellations(router=router, now=NOW + timedelta(seconds=1))
    cancelled_entry = oms_store.load_order(open_entry.internal_order_id)
    assert cancelled_entry is not None
    assert cancelled_entry.state == OmsOrderState.CANCELLED

    # Simulate restart across crash
    del manager
    del store

    store2 = StrategyLifecycleStore(db_path)
    manager2 = StrategyLifecycleManager(store=store2, oms_store=oms_store)

    # Invariant: close-out survives restart
    assert manager2.is_controlled_closeout_active()
    active_closeout = manager2.get_active_closeout()
    assert active_closeout is not None
    assert active_closeout.breach_id == "breach_001"

    # Simulate price rebound: equity bounces back up to 450,000 (above floor 400,000)
    # Invariant: rebound does NOT clear the controlled close-out!
    manager2.evaluate_rebound_guard(
        current_equity=Decimal("450000"), active_floor=Decimal("400000")
    )
    assert manager2.is_controlled_closeout_active()


def test_pm_09_8(tmp_path: Path) -> None:
    """PM-09-AC8: Close-out coordinates pending exits and bot ownership without oversell."""
    (
        pipeline,
        fake_venue,
        oms_store,
        _,
        risk_engine,
        lifecycle_manager,
        lifecycle_store,
        ticker,
    ) = _setup_pipeline(tmp_path)

    lifecycle_manager.register_strategy("strat_c02", "btc_idr", revision=0)

    # Bot owns 0.005 BTC; unadopted account asset is 1.0 ETH (not adopted by any strategy)
    current_positions = {
        "btc_idr": Position(
            pair="btc_idr", base_qty=Decimal("0.005"), cost_basis=Decimal("2500000")
        ),
        "eth_idr": Position(
            pair="eth_idr", base_qty=Decimal("1.0"), cost_basis=Decimal("40000000")
        ),
    }
    # An exit order for btc_idr is ALREADY pending in OMS (e.g. submitted previously)
    existing_exit = OmsOrder(
        internal_order_id="ord_exit_pending",
        client_order_id="cl_exit_pending",
        pair="btc_idr",
        side=OrderSide.SELL,
        desired_qty=Decimal("0.005"),
        limit_price=Decimal("500000000"),
        state=OmsOrderState.ACKNOWLEDGED,
        venue_order_id="venue_1003",
        created_at=NOW,
        updated_at=NOW,
    )
    oms_store.create_order(existing_exit, event_id="evt_init_exit")

    breach_intent = FloorBreachIntent(
        breach_id="breach_002",
        period_id="rp_001",
        portfolio_revision=1,
        adjusted_peak_equity=Decimal("500000"),
        active_floor=Decimal("400000"),
        evaluated_equity=Decimal("380000"),
        drawdown_amount=Decimal("120000"),
        breached_at_utc=NOW,
    )
    lifecycle_manager.initiate_controlled_closeout(breach_intent)

    # Coordinate close-out:
    # 1. Does NOT create duplicate sell for btc_idr (already pending exit) -> prevents oversell!
    # 2. Does NOT touch unadopted eth_idr!
    closeout_intents = lifecycle_manager.plan_closeout_exits(
        current_positions=current_positions,
        adopted_pairs=("btc_idr",),
        mark_prices={"btc_idr": Decimal("500000000"), "eth_idr": Decimal("40000000")},
        min_order_notional=Decimal("10000"),
    )
    assert len(closeout_intents) == 0  # No duplicate sell planned!

    # 3. Unsafe writes (e.g. kill switch active) block closeout submission
    risk_engine.trigger_kill_switch("TEST_SAFETY_GATE")
    with pytest.raises(RuntimeError) as exc_kill:
        lifecycle_manager.dispatch_closeout_orders(
            router=pipeline.order_router,
            intents=closeout_intents,
            risk_engine=risk_engine,
        )
    assert "KILL_SWITCH_ACTIVE" in str(exc_kill.value)

    # 4. Manual resume cannot bypass peak-equity floor breach
    with pytest.raises(RuntimeError) as exc_resume:
        pipeline.recover_and_promote(
            ExecutionMode.READ_ONLY,
            reconciliation_report=_make_reconciliation_report(),
        )
    assert "PEAK_EQUITY_FLOOR_BREACH_ACTIVE" in str(exc_resume.value)


def test_pm_09_9(tmp_path: Path) -> None:
    """PM-09-AC9: Risk-period renewal requires completed close-out, zero UNKNOWN,
    no reservations, and fresh full reconciliation.
    """
    store = StrategyLifecycleStore(tmp_path / "lifecycle.sqlite3")
    alloc_store = AllocationStore(tmp_path / "alloc.sqlite3")
    oms_store = OmsStore(tmp_path / "oms.sqlite3")
    manager = StrategyLifecycleManager(
        store=store, oms_store=oms_store, allocation_store=alloc_store
    )

    # Create prior risk period
    prior_period = alloc_store.create_risk_period(
        initial_equity=Decimal("500000"),
        policy_id="pol_v1",
        release_ref="rel_01",
        predecessor_period_id=None,
        actor="operator",
        reason="initial_period",
        request_id="req_rp_0",
        revision=0,
    )

    breach_intent = FloorBreachIntent(
        breach_id="breach_009",
        period_id=prior_period.period_id,
        portfolio_revision=1,
        adjusted_peak_equity=Decimal("500000"),
        active_floor=Decimal("400000"),
        evaluated_equity=Decimal("380000"),
        drawdown_amount=Decimal("120000"),
        breached_at_utc=NOW,
    )
    alloc_store.record_breach_intent(breach_intent)
    manager.initiate_controlled_closeout(breach_intent)

    fresh_rec = _make_reconciliation_report(evaluated_at=NOW, healthy=True)

    # Attempt 1: Positions remain unliquidated -> fails
    with pytest.raises(RiskPeriodRenewalError) as exc_pos:
        manager.renew_risk_period(
            prior_period_id=prior_period.period_id,
            incident_review_ref="INC-2026-09-01",
            new_initial_equity=Decimal("380000"),
            new_policy_id="pol_v2",
            release_ref="rel_02",
            actor="operator_1",
            reason="drawdown_recovery",
            request_id="req_renew_1",
            expected_revision=1,
            current_positions={
                "btc_idr": Position(
                    pair="btc_idr", base_qty=Decimal("0.001"), cost_basis=Decimal("500000")
                )
            },
            nonterminal_orders=(),
            reservations=(),
            reconciliation_report=fresh_rec,
            now=NOW,
        )
    assert "CLOSEOUT_NOT_COMPLETED" in str(exc_pos.value)

    # Attempt 2: Order in OMS is UNKNOWN -> fails
    unknown_order = OmsOrder(
        internal_order_id="ord_unk_1",
        client_order_id="cl_unk_1",
        pair="btc_idr",
        side=OrderSide.SELL,
        desired_qty=Decimal("0.001"),
        limit_price=Decimal("500000000"),
        state=OmsOrderState.UNKNOWN,
        created_at=NOW,
        updated_at=NOW,
    )
    with pytest.raises(RiskPeriodRenewalError) as exc_unk:
        manager.renew_risk_period(
            prior_period_id=prior_period.period_id,
            incident_review_ref="INC-2026-09-01",
            new_initial_equity=Decimal("380000"),
            new_policy_id="pol_v2",
            release_ref="rel_02",
            actor="operator_1",
            reason="drawdown_recovery",
            request_id="req_renew_2",
            expected_revision=1,
            current_positions={},
            nonterminal_orders=(unknown_order,),
            reservations=(),
            reconciliation_report=fresh_rec,
            now=NOW,
        )
    assert "UNKNOWN_ORDERS_EXIST" in str(exc_unk.value)

    # Attempt 3: Pending reservation exists -> fails
    res = PendingReservation(
        order_id="res_renew",
        strategy_id="strat_c02",
        pair="btc_idr",
        side=OrderSide.BUY,
        remaining_qty=Decimal("0.001"),
        reserved_notional=Decimal("500000"),
        reserved_fee=Decimal("1500"),
        reserved_risk=Decimal("4000"),
    )
    with pytest.raises(RiskPeriodRenewalError) as exc_res:
        manager.renew_risk_period(
            prior_period_id=prior_period.period_id,
            incident_review_ref="INC-2026-09-01",
            new_initial_equity=Decimal("380000"),
            new_policy_id="pol_v2",
            release_ref="rel_02",
            actor="operator_1",
            reason="drawdown_recovery",
            request_id="req_renew_3",
            expected_revision=1,
            current_positions={},
            nonterminal_orders=(),
            reservations=(res,),
            reconciliation_report=fresh_rec,
            now=NOW,
        )
    assert "RESERVATIONS_EXIST" in str(exc_res.value)

    # Attempt 4: Late fill arrives before period closure -> prevents premature closure
    late_fill_position = {
        "btc_idr": Position(
            pair="btc_idr", base_qty=Decimal("0.0005"), cost_basis=Decimal("250000")
        )
    }
    with pytest.raises(RiskPeriodRenewalError) as exc_late:
        manager.renew_risk_period(
            prior_period_id=prior_period.period_id,
            incident_review_ref="INC-2026-09-01",
            new_initial_equity=Decimal("380000"),
            new_policy_id="pol_v2",
            release_ref="rel_02",
            actor="operator_1",
            reason="drawdown_recovery",
            request_id="req_renew_4",
            expected_revision=1,
            current_positions=late_fill_position,
            nonterminal_orders=(),
            reservations=(),
            reconciliation_report=fresh_rec,
            now=NOW,
        )
    assert "LATE_FILLS_PREVENT_PERIOD_CLOSURE" in str(
        exc_late.value
    ) or "CLOSEOUT_NOT_COMPLETED" in str(exc_late.value)

    # Mark closeout completed once all positions zero and orders zero
    manager.mark_closeout_completed(
        closeout_id=manager.get_active_closeout().closeout_id,
        terminal_equity=Decimal("380000"),
        realized_loss=Decimal("120000"),
        fill_links=("fill_001", "fill_002"),
        now=NOW,
    )

    # Success: Closeout completed, 0 positions, 0 orders, 0 reservations, fresh reconciliation
    terminal_record, new_period = manager.renew_risk_period(
        prior_period_id=prior_period.period_id,
        incident_review_ref="INC-2026-09-01",
        new_initial_equity=Decimal("380000"),
        new_policy_id="pol_v2",
        release_ref="rel_02",
        actor="operator_1",
        reason="drawdown_recovery",
        request_id="req_renew_success",
        expected_revision=1,
        current_positions={},
        nonterminal_orders=(),
        reservations=(),
        reconciliation_report=fresh_rec,
        now=NOW,
    )

    assert isinstance(terminal_record, PriorPeriodTerminalRecord)
    assert terminal_record.period_id == prior_period.period_id
    assert terminal_record.terminal_equity == Decimal("380000")
    assert terminal_record.realized_loss == Decimal("120000")
    assert terminal_record.incident_review_ref == "INC-2026-09-01"

    assert isinstance(new_period, RiskPeriod)
    assert new_period.predecessor_period_id == prior_period.period_id
    assert new_period.initial_equity == Decimal("380000")
    assert new_period.initial_peak_equity == Decimal("380000")
    assert new_period.status == "ACTIVE"
