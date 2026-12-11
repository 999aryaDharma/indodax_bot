"""Research entry gates remove entries only; unknown inputs block with a named reason."""

import math
from datetime import UTC, datetime
from decimal import Decimal

import pytest

from indodax_lab.backtest.costs import OrderSide
from indodax_lab.contracts.decision import SignalIntent
from indodax_lab.pipelines.entry_gates import (
    ALLOW,
    GateVerdict,
    cost_gate,
    crowding_gate,
    idr_premium,
    idr_premium_gate,
    trailing_quantile,
    veto_entries,
)
from indodax_lab.pipelines.vol_target import (
    realized_annual_vol,
    rebalanced_weight,
    vol_target_weight,
)

TS = datetime(2024, 6, 1, tzinfo=UTC)
HISTORY = [i / 1000 for i in range(100)]  # p90 = 0.0891


def _intent(pair, side):
    return SignalIntent(intent_id=f"{pair}-{side.value}", decision_ts=TS, pair=pair, side=side,
                        desired_qty=Decimal("1"), limit_price=Decimal("100"), strategy_id="C14")


def test_trailing_quantile_needs_enough_known_history():
    assert trailing_quantile(HISTORY, 0.9, 90) == pytest.approx(0.0891)
    assert trailing_quantile([*HISTORY[:50], None, math.nan], 0.9, 90) is None


def test_cost_gate_needs_twice_the_round_trip():
    assert cost_gate(0.02, 0.00632) == ALLOW
    assert cost_gate(0.012, 0.00632).reason == "EXPECTED_MOVE_BELOW_COST_MULTIPLE"
    assert cost_gate(None, 0.00632).reason == "COST_GATE_UNAVAILABLE"


def test_idr_premium_gate_blocks_above_p90_and_when_unknown():
    assert idr_premium(16_500.0, 1.0, 16_000.0) == pytest.approx(0.03125)
    assert idr_premium(16_500.0, 1.0, None) is None
    assert idr_premium_gate(0.05, HISTORY) == ALLOW
    assert idr_premium_gate(0.095, HISTORY).reason == "IDR_PREMIUM_ABOVE_P90"
    assert idr_premium_gate(None, HISTORY).reason == "IDR_PREMIUM_UNAVAILABLE"
    assert idr_premium_gate(0.01, HISTORY[:10]).reason == "IDR_PREMIUM_HISTORY_UNAVAILABLE"


def test_crowding_gate_blocks_greed_top_decile_funding_and_unknowns():
    assert crowding_gate(50, 0.05, HISTORY) == ALLOW
    assert crowding_gate(80, 0.05, HISTORY).reason == "FEAR_GREED_EXTREME"
    assert crowding_gate(50, 0.095, HISTORY).reason == "FUNDING_TOP_DECILE"
    assert crowding_gate(None, 0.05, HISTORY).reason == "FEAR_GREED_UNAVAILABLE"
    assert crowding_gate(50, math.nan, HISTORY).reason == "FUNDING_UNAVAILABLE"


def test_veto_removes_buys_only_and_a_missing_verdict_blocks():
    intents = [_intent("btc_idr", OrderSide.BUY), _intent("eth_idr", OrderSide.SELL),
               _intent("sol_idr", OrderSide.BUY), _intent("eth_idr", OrderSide.BUY)]
    verdicts = {"btc_idr": GateVerdict(False, "IDR_PREMIUM_ABOVE_P90"),
                "eth_idr": GateVerdict(False, "FEAR_GREED_EXTREME"), "sol_idr": ALLOW}
    kept, removed = veto_entries(intents, verdicts)
    assert [(i.pair, i.side) for i in kept] == [
        ("eth_idr", OrderSide.SELL), ("sol_idr", OrderSide.BUY),
    ]
    assert set(removed.values()) == {"IDR_PREMIUM_ABOVE_P90", "FEAR_GREED_EXTREME"}
    kept, removed = veto_entries([_intent("btc_idr", OrderSide.BUY)], {})
    assert kept == [] and list(removed.values()) == ["GATE_VERDICT_MISSING"]


def test_vol_target_weight_caps_at_one_and_is_unknown_in_warmup():
    calm = [0.01, -0.01] * 15  # daily vol 1% -> ~19% a year
    wild = [0.05, -0.05] * 15  # ~96% a year
    assert realized_annual_vol(calm, window=30) == pytest.approx(0.01 * math.sqrt(365))
    assert vol_target_weight(calm, target_annual_vol=0.5) == 1.0
    assert vol_target_weight(wild, target_annual_vol=0.5) == pytest.approx(
        0.5 / (0.05 * math.sqrt(365)))
    assert vol_target_weight(calm[:10], target_annual_vol=0.5) is None
    assert vol_target_weight([*calm[:29], None], target_annual_vol=0.5) is None


def test_rebalance_only_beyond_the_band():
    assert rebalanced_weight(0.5, 0.58) == 0.5
    assert rebalanced_weight(0.5, 0.61) == 0.61
    assert rebalanced_weight(0.0, 0.4) == 0.4 and rebalanced_weight(0.4, 0.0) == 0.0
