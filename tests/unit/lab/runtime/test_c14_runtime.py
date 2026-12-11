"""C14 through the candidate runtime (handoffs H1/H2, 2026-12-10).

The runtime reads the anchored C14 daily table from `mtf_context["c14"]`; a replay (static
context) and a forward agent (`CausalContextHistory(with_c14=True)`) must take the same decisions.
"""

from __future__ import annotations

import math
from datetime import UTC, datetime, timedelta
from decimal import Decimal

from indodax_lab.backtest.costs import OrderSide
from indodax_lab.backtest.events import MarketBar
from indodax_lab.backtest.feature_replay import CONTEXT_COMPONENTS, STRATEGY_FEATURE_COLUMNS
from indodax_lab.runtime.live_context import CausalContextHistory, replay_context
from tests.unit.lab.runtime import test_context_strategies as harness

T0 = datetime(2021, 1, 1, tzinfo=UTC)  # the btc_idr C14 anchor
HOUR = timedelta(hours=1)


def _bars(days: int) -> list[MarketBar]:
    bars = []
    for i in range(days * 24):
        # A long rise, a drop, a rise: LONG, then FLAT, then LONG again.
        day = i / 24
        level = 1000 + 6 * day if day < 100 else (1600 - 15 * (day - 100) if day < 130 else
                                                  1150 + 8 * (day - 130))
        price = Decimal(str(round(level * (1 + 0.003 * math.sin(i / 5)), 4)))
        bars.append(MarketBar(
            pair="btc_idr", open_time=T0 + HOUR * i, close_time=T0 + HOUR * (i + 1), open=price,
            high=price * Decimal("1.004"), low=price * Decimal("0.996"), close=price,
            base_volume=Decimal("10"), quote_volume=Decimal("1000"),
        ))
    return bars


def test_c14_is_a_context_component_with_its_joined_columns() -> None:
    assert STRATEGY_FEATURE_COLUMNS["C14"] == ("atr_14", "c14_strength", "c14_target")
    assert "C14" in CONTEXT_COMPONENTS


def test_replay_and_forward_context_give_the_same_c14_decisions() -> None:
    bars = _bars(170)
    features = STRATEGY_FEATURE_COLUMNS["C14"]
    replay_runtime, plan = harness._runtime("C14", **replay_context(features, bars))
    history = CausalContextHistory(max_bars=24 * 30, with_c14=True)
    live_runtime, _ = harness._runtime("C14", context_provider=history.context)

    replay, live = [], []
    for bar in bars[: harness.WINDOW]:
        history.add(bar)
    for index in range(harness.WINDOW, len(bars)):
        history.add(bars[index])  # the forward agent has seen every bar up to this one
        if bars[index].close_time.hour:  # C14 acts at day closes (SELL may come any bar)
            continue
        replay += [(index, d.side) for d in harness._decide(replay_runtime, plan, bars, index)]
        live += [(index, d.side) for d in harness._decide(live_runtime, plan, bars, index)]
    assert replay == live
    sides = [side for _, side in replay]
    assert OrderSide.BUY in sides and OrderSide.SELL in sides
    # Entries only at a day close and never before 80 days of history are warm.
    first_buy = next(i for i, side in replay if side == OrderSide.BUY)
    assert bars[first_buy].close_time >= T0 + timedelta(days=81)


def test_no_c14_table_means_no_decision() -> None:
    bars = _bars(100)
    runtime, plan = harness._runtime("C14")  # no context at all
    assert all(
        harness._decide(runtime, plan, bars, i) == () for i in range(2000, len(bars), 24)
    )
