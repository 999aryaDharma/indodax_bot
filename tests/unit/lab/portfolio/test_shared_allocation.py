"""Unit tests for PM-08: Shared capital allocation and stop risk sizing.

Covers:
- test_pm_08_0: Concurrent signals share cash without fixed quotas.
- test_pm_08_1: Invalid limits and overlapping pair owners reject policy.
- test_pm_08_2: Filled exposure and pending reservations consume headroom once.
- test_pm_08_3: Missing stop stale marks or unavailable costs reject new entry.
- test_pm_08_4: Below-minimum size rejects without rounding up or tightening stop.
- test_pm_08_5: Limit reduction below usage stops entry without forced sale.
- test_pm_08_6: Verified cash flows adjust baselines without hiding losses.
- test_pm_08_7: Priority and intent ordering reproduce allocation on replay.
- test_pm_08_8: Drawdown allowance 100000; equality triggers durable close-out.
- test_pm_08_9: Missing settings or unreviewed rules block policy activation.
- test_pm_08_10: Missing marks or costs block entry; valuation counts costs once.
- test_pm_08_peak_persistence: Adjusted peak and breach survive restart and resume.
- test_pm_08_12: New risk period binds reconciled equity to immutable predecessor.
- test_pm_08_13: Enforce qualified defaults; risk transfers atomically on fills.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from decimal import Decimal
from pathlib import Path

import pytest
from pydantic import ValidationError

from indodax_lab.backtest.costs import OrderSide
from indodax_lab.backtest.ledger import Position
from indodax_lab.contracts.decision import SignalIntent
from indodax_lab.portfolio.allocation import (
    AllocationError,
    AllocationPolicy,
    AllocationPolicyError,
    AllocationStore,
    SharedAllocationManager,
)
from indodax_lab.portfolio.constructor import PendingReservation, PortfolioState

NOW = datetime(2025, 1, 1, 12, 0, 0, tzinfo=UTC)


def _policy(**overrides: object) -> AllocationPolicy:
    params: dict[str, object] = {
        "policy_id": "test-alloc-policy",
        "version": "1",
        "max_risk_per_trade": Decimal("4000"),
        "max_global_risk": Decimal("10000"),
        "max_cluster_risk": Decimal("8000"),
        "cluster_pairs": ("btc_idr", "eth_idr", "sol_idr"),
        "max_daily_loss": Decimal("15000"),
        "max_pair_slots": 2,
        "max_pair_exposure_fraction": Decimal("0.25"),
        "max_total_exposure_fraction": Decimal("0.50"),
        "absolute_drawdown_allowance": Decimal("100000"),
        "min_order_notional": Decimal("10000"),
        "is_qualified": True,
        "cash_flow_rule_reviewed": True,
    }
    params.update(overrides)
    return AllocationPolicy(**params)


def _intent(
    pair: str = "btc_idr",
    qty: str = "0.001",
    price: str = "500000000",
    stop: str | None = "480000000",
    strategy_id: str = "agent-c07",
    intent_id: str = "intent-1",
    side: OrderSide = OrderSide.BUY,
) -> SignalIntent:
    return SignalIntent(
        intent_id=intent_id,
        decision_ts=NOW,
        pair=pair,
        side=side,
        desired_qty=Decimal(qty),
        limit_price=Decimal(price),
        stop_loss=Decimal(stop) if stop else None,
        strategy_id=strategy_id,
    )


# ---------------------------------------------------------------------------
# PM-08-AC0: Shared pool allocation without fixed quotas
# ---------------------------------------------------------------------------


def test_pm_08_0() -> None:
    """Concurrent signals share available cash without fixed quotas."""
    # Shared cash is 30,000. Strategy A wants ~20,000, Strategy B wants ~20,000.
    # Without fixed quotas (e.g. 15,000 each), Strategy A can take 20,000.
    # Strategy B only has 10,000 left (minus fees), so its 20,000 request is sized down or rejected,
    # and the two cannot spend the same cash twice.
    state = PortfolioState(
        valuation_currency="IDR",
        cash_balance=Decimal("30000"),
        mark_prices={"btc_idr": Decimal("100000"), "eth_idr": Decimal("100000")},
        revision=1,
    )
    policy = _policy(
        max_pair_exposure_fraction=Decimal("0.80"),
        max_total_exposure_fraction=Decimal("1.0"),
        strategy_priorities={"strat-a": 10, "strat-b": 5},
    )
    manager = SharedAllocationManager(
        active_policy=policy, initial_equity=Decimal("30000"), start_time=NOW
    )

    intent_a = _intent(
        pair="btc_idr",
        qty="0.2",
        price="100000",
        stop="90000",
        strategy_id="strat-a",
        intent_id="a-1",
    )
    intent_b = _intent(
        pair="eth_idr",
        qty="0.2",
        price="100000",
        stop="90000",
        strategy_id="strat-b",
        intent_id="b-1",
    )

    assessments, next_state = manager.allocate_batch(
        [intent_a, intent_b],
        state,
        evaluation_time=NOW,
        estimated_fee_rate=Decimal("0.003"),
        fee_precision=0,
        quantity_precision=4,
    )

    assert len(assessments) == 2
    assert assessments[0].approved is True
    assert assessments[0].intent_id == "a-1"
    # Strategy A reserved ~20,000 notional + fees
    assert assessments[0].approved_notional == Decimal("20000")
    assert assessments[0].reserved_fee == Decimal("60")  # 20000 * 0.003

    # Total reserved cash in next_state = 20060; remaining available cash = 9940
    assert next_state.reserved_cash == Decimal("20060")
    assert next_state.available_cash == Decimal("9940")

    # Strategy B cannot spend the cash already reserved by A.
    # Sizing down to available cash: 9940 / 1.003 = 9910.26... -> notional < min 10000 -> rejected
    assert assessments[1].intent_id == "b-1"
    assert assessments[1].approved is False
    assert assessments[1].reason_code == "BELOW_MIN_SIZE_REJECTED"


# ---------------------------------------------------------------------------
# PM-08-AC1: Invalid risk or exposure limits and overlapping pair owners
# ---------------------------------------------------------------------------


def test_pm_08_1() -> None:
    """Invalid risk or exposure limits and overlapping pair owners reject policy."""
    # 1. Negative or zero risk limits
    with pytest.raises((ValueError, ValidationError)):
        _policy(max_risk_per_trade=Decimal("-100"))
    with pytest.raises((ValueError, ValidationError)):
        _policy(max_risk_per_trade=Decimal("0"))
    with pytest.raises((ValueError, ValidationError)):
        _policy(max_global_risk=Decimal("-5000"))
    with pytest.raises((ValueError, ValidationError)):
        _policy(max_cluster_risk=Decimal("0"))
    with pytest.raises((ValueError, ValidationError)):
        _policy(max_daily_loss=Decimal("-1000"))
    with pytest.raises((ValueError, ValidationError)):
        _policy(absolute_drawdown_allowance=Decimal("0"))

    # 2. Exposure fraction > 1.0 or <= 0
    with pytest.raises((ValueError, ValidationError)):
        _policy(max_pair_exposure_fraction=Decimal("1.5"))
    with pytest.raises((ValueError, ValidationError)):
        _policy(max_pair_exposure_fraction=Decimal("0"))
    with pytest.raises((ValueError, ValidationError)):
        _policy(max_total_exposure_fraction=Decimal("1.2"))

    # 3. Overlapping pair owners
    with pytest.raises((ValueError, ValidationError), match="OVERLAPPING_PAIR_OWNERS"):
        _policy(
            pair_owners=(
                ("btc_idr", "agent-c07"),
                ("btc_idr", "agent-c08"),
            )
        )


# ---------------------------------------------------------------------------
# PM-08-AC2: Exactly-once cash and risk consumption
# ---------------------------------------------------------------------------


def test_pm_08_2() -> None:
    """Filled exposure and reservations consume cash and risk headroom once."""
    # Existing held position: 10,000 notional on BTC with 500 modeled position risk
    # Pending reservation: 10,000 notional + 30 fee + 1,000 risk on ETH
    position = Position(pair="btc_idr", base_qty=Decimal("0.1"), cost_basis=Decimal("10000"))
    reservation = PendingReservation(
        order_id="eth-res-1",
        strategy_id="agent-eth",
        pair="eth_idr",
        side=OrderSide.BUY,
        remaining_qty=Decimal("0.1"),
        reserved_notional=Decimal("10000"),
        reserved_fee=Decimal("30"),
        reserved_risk=Decimal("1000"),
    )
    state = PortfolioState(
        valuation_currency="IDR",
        cash_balance=Decimal("50000"),
        positions=(position,),
        mark_prices={
            "btc_idr": Decimal("100000"),
            "eth_idr": Decimal("100000"),
            "sol_idr": Decimal("100000"),
        },
        reservations=(reservation,),
        revision=2,
    )
    policy = _policy(max_global_risk=Decimal("2000"), max_pair_slots=3)
    manager = SharedAllocationManager(
        active_policy=policy,
        initial_equity=Decimal("60000"),
        start_time=NOW,
        position_risks={"btc_idr": Decimal("500")},
    )

    # Cash consumption: cash_balance (50000) - reserved_cash (10030) = 39970
    assert state.reserved_cash == Decimal("10030")
    assert state.available_cash == Decimal("39970")

    # Risk headroom:
    # Held risk = 500, Pending risk = 1000 -> Total risk used = 1500.
    # Max global risk = 2000 -> remaining risk headroom = 500!
    assert manager.get_total_used_risk(state) == Decimal("1500")
    assert manager.get_remaining_global_risk(state) == Decimal("500")

    # A third order requesting 1000 risk should be capped at 500 risk
    intent_sol = _intent(
        pair="sol_idr",
        qty="0.1",
        price="100000",
        stop="90000",
        strategy_id="agent-sol",
        intent_id="sol-1",
    )
    # Stop distance = 10,000. Risk per unit ~ 10,000 + 0.003 * 190000 = 10570.
    # Max risk allowed = 500 -> allowed qty = 500 / 10570 = 0.0473
    # Allowed notional = 0.0473 * 100000 = 4730 < min 10000 -> BELOW_MIN_SIZE_REJECTED
    assessment = manager.assess_intent(
        intent_sol,
        state,
        evaluation_time=NOW,
        estimated_fee_rate=Decimal("0.003"),
        fee_precision=0,
        quantity_precision=4,
    )
    assert assessment.approved is False
    assert assessment.reason_code == "BELOW_MIN_SIZE_REJECTED"


# ---------------------------------------------------------------------------
# PM-08-AC3: Missing stop, stale marks, or unavailable costs reject entry
# ---------------------------------------------------------------------------


def test_pm_08_3() -> None:
    """Missing stop stale marks or unavailable costs reject new entry."""
    state = PortfolioState(
        valuation_currency="IDR",
        cash_balance=Decimal("100000"),
        mark_prices={"btc_idr": Decimal("100000")},
        revision=1,
    )
    policy = _policy()
    manager = SharedAllocationManager(
        active_policy=policy, initial_equity=Decimal("100000"), start_time=NOW
    )

    # 1. Missing stop loss
    intent_no_stop = _intent(stop=None)
    res1 = manager.assess_intent(
        intent_no_stop,
        state,
        evaluation_time=NOW,
        estimated_fee_rate=Decimal("0.003"),
        fee_precision=0,
        quantity_precision=4,
    )
    assert res1.approved is False
    assert res1.reason_code in ("MISSING_OR_INVALID_STOP", "RISK_STOP_REQUIRED")

    # Stop loss >= limit price
    intent_invalid_stop = _intent(stop="100000")
    res1b = manager.assess_intent(
        intent_invalid_stop,
        state,
        evaluation_time=NOW,
        estimated_fee_rate=Decimal("0.003"),
        fee_precision=0,
        quantity_precision=4,
    )
    assert res1b.approved is False
    assert res1b.reason_code in ("MISSING_OR_INVALID_STOP", "RISK_STOP_REQUIRED")

    # 2. Stale marks (> 120s old)
    intent_normal = _intent(stop="90000")
    stale_time = NOW + timedelta(seconds=130)
    mark_timestamps = {"btc_idr": NOW}
    res2 = manager.assess_intent(
        intent_normal,
        state,
        evaluation_time=stale_time,
        estimated_fee_rate=Decimal("0.003"),
        fee_precision=0,
        quantity_precision=4,
        mark_timestamps=mark_timestamps,
        max_mark_age=timedelta(seconds=120),
    )
    assert res2.approved is False
    assert res2.reason_code == "STALE_MARK_PRICE"

    # Missing mark price
    state_no_mark = PortfolioState(
        valuation_currency="IDR",
        cash_balance=Decimal("100000"),
        mark_prices={"eth_idr": Decimal("100000")},
        revision=1,
    )
    res2b = manager.assess_intent(
        intent_normal,
        state_no_mark,
        evaluation_time=NOW,
        estimated_fee_rate=Decimal("0.003"),
        fee_precision=0,
        quantity_precision=4,
    )
    assert res2b.approved is False
    assert res2b.reason_code == "MISSING_MARK_PRICE"

    # 3. Unavailable costs
    res3 = manager.assess_intent(
        intent_normal, state, evaluation_time=NOW, estimated_fee_rate=None, fee_precision=None
    )
    assert res3.approved is False
    assert res3.reason_code == "COST_AND_PRECISION_REQUIRED"


# ---------------------------------------------------------------------------
# PM-08-AC4: Below-minimum size rejection and venue constraints
# ---------------------------------------------------------------------------


def test_pm_08_4() -> None:
    """Below-minimum size rejects without rounding up or tightening stop."""
    state = PortfolioState(
        valuation_currency="IDR",
        cash_balance=Decimal("100000"),
        mark_prices={"btc_idr": Decimal("100000")},
        revision=1,
    )
    policy = _policy(min_order_notional=Decimal("10000"))
    manager = SharedAllocationManager(
        active_policy=policy, initial_equity=Decimal("100000"), start_time=NOW
    )

    # Strategy requests a tiny order of 0.05 BTC (5,000 notional), below min 10,000
    intent_tiny = _intent(qty="0.05", price="100000", stop="90000")
    res = manager.assess_intent(
        intent_tiny,
        state,
        evaluation_time=NOW,
        estimated_fee_rate=Decimal("0.003"),
        fee_precision=0,
        quantity_precision=4,
    )
    # Must NOT round upward to 0.1 (10,000 notional)!
    assert res.approved is False
    assert res.approved_qty == Decimal("0")
    assert res.reason_code == "BELOW_MIN_SIZE_REJECTED"

    # Planned exit constraint check:
    # Suppose entry is 0.1 BTC at 100,000 (10,000 notional), which meets min entry notional.
    # But stop loss is at 50,000. At stop exit, 0.1 * 50,000 = 5,000 notional < min 10,000!
    # The planned exit cannot execute under venue minimums!
    intent_bad_exit = _intent(qty="0.1", price="100000", stop="50000")
    res_exit = manager.assess_intent(
        intent_bad_exit,
        state,
        evaluation_time=NOW,
        estimated_fee_rate=Decimal("0.003"),
        fee_precision=0,
        quantity_precision=4,
    )
    # Must reject without tightening the stop to 90,000 or rounding quantity upward!
    assert res_exit.approved is False
    assert res_exit.reason_code in ("PLANNED_EXIT_BELOW_MIN_SIZE", "BELOW_MIN_SIZE_REJECTED")


# ---------------------------------------------------------------------------
# PM-08-AC5: Risk or exposure limit reduction stops entry without forced sale
# ---------------------------------------------------------------------------


def test_pm_08_5() -> None:
    """Limit reduction below current usage stops entry without forced sale."""
    # Held position: 20,000 notional on BTC
    position = Position(pair="btc_idr", base_qty=Decimal("0.2"), cost_basis=Decimal("20000"))
    state = PortfolioState(
        valuation_currency="IDR",
        cash_balance=Decimal("80000"),
        positions=(position,),
        mark_prices={"btc_idr": Decimal("100000")},
        revision=1,
    )
    # Total equity = 100,000.
    # Previous policy allowed 25% pair exposure (25,000).
    # New policy reduces max_pair_exposure_fraction to 10% (10,000 max pair notional).
    # Current held (20,000) > new limit (10,000).
    policy_reduced = _policy(max_pair_exposure_fraction=Decimal("0.10"))
    manager = SharedAllocationManager(
        active_policy=policy_reduced, initial_equity=Decimal("100000"), start_time=NOW
    )

    intent_buy = _intent(pair="btc_idr", qty="0.1", price="100000", stop="90000")
    res = manager.assess_intent(
        intent_buy,
        state,
        evaluation_time=NOW,
        estimated_fee_rate=Decimal("0.003"),
        fee_precision=0,
        quantity_precision=4,
    )
    # New entry stopped
    assert res.approved is False
    assert res.reason_code in (
        "EXPOSURE_LIMIT_EXCEEDED",
        "CAPACITY_EXCEEDED",
        "BELOW_MIN_SIZE_REJECTED",
    )

    # Existing position is preserved intact; NOT forcibly sold
    assert state.positions[0].base_qty == Decimal("0.2")


# ---------------------------------------------------------------------------
# PM-08-AC6: Verified cash flows adjust risk baselines without hiding losses
# ---------------------------------------------------------------------------


def test_pm_08_6() -> None:
    """Verified cash flows adjust risk baselines without hiding losses."""
    # Initial capital: 500,000. Peak = 500,000.
    # Trading loss occurs: equity drops to 480,000 (trading loss = 20,000, drawdown = 20,000).
    # External verified deposit: +100,000.
    # New equity = 580,000.
    # Adjusted peak = 500,000 + 100,000 = 600,000.
    # Drawdown = adjusted peak (600,000) - current equity (580,000) = 20,000.
    # The 20,000 trading loss is NOT hidden by the deposit!
    policy = _policy()
    manager = SharedAllocationManager(
        active_policy=policy, initial_equity=Decimal("500000"), start_time=NOW
    )

    state_before = PortfolioState(
        valuation_currency="IDR",
        cash_balance=Decimal("480000"),
        mark_prices={"btc_idr": Decimal("100000")},
        revision=1,
    )
    report_before = manager.evaluate_portfolio(state_before, evaluation_time=NOW)
    assert report_before.adjusted_peak_equity == Decimal("500000")
    assert report_before.net_equity == Decimal("480000")
    assert report_before.peak_drawdown == Decimal("20000")

    # Record verified deposit
    manager.record_verified_cash_flow(
        flow_id="dep-1",
        amount=Decimal("100000"),
        flow_type="DEPOSIT",
        timestamp_utc=NOW,
        evidence_ref="bank-transfer-1",
        actor="operator",
        reason="additional capital",
    )

    state_after = PortfolioState(
        valuation_currency="IDR",
        cash_balance=Decimal("580000"),
        mark_prices={"btc_idr": Decimal("100000")},
        revision=2,
    )
    report_after = manager.evaluate_portfolio(state_after, evaluation_time=NOW)
    assert report_after.adjusted_peak_equity == Decimal("600000")
    assert report_after.net_equity == Decimal("580000")
    assert report_after.peak_drawdown == Decimal("20000")  # Drawdown unchanged, loss preserved!


# ---------------------------------------------------------------------------
# PM-08-AC7: Deterministic priority and intent replay ordering
# ---------------------------------------------------------------------------


def test_pm_08_7() -> None:
    """Priority and intent ordering reproduce identical allocation on replay."""
    state = PortfolioState(
        valuation_currency="IDR",
        cash_balance=Decimal("100000"),
        mark_prices={
            "btc_idr": Decimal("100000"),
            "eth_idr": Decimal("50000"),
            "sol_idr": Decimal("25000"),
        },
        revision=1,
    )
    policy = _policy(
        strategy_priorities={"strat-high": 100, "strat-mid": 50, "strat-low": 10},
        max_pair_slots=2,
    )

    intents = [
        _intent(
            pair="sol_idr",
            qty="0.5",
            price="25000",
            stop="20000",
            strategy_id="strat-low",
            intent_id="sol-1",
        ),
        _intent(
            pair="btc_idr",
            qty="0.2",
            price="100000",
            stop="90000",
            strategy_id="strat-high",
            intent_id="btc-1",
        ),
        _intent(
            pair="eth_idr",
            qty="0.4",
            price="50000",
            stop="45000",
            strategy_id="strat-mid",
            intent_id="eth-1",
        ),
    ]

    manager1 = SharedAllocationManager(
        active_policy=policy, initial_equity=Decimal("100000"), start_time=NOW
    )
    assessments1, state1 = manager1.allocate_batch(
        intents,
        state,
        evaluation_time=NOW,
        estimated_fee_rate=Decimal("0.003"),
        fee_precision=0,
        quantity_precision=4,
    )

    # Replay in different order
    shuffled_intents = [intents[1], intents[0], intents[2]]
    manager2 = SharedAllocationManager(
        active_policy=policy, initial_equity=Decimal("100000"), start_time=NOW
    )
    assessments2, state2 = manager2.allocate_batch(
        shuffled_intents,
        state,
        evaluation_time=NOW,
        estimated_fee_rate=Decimal("0.003"),
        fee_precision=0,
        quantity_precision=4,
    )

    # Identical allocation order and results
    assert [a.intent_id for a in assessments1] == ["btc-1", "eth-1", "sol-1"]
    assert [a.intent_id for a in assessments2] == ["btc-1", "eth-1", "sol-1"]
    assert [a.approved for a in assessments1] == [a.approved for a in assessments2]
    assert [a.approved_qty for a in assessments1] == [a.approved_qty for a in assessments2]
    assert state1.available_cash == state2.available_cash


# ---------------------------------------------------------------------------
# PM-08-AC8: Absolute drawdown allowance and close-out triggers
# ---------------------------------------------------------------------------


def test_pm_08_8() -> None:
    """Absolute drawdown allowance stays 100000.

    Peaks 500000, 600000 and 1000000 yield floors 400000, 500000 and 900000,
    and equality triggers durable close-out.
    """
    policy = _policy(absolute_drawdown_allowance=Decimal("100000"))

    # Peak 500,000 -> Floor 400,000
    m1 = SharedAllocationManager(
        active_policy=policy, initial_equity=Decimal("500000"), start_time=NOW
    )
    rep1 = m1.evaluate_portfolio(
        PortfolioState(valuation_currency="IDR", cash_balance=Decimal("500000"), revision=1), NOW
    )
    assert rep1.adjusted_peak_equity == Decimal("500000")
    assert rep1.active_floor == Decimal("400000")
    assert rep1.is_floor_breached is False

    # Peak 600,000 -> Floor 500,000
    m2 = SharedAllocationManager(
        active_policy=policy, initial_equity=Decimal("600000"), start_time=NOW
    )
    rep2 = m2.evaluate_portfolio(
        PortfolioState(valuation_currency="IDR", cash_balance=Decimal("600000"), revision=1), NOW
    )
    assert rep2.adjusted_peak_equity == Decimal("600000")
    assert rep2.active_floor == Decimal("500000")

    # Peak 1,000,000 -> Floor 900,000
    m3 = SharedAllocationManager(
        active_policy=policy, initial_equity=Decimal("1000000"), start_time=NOW
    )
    rep3 = m3.evaluate_portfolio(
        PortfolioState(valuation_currency="IDR", cash_balance=Decimal("1000000"), revision=1), NOW
    )
    assert rep3.adjusted_peak_equity == Decimal("1000000")
    assert rep3.active_floor == Decimal("900000")

    # Equality triggers close-out (Peak 500,000, Equity = 400,000)
    rep_breach = m1.evaluate_portfolio(
        PortfolioState(valuation_currency="IDR", cash_balance=Decimal("400000"), revision=2), NOW
    )
    assert rep_breach.is_floor_breached is True
    assert m1.is_breached is True
    assert m1.active_breach_intent is not None
    assert m1.active_breach_intent.active_floor == Decimal("400000")

    # Subsequent entry is rejected with DRAWDOWN_BREACH_HALT
    intent = _intent(price="100000", stop="90000")
    res = m1.assess_intent(
        intent,
        PortfolioState(valuation_currency="IDR", cash_balance=Decimal("400000"), revision=2),
        NOW,
        estimated_fee_rate=Decimal("0.003"),
        fee_precision=0,
        quantity_precision=4,
    )
    assert res.approved is False
    assert res.reason_code == "DRAWDOWN_BREACH_HALT"


# ---------------------------------------------------------------------------
# PM-08-AC9: Policy activation qualification and restart persistence
# ---------------------------------------------------------------------------


def test_pm_08_9(tmp_path: Path) -> None:
    """Policy activation requires qualification and cash-flow review.

    Missing required risk settings or unreviewed cash-flow rules block activation.
    Restart never resets active policy or cumulative losses.
    """
    db_path = tmp_path / "allocation.db"
    store = AllocationStore(db_path)

    # 1. Missing required risk setting blocks activation
    invalid_policy_dict = _policy().model_dump()
    invalid_policy_dict["max_risk_per_trade"] = None
    with pytest.raises((ValueError, ValidationError, AllocationPolicyError)):
        AllocationPolicy(**invalid_policy_dict)

    # 2. Unreviewed cash flow adjustment rules block activation
    unreviewed_policy = _policy(cash_flow_rule_reviewed=False)
    with pytest.raises(AllocationPolicyError, match="UNREVIEWED_CASH_FLOW_RULES"):
        store.activate_policy(
            unreviewed_policy,
            actor="operator",
            reason="test",
            request_id="req-1",
            expected_revision=0,
        )

    # 3. Numeric defaults without qualification block activation
    unqualified_policy = _policy(is_qualified=False)
    with pytest.raises(AllocationPolicyError, match="POLICY_QUALIFICATION_REQUIRED"):
        store.activate_policy(
            unqualified_policy,
            actor="operator",
            reason="test",
            request_id="req-2",
            expected_revision=0,
        )

    # 4. Qualified reviewed policy activates successfully
    valid_policy = _policy(is_qualified=True, cash_flow_rule_reviewed=True)
    store.activate_policy(
        valid_policy, actor="operator", reason="activate", request_id="req-3", expected_revision=0
    )
    assert store.get_active_policy() is not None
    assert store.get_active_policy().policy_id == valid_policy.policy_id

    # Record a loss in risk state
    store.save_risk_state(
        adjusted_peak_equity=Decimal("500000"),
        cumulative_trading_loss=Decimal("25000"),
        is_breached=False,
    )

    # Restart store from disk: active policy and losses are NOT reset
    restarted_store = AllocationStore(db_path)
    assert restarted_store.get_active_policy().policy_id == valid_policy.policy_id
    state = restarted_store.load_risk_state()
    assert Decimal(state["cumulative_trading_loss"]) == Decimal("25000")


# ---------------------------------------------------------------------------
# PM-08-AC10: Missing marks or exit costs block entry; peak valuation counts exit costs once
# ---------------------------------------------------------------------------


def test_pm_08_10() -> None:
    """Missing marks or exit costs block entry.

    Valuation counts costs once and reports peak drawdown separately.
    """
    position = Position(pair="btc_idr", base_qty=Decimal("0.5"), cost_basis=Decimal("50000"))
    state = PortfolioState(
        valuation_currency="IDR",
        cash_balance=Decimal("50000"),
        positions=(position,),
        mark_prices={"btc_idr": Decimal("100000")},
        revision=1,
    )
    policy = _policy()
    manager = SharedAllocationManager(
        active_policy=policy, initial_equity=Decimal("100000"), start_time=NOW
    )

    # Gross equity = 50,000 cash + (0.5 * 100,000) assets = 100,000
    # Exit fee rate = 0.003 -> exit cost = 50,000 * 0.003 = 150
    # Net equity = 100,000 - 150 = 99,850 (exit costs counted ONCE)
    report = manager.evaluate_portfolio(state, evaluation_time=NOW, exit_fee_rate=Decimal("0.003"))
    assert report.gross_equity == Decimal("100000")
    assert report.estimated_exit_costs == Decimal("150")
    assert report.net_equity == Decimal("99850")
    assert report.peak_drawdown == Decimal("150")

    # Missing mark on entry pair blocks new entry
    intent_no_mark = _intent(pair="eth_idr", qty="0.1", price="100000", stop="90000")
    res = manager.assess_intent(
        intent_no_mark,
        state,
        evaluation_time=NOW,
        estimated_fee_rate=Decimal("0.003"),
        fee_precision=0,
        quantity_precision=4,
    )
    assert res.approved is False
    assert res.reason_code == "MISSING_MARK_PRICE"

    # Missing exit costs block new entry
    intent_valid = _intent(pair="btc_idr", qty="0.1", price="100000", stop="90000")
    res_no_cost = manager.assess_intent(
        intent_valid, state, evaluation_time=NOW, estimated_fee_rate=None, fee_precision=None
    )
    assert res_no_cost.approved is False
    assert res_no_cost.reason_code == "COST_AND_PRECISION_REQUIRED"


# ---------------------------------------------------------------------------
# PM-08-AC11: Peak and breach persistence across restart and manual resume
# ---------------------------------------------------------------------------


def test_pm_08_peak_persistence(tmp_path: Path) -> None:
    """Adjusted peak and drawdown breach survive restart and manual resume.

    Losses never lower floor, missing marks never establish peak,
    and cash flows are not trading PnL.
    """
    db_path = tmp_path / "alloc_persistence.db"
    store = AllocationStore(db_path)
    policy = _policy(is_qualified=True, cash_flow_rule_reviewed=True)
    store.activate_policy(
        policy, actor="op", reason="init", request_id="init-1", expected_revision=0
    )

    manager = SharedAllocationManager(
        store=store, active_policy=policy, initial_equity=Decimal("500000"), start_time=NOW
    )

    # Establish a higher peak: 600,000
    state_high = PortfolioState(
        valuation_currency="IDR", cash_balance=Decimal("600000"), revision=1
    )
    rep1 = manager.evaluate_portfolio(state_high, NOW)
    assert rep1.adjusted_peak_equity == Decimal("600000")
    assert rep1.active_floor == Decimal("500000")

    # Equity drops to 550,000: floor remains 500,000 (trading loss NEVER lowers floor!)
    state_drop = PortfolioState(
        valuation_currency="IDR", cash_balance=Decimal("550000"), revision=2
    )
    rep2 = manager.evaluate_portfolio(state_drop, NOW)
    assert rep2.adjusted_peak_equity == Decimal("600000")
    assert rep2.active_floor == Decimal("500000")

    # Missing mark cannot establish a peak
    with pytest.raises((AllocationError, ValidationError)):
        PortfolioState(
            valuation_currency="IDR",
            cash_balance=Decimal("700000"),
            positions=(
                Position(pair="btc_idr", base_qty=Decimal("1"), cost_basis=Decimal("10000")),
            ),
            mark_prices={"eth_idr": Decimal("1000")},  # btc mark missing
            revision=3,
        )
    # Peak remains 600,000
    assert manager.adjusted_peak_equity == Decimal("600000")

    # Cause breach: equity drops to 500,000 (floor breached!)
    state_breach = PortfolioState(
        valuation_currency="IDR", cash_balance=Decimal("500000"), revision=4
    )
    rep_breach = manager.evaluate_portfolio(state_breach, NOW)
    assert rep_breach.is_floor_breached is True
    assert manager.is_breached is True

    # RESTART from disk
    restarted_manager = SharedAllocationManager(store=store, start_time=NOW)
    assert restarted_manager.adjusted_peak_equity == Decimal("600000")
    assert restarted_manager.is_breached is True

    # Manual resume cannot clear a drawdown breach!
    with pytest.raises(AllocationError, match="CANNOT_RESUME_BREACHED_PERIOD"):
        restarted_manager.resume_trading()


# ---------------------------------------------------------------------------
# PM-08-AC12: Risk period lifecycle bound to immutable predecessor
# ---------------------------------------------------------------------------


def test_pm_08_12(tmp_path: Path) -> None:
    """New risk period binds actual reconciled equity and policy to predecessor.

    Old losses and peak remain unchanged and ordinary resume cannot create a period.
    """
    db_path = tmp_path / "risk_period.db"
    store = AllocationStore(db_path)
    policy = _policy(is_qualified=True, cash_flow_rule_reviewed=True)
    store.activate_policy(
        policy, actor="op", reason="init", request_id="req-p1", expected_revision=0
    )

    # Initial risk period P1
    p1 = store.create_risk_period(
        initial_equity=Decimal("500000"),
        policy_id=policy.policy_id,
        release_ref="rel-v1",
        predecessor_period_id=None,
        actor="operator",
        reason="initial period",
        request_id="p1-req",
        revision=1,
    )
    assert p1.period_id is not None
    assert p1.initial_equity == Decimal("500000")
    assert p1.predecessor_period_id is None

    # Simulate closeout after breach at 400,000 reconciled equity
    store.terminate_risk_period(
        p1.period_id, terminal_equity=Decimal("400000"), realized_loss=Decimal("100000")
    )

    # Create new risk period P2 bound to predecessor P1
    p2 = store.create_risk_period(
        initial_equity=Decimal("400000"),
        policy_id=policy.policy_id,
        release_ref="rel-v2",
        predecessor_period_id=p1.period_id,
        actor="operator",
        reason="approved new period post review",
        request_id="p2-req",
        revision=2,
    )
    assert p2.predecessor_period_id == p1.period_id
    assert p2.initial_equity == Decimal("400000")
    assert p2.initial_peak_equity == Decimal("400000")

    # Old period P1 remains immutable with its old peak and loss
    old_p1 = store.get_risk_period(p1.period_id)
    assert old_p1.initial_equity == Decimal("500000")
    assert old_p1.terminal_equity == Decimal("400000")
    assert old_p1.realized_loss == Decimal("100000")


# ---------------------------------------------------------------------------
# PM-08-AC13: Qualified defaults and atomic risk transfer on fills
# ---------------------------------------------------------------------------


def test_pm_08_13() -> None:
    """Enforce qualified defaults and verify pending risk transfers atomically on fills."""
    # Test default values
    policy = AllocationPolicy(policy_id="default-policy", version="1")
    assert policy.max_risk_per_trade == Decimal("4000")
    assert policy.max_global_risk == Decimal("10000")
    assert policy.max_cluster_risk == Decimal("8000")
    assert set(policy.cluster_pairs) == {"btc_idr", "eth_idr", "sol_idr"}
    assert policy.max_daily_loss == Decimal("15000")
    assert policy.max_pair_slots == 2
    assert policy.max_pair_exposure_fraction == Decimal("0.25")
    assert policy.max_total_exposure_fraction == Decimal("0.50")
    assert policy.absolute_drawdown_allowance == Decimal("100000")

    # Test atomic transfer of pending risk to position risk on fills
    manager = SharedAllocationManager(
        active_policy=policy, initial_equity=Decimal("100000"), start_time=NOW
    )
    state = PortfolioState(
        valuation_currency="IDR",
        cash_balance=Decimal("100000"),
        mark_prices={"btc_idr": Decimal("100000")},
        revision=1,
    )

    # Approve and reserve an order with 2,000 risk
    intent = _intent(pair="btc_idr", qty="0.2", price="100000", stop="90000")
    assessment, reserved_state = manager.assess_and_reserve(
        intent,
        state,
        evaluation_time=NOW,
        estimated_fee_rate=Decimal("0.003"),
        fee_precision=0,
        quantity_precision=4,
    )
    assert assessment.approved is True
    assert len(reserved_state.reservations) == 1
    pending_risk = reserved_state.reservations[0].reserved_risk
    assert pending_risk > 0

    # Fill arrives: full fill
    filled_state = manager.apply_fill(
        reserved_state,
        order_id=reserved_state.reservations[0].order_id,
        filled_qty=Decimal("0.2"),
        fill_price=Decimal("100000"),
        fee=Decimal("60"),
    )

    # Reservation removed from pending
    assert len(filled_state.reservations) == 0
    # Position created
    assert filled_state.positions_by_pair["btc_idr"].base_qty == Decimal("0.2")
    # Risk atomically transferred to position risk
    assert manager.get_position_risk("btc_idr") == pending_risk
    assert manager.get_total_used_risk(filled_state) == pending_risk
