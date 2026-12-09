"""C13 regime trend hold: long in a bull regime, cash otherwise, a stop that never trails."""

from datetime import UTC, datetime, timedelta
from decimal import Decimal

import pandas as pd

from indodax_lab.backtest.costs import OrderSide
from indodax_lab.backtest.events import MarketBar
from indodax_lab.runtime.exits import ExitState, advance_exit_state, exit_decisions, open_position
from indodax_lab.strategies.base import create_decision_frame
from indodax_lab.strategies.c13 import c13_decide, load_c13_specification
from indodax_lab.strategies.store import RUNNABLE_COMPONENTS

AS_OF = datetime(2024, 6, 1, 12, 0, tzinfo=UTC)


def _frame(regime, *, decision_ts=AS_OF, close=100.0):
    row = {
        "pair": "btc_idr", "decision_ts": decision_ts, "row_ready_at": decision_ts,
        "close": close, "high": close, "low": close, "base_volume": 1.0, "atr_14": 1.0,
        "bb_z": 0.0, "bb_width": 0.05, "rsi_14": 50.0, "adx_14": 0.3, "di_spread_14": 0.1,
        "regime": regime, "eligible": True, "missing_feature_count": 0, "reason_codes": (),
    }
    df = pd.DataFrame([row])
    for column in ("decision_ts", "row_ready_at"):
        df[column] = pd.to_datetime(df[column], utc=True)
    return create_decision_frame(df, as_of=AS_OF)


def test_bull_buys_with_a_fixed_disaster_stop():
    [intent] = c13_decide(_frame("bull"), load_c13_specification())
    assert intent.side == OrderSide.BUY
    assert intent.stop_loss == Decimal(str(100.0 * (1 - 0.15)))
    assert intent.strategy_id == "C13"


def test_a_known_non_bull_regime_asks_to_sell_everything():
    for regime in ("sideways", "downtrend", "strong_downtrend"):
        [intent] = c13_decide(_frame(regime), load_c13_specification())
        assert intent.side == OrderSide.SELL
        assert intent.stop_loss is None


def test_unknown_missing_or_old_regime_does_nothing():
    spec = load_c13_specification()
    assert c13_decide(_frame("unknown"), spec) == []
    assert c13_decide(_frame(None), spec) == []
    assert c13_decide(_frame("bull", decision_ts=AS_OF - timedelta(hours=1)), spec) == []


def test_the_c13_stop_stays_put_while_other_strategies_still_trail():
    bar = MarketBar(pair="btc_idr", open_time=AS_OF, close_time=AS_OF + timedelta(hours=1),
                    open=Decimal("100"), high=Decimal("130"), low=Decimal("99"),
                    close=Decimal("129"), base_volume=Decimal("1"), quote_volume=Decimal("0"))
    for strategy_id, expected_stop in (("BTC-C13", Decimal("85")), ("C02", Decimal("110"))):
        state = open_position(ExitState(), pair="btc_idr", strategy_id=strategy_id,
                              entry_price=Decimal("100"), entry_atr=Decimal("10"),
                              stop_loss=Decimal("85"), qty=Decimal("0.1"))
        for _ in range(20):  # past the 14-bar breakeven too
            bar = bar.model_copy(update={"close_time": bar.close_time + timedelta(hours=1)})
            state = advance_exit_state(state, bar)
        position = state.for_pair("btc_idr")
        assert position.stop_loss == expected_stop, strategy_id
        assert position.bars_held == 20


def test_c13_is_runnable_and_reads_the_regime_rows():
    from indodax_lab.evaluation.plan_compiler import FEATURES_BY_COMPONENT

    assert "C13" in RUNNABLE_COMPONENTS
    assert "regime" in FEATURES_BY_COMPONENT["C13"]
    assert exit_decisions(ExitState(), MarketBar(
        pair="btc_idr", open_time=AS_OF, close_time=AS_OF + timedelta(hours=1), open=Decimal("1"),
        high=Decimal("1"), low=Decimal("1"), close=Decimal("1"), base_volume=Decimal("1"),
        quote_volume=Decimal("0"))) == ()
