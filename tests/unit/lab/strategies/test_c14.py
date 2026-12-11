"""C14 daily trend ensemble: Donchian 10/20/40/80 on complete UTC days, hysteresis, min hold."""

import math
from datetime import UTC, datetime, timedelta
from decimal import Decimal

import pandas as pd
import pytest

from indodax_lab.backtest.costs import OrderSide
from indodax_lab.backtest.events import MarketBar
from indodax_lab.runtime.context_features import build_c14_context
from indodax_lab.strategies.base import StrategySpecification, create_decision_frame
from indodax_lab.strategies.c14 import (
    C14_ROW_COLUMNS,
    c14_decide,
    daily_trend_table,
    donchian_states,
    join_c14_context,
    load_c14_specification,
)
from indodax_lab.strategies.registry import builtin_strategy_implementation
from indodax_lab.strategies.store import RUNNABLE_COMPONENTS, _C14Parameters
from indodax_lab.strategies.turnover import hysteresis_with_min_hold

AS_OF = datetime(2024, 6, 1, 12, 0, tzinfo=UTC)


def _daily(closes, start="2024-01-01"):
    idx = pd.date_range(start, periods=len(closes), freq="1D", tz="UTC")
    c = pd.Series(closes, index=idx, dtype="float64")
    return pd.DataFrame({"high": c, "low": c, "close": c})


def _frame(target, *, day_age=timedelta(0), decision_ts=AS_OF, close=100.0):
    row = {
        "pair": "btc_idr", "decision_ts": decision_ts, "row_ready_at": decision_ts,
        "close": close, "high": close, "low": close, "base_volume": 1.0, "atr_14": 1.0,
        "c14_strength": 1.0, "c14_target": target, "c14_decision_ts": AS_OF - day_age,
        "eligible": True,
    }
    df = pd.DataFrame([row])
    for column in ("decision_ts", "row_ready_at"):
        df[column] = pd.to_datetime(df[column], utc=True)
    return create_decision_frame(df, as_of=AS_OF)


def test_hysteresis_holds_in_the_band_and_respects_the_minimum_hold():
    s = [0.0, 0.5, 0.25, 0.25, 0.25, 0.4, 0.75, 0.3, 0.0]
    #       enter  held1 held2 held3->exit  band  enter held1 held2 (min hold blocks the exit)
    assert hysteresis_with_min_hold(s, enter=0.5, exit=0.25, min_hold=3) == [
        0.0, 1.0, 1.0, 1.0, 0.0, 0.0, 1.0, 1.0, 1.0,
    ]
    out = hysteresis_with_min_hold([0.75, math.nan, 0.0], enter=0.5, exit=0.25, min_hold=0)
    assert out[0] == 1.0 and math.isnan(out[1]) and out[2] == 0.0
    with pytest.raises(ValueError, match="TURNOVER_THRESHOLDS_INVALID"):
        hysteresis_with_min_hold([0.5], enter=0.25, exit=0.5, min_hold=0)


def test_donchian_state_enters_above_the_channel_and_leaves_below_its_midpoint():
    # 3-day lookback: day 3 breaks above 12, stays above the midpoint, then falls below it.
    states = donchian_states(_daily([10, 12, 11, 13, 12, 10.9, 12.5]), (3,))["state_3"].tolist()
    assert math.isnan(states[0]) and math.isnan(states[2])
    # day3: prev high 12 -> 13 > 12 LONG; day4 12 vs mid (11+13)/2=12 -> keeps; day5 10.9 < 12 FLAT
    assert states[3:] == [1.0, 1.0, 0.0, 0.0]


def test_a_missing_day_restarts_the_channels_instead_of_bridging_the_hole():
    daily = _daily(list(range(1, 11)))
    daily = daily.drop(daily.index[5])
    states = donchian_states(daily, (3,))["state_3"].tolist()
    assert states[3:5] == [1.0, 1.0]
    assert all(math.isnan(v) for v in states[5:8])  # three days of warmup after the hole
    assert states[8] == 1.0


def test_strength_is_unknown_until_the_longest_lookback_is_warm():
    table = daily_trend_table(_daily([float(i) for i in range(1, 120)]))
    assert table["strength"].iloc[:80].isna().all()
    assert table["strength"].iloc[80] == 1.0 and table["target"].iloc[80] == 1.0


def test_long_buys_with_a_fixed_disaster_stop_and_flat_sells():
    spec = load_c14_specification()
    [buy] = c14_decide(_frame(1.0), spec)
    assert buy.side == OrderSide.BUY and buy.strategy_id == "C14"
    assert buy.stop_loss == Decimal(str(100.0 * (1 - 0.15)))
    [sell] = c14_decide(_frame(0.0), spec)
    assert sell.side == OrderSide.SELL and sell.stop_loss is None


def test_buys_only_on_the_day_close_bar_but_sells_on_any_bar():
    # Within the day after the close (e.g. right after a stop-out) a LONG day asks for nothing:
    # the re-entry waits for the next day close that is still LONG.
    spec = load_c14_specification()
    for hours in (1, 12, 23):
        assert c14_decide(_frame(1.0, day_age=timedelta(hours=hours)), spec) == []
        [sell] = c14_decide(_frame(0.0, day_age=timedelta(hours=hours)), spec)
        assert sell.side == OrderSide.SELL


