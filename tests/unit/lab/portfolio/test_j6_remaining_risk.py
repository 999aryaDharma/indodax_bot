"""J6-1 remaining risk at stop (Risk Policy v1.1, owner-delegated 2026-10-05).

TDD for Task 3.5 slice-2: remaining position risk = stop-distance loss
+ 0.3% cost allowance on notional + 0.5% slippage allowance on notional.
Trailing stops recompute from the CURRENT stop each evaluation via a pure
function (stop modeled, not worst-case gap/outage).
"""

from __future__ import annotations

from datetime import UTC, datetime
from decimal import Decimal

from indodax_lab.backtest.costs import OrderSide
from indodax_lab.contracts.decision import SignalIntent
from indodax_lab.portfolio.allocation import (
    COST_ALLOWANCE_RATE,
    SLIPPAGE_ALLOWANCE_RATE,
    AllocationPolicy,
    SharedAllocationManager,
    recompute_trailing_risk,
    remaining_risk_per_unit,
)
from indodax_lab.portfolio.constructor import PortfolioState

NOW = datetime(2025, 1, 1, 12, 0, 0, tzinfo=UTC)


def _policy(**overrides: object) -> AllocationPolicy:
    params: dict[str, object] = {
        "policy_id": "test-j6-1",
        "version": "1",
        "max_risk_per_trade": Decimal("4000"),
        "max_global_risk": Decimal("100000"),
        "max_cluster_risk": Decimal("80000"),
        "cluster_pairs": ("btc_idr", "eth_idr", "sol_idr"),
        "max_daily_loss": Decimal("15000"),
        "max_pair_slots": 2,
        "max_pair_exposure_fraction": Decimal("0.80"),
        "max_total_exposure_fraction": Decimal("1.0"),
        "absolute_drawdown_allowance": Decimal("100000"),
        "min_order_notional": Decimal("10000"),
        "is_qualified": True,
        "cash_flow_rule_reviewed": True,
    }
    params.update(overrides)
    return AllocationPolicy(**params)


def test_allowance_rates_match_j6_resolution() -> None:
    """J6-1 (P): 0.3% cost + 0.5% slippage allowance on notional."""
    assert COST_ALLOWANCE_RATE == Decimal("0.003")
    assert SLIPPAGE_ALLOWANCE_RATE == Decimal("0.005")


def test_remaining_risk_per_unit_formula() -> None:
    """risk/unit = (entry - stop) + 0.003*entry + 0.005*entry."""
    got = remaining_risk_per_unit(Decimal("100000"), Decimal("90000"))
    assert got == Decimal("10800")  # 10000 + 300 + 500


def test_trailing_risk_recomputes_from_current_stop() -> None:
    """Trailing stop narrows: risk recomputed from the CURRENT stop each bar."""
    before = recompute_trailing_risk(Decimal("100000"), Decimal("90000"))
    after = recompute_trailing_risk(Decimal("100000"), Decimal("95000"))
    assert before == Decimal("10800")
    assert after == Decimal("5800")  # 5000 + 300 + 500
    # Pure function: same inputs always give the same output.
    assert recompute_trailing_risk(Decimal("100000"), Decimal("95000")) == after


def test_remaining_risk_floor_is_allowance_when_stop_reaches_entry() -> None:
    """J6-1 v1.2: a trailing stop at/above entry never yields negative risk."""
    floor = (COST_ALLOWANCE_RATE + SLIPPAGE_ALLOWANCE_RATE) * Decimal("100000")
    assert floor == Decimal("800")
    assert remaining_risk_per_unit(Decimal("100000"), Decimal("100000")) == floor
    assert remaining_risk_per_unit(Decimal("100000"), Decimal("110000")) == floor
    assert recompute_trailing_risk(Decimal("100000"), Decimal("125000")) == floor


def test_assess_intent_sizes_by_j6_remaining_risk() -> None:
    """BUY sizing caps quantity by the J6-1 formula, not the old fee model.

    risk/unit = 10800; max_risk_per_trade = 2160 -> max qty 0.2 exactly.
    The old fee model (10570/unit) would approve 0.2043.
    """
    policy = _policy(max_risk_per_trade=Decimal("2160"))
    manager = SharedAllocationManager(
        active_policy=policy, initial_equity=Decimal("10000000"), start_time=NOW
    )
    state = PortfolioState(
        valuation_currency="IDR",
        cash_balance=Decimal("10000000"),
        mark_prices={"btc_idr": Decimal("100000")},
        revision=1,
    )
    intent = SignalIntent(
        intent_id="j6-1-sizing",
        decision_ts=NOW,
        pair="btc_idr",
        side=OrderSide.BUY,
        desired_qty=Decimal("1.0"),
        limit_price=Decimal("100000"),
        stop_loss=Decimal("90000"),
        strategy_id="agent-c07",
    )
    res = manager.assess_intent(
        intent,
        state,
        evaluation_time=NOW,
        estimated_fee_rate=Decimal("0.003"),
        fee_precision=2,
        quantity_precision=4,
    )
    assert res.approved is True
    assert res.approved_qty == Decimal("0.2")
    assert res.approved_notional == Decimal("20000")
    # reserved_risk = stop-distance loss + cost + slippage allowances.
    assert res.reserved_risk == Decimal("2160")  # 2000 + 60 + 100
    assert res.reserved_fee == Decimal("60")  # venue fee estimate unchanged