def test_unknown_stale_or_older_rows_and_other_parameters_abstain():
    spec = load_c14_specification()
    assert c14_decide(_frame(math.nan), spec) == []
    assert c14_decide(_frame(1.0, day_age=timedelta(hours=37)), spec) == []
    assert c14_decide(_frame(1.0, decision_ts=AS_OF - timedelta(hours=1)), spec) == []
    tuned = StrategySpecification(**{
        **spec.model_dump(), "parameters": {**spec.parameters, "lookback_days": [20, 55]},
    })
    assert c14_decide(_frame(1.0), tuned) == []
    as_tuple = StrategySpecification(**{
        **spec.model_dump(), "parameters": {**spec.parameters, "lookback_days": (10, 20, 40, 80)},
    })
    assert len(c14_decide(_frame(1.0), as_tuple)) == 1


def _hourly_bars(daily_closes, start=datetime(2024, 1, 1, tzinfo=UTC)):
    bars = []
    for day, close in enumerate(daily_closes):
        for hour in range(24):
            ot = start + timedelta(days=day, hours=hour)
            px = Decimal(str(close))
            bars.append(MarketBar(pair="btc_idr", open_time=ot, close_time=ot + timedelta(hours=1),
                                  open=px, high=px, low=px, close=px, base_volume=Decimal("1"),
                                  quote_volume=Decimal("0")))
    return bars


def test_context_uses_complete_days_only_and_is_ready_at_the_day_close():
    bars = _hourly_bars([float(i) for i in range(1, 90)])
    partial = bars[:-5]  # the last day lacks five hours: it must not exist yet
    table = build_c14_context(partial)["btc_idr"]
    assert len(table) == 88
    assert (table["row_ready_at"] >= table["decision_ts"]).all()
    assert table["decision_ts"].iloc[-1] == pd.Timestamp("2024-03-29", tz="UTC")
    full = build_c14_context(bars)["btc_idr"]
    assert full["target"].iloc[80] == 1.0 and full["strength"].iloc[:80].isna().all()


def test_context_is_causal_appending_later_days_never_changes_an_earlier_row():
    closes = [100 + 10 * math.sin(i / 7) + i * 0.3 for i in range(130)]
    short = build_c14_context(_hourly_bars(closes[:100]))["btc_idr"]
    long = build_c14_context(_hourly_bars(closes))["btc_idr"]
    pd.testing.assert_frame_equal(short, long.iloc[:100].reset_index(drop=True))


def test_builder_join_and_decide_agree_on_the_column_names():
    bars = _hourly_bars([float(i) for i in range(1, 90)])
    table = build_c14_context(bars)["btc_idr"]
    rows = pd.DataFrame({
        "pair": "btc_idr", "decision_ts": [b.close_time for b in bars],
        "row_ready_at": [b.close_time for b in bars], "close": [float(b.close) for b in bars],
        "eligible": True,
    })
    for column in ("decision_ts", "row_ready_at"):
        rows[column] = pd.to_datetime(rows[column], utc=True)
    joined = join_c14_context(rows, table)
    assert set(C14_ROW_COLUMNS.values()) <= set(joined.columns)
    day_close = pd.Timestamp("2024-03-22", tz="UTC")  # day 81 (index 80) closes: first LONG
    at_close = joined[joined["decision_ts"] == day_close].iloc[0]
    assert at_close["c14_target"] == 1.0 and at_close["c14_decision_ts"] == day_close
    hour_before = joined[joined["decision_ts"] == day_close - timedelta(hours=1)].iloc[0]
    assert pd.isna(hour_before["c14_target"])  # still warming up an hour earlier: no lookahead
    spec = load_c14_specification()
    [buy] = c14_decide(create_decision_frame(
        joined[joined["decision_ts"] <= day_close], as_of=day_close.to_pydatetime()), spec)
    assert buy.side == OrderSide.BUY
    assert c14_decide(create_decision_frame(
        joined[joined["decision_ts"] <= day_close + timedelta(hours=1)],
        as_of=(day_close + timedelta(hours=1)).to_pydatetime()), spec) == []


def test_c14_is_built_but_not_runnable_until_the_runtime_is_wired():
    assert "C14" not in RUNNABLE_COMPONENTS
    assert builtin_strategy_implementation("BTC-C14").decide_fn is c14_decide
    params = _C14Parameters.model_validate(load_c14_specification().parameters)
    assert params.lookback_days == (10, 20, 40, 80) and params.disaster_stop_pct == 0.15
    with pytest.raises(ValueError):
        _C14Parameters.model_validate({**load_c14_specification().parameters,
                                       "disaster_stop_pct": 0.2})


def test_every_runnable_component_has_runtime_feature_columns():
    from indodax_lab.backtest.feature_replay import STRATEGY_FEATURE_COLUMNS
    from indodax_lab.evaluation.plan_compiler import FEATURES_BY_COMPONENT

    missing = sorted(c for c in RUNNABLE_COMPONENTS if c not in FEATURES_BY_COMPONENT)
    assert missing == []
    assert set(STRATEGY_FEATURE_COLUMNS) <= set(FEATURES_BY_COMPONENT)
