"""E1 context features for S03 / S06 / C08 (owner decision 2026-10-07).

- S03 pump flag: 1-bar return > 3 x ATR% with volume z > 4, or 24 h log return > 0.25;
  a flagged bar and the 24 bars after it are blocked; warmup is unknown (None), never False.
- S06: listing age from the first candle we hold (conservative lower bound); 24 h history
  completeness from real timestamps.
- C08 1.1.0: closed daily and 4h EMA20/EMA50 context, available only at the bucket close.
"""

from __future__ import annotations

import math
from datetime import UTC, datetime, timedelta
from decimal import Decimal

import numpy as np
import pandas as pd

from indodax_lab.backtest.events import MarketBar
from indodax_lab.backtest.feature_replay import build_strategy_feature_rows
from indodax_lab.runtime.context_features import (
    aggregate_intraday_bars,
    build_mtf_context,
    first_seen_by_pair,
)

PAIR = "btc_idr"
T0 = datetime(2024, 1, 1, tzinfo=UTC)
HOUR = timedelta(hours=1)


def _bar(i: int, close: float, *, volume: float = 10.0, spread: float = 0.004, pair: str = PAIR):
    c = Decimal(repr(round(close, 4)))
    return MarketBar(
        pair=pair,
        open_time=T0 + HOUR * i,
        close_time=T0 + HOUR * (i + 1),
        open=c,
        high=c * Decimal(repr(1 + spread)),
        low=c * Decimal(repr(1 - spread)),
        close=c,
        base_volume=Decimal(repr(round(volume, 4))),
        quote_volume=Decimal("1000"),
    )


def _quiet(n: int, seed: int = 1) -> list[MarketBar]:
    rng = np.random.default_rng(seed)
    close, bars = 1000.0, []
    for i in range(n):
        close *= float(np.exp(rng.normal(0.0002, 0.002)))
        bars.append(_bar(i, close, volume=10.0 * float(rng.uniform(0.7, 1.3))))
    return bars


S03_FEATURES = ("volume_z_20_1h", "log_ret_24_1h", "atr_pct_14_1h", "pump_manipulation_flag")
S06_FEATURES = (
    "log_ret_24_1h",
    "atr_pct_14_1h",
    "bar_completeness_24_1h",
    "log_listing_age_days",
)


# -- S03 ----------------------------------------------------------------------------------


def test_pump_flag_is_unknown_during_warmup_never_false() -> None:
    frame = build_strategy_feature_rows(_quiet(30), S03_FEATURES)
    assert all(v is None for v in frame["pump_manipulation_flag"])
    assert not frame["eligible"].any()


def test_quiet_market_is_known_not_flagged() -> None:
    frame = build_strategy_feature_rows(_quiet(60), S03_FEATURES)
    last = frame.iloc[-1]
    assert last["pump_manipulation_flag"] is False
    assert bool(last["eligible"])


def test_spike_flags_the_bar_and_the_next_24_bars_only() -> None:
    bars = _quiet(100)
    spike = 60
    bars[spike] = _bar(spike, float(bars[spike - 1].close) * 1.08, volume=400.0)
    for i in range(spike + 1, 100):
        bars[i] = _bar(i, float(bars[i - 1].close) * 1.0002, volume=10.0)
    frame = build_strategy_feature_rows(bars, S03_FEATURES)
    flags = list(frame["pump_manipulation_flag"])
    assert flags[spike] is True
    assert all(flags[i] is True for i in range(spike, spike + 25))
    assert flags[spike + 25] is not True  # cooldown over (24 bars after the flagged bar)
    assert flags[spike - 1] is False


def test_log_return_24h_spike_flags_without_volume() -> None:
    bars = _quiet(100)
    base = float(bars[59].close)
    for i in range(60, 100):
        bars[i] = _bar(i, base * (1 + 0.012 * (i - 59)), volume=10.0)  # +30% over 24 bars
    frame = build_strategy_feature_rows(bars, S03_FEATURES)
    assert frame["pump_manipulation_flag"].iloc[-1] is True


# -- S06 ----------------------------------------------------------------------------------


def test_listing_age_uses_first_candle_and_is_unknown_without_it() -> None:
    bars = _quiet(80)
    first = T0 - timedelta(days=200)
    frame = build_strategy_feature_rows(bars, S06_FEATURES, listing_first_seen=first)
    expected = math.log1p((bars[-1].close_time - first).total_seconds() / 86400)
    assert math.isclose(frame["log_listing_age_days"].iloc[-1], expected, rel_tol=1e-12)
    unknown = build_strategy_feature_rows(bars, S06_FEATURES)
    assert unknown["log_listing_age_days"].isna().all()
    assert not unknown["eligible"].any()


def test_completeness_counts_real_hourly_slots() -> None:
    bars = [b for i, b in enumerate(_quiet(100)) if i not in (60, 61)]
    frame = build_strategy_feature_rows(
        bars, S06_FEATURES, listing_first_seen=T0 - timedelta(days=300)
    )
    by_close = frame.set_index("decision_ts")["bar_completeness_24_1h"]
    assert math.isclose(by_close[T0 + HOUR * 71], 22 / 24)  # window holds both holes
    assert math.isclose(by_close[T0 + HOUR * 100], 1.0)  # holes have aged out


# -- C08 context ----------------------------------------------------------------------------


def _hourly_days(days: int, *, pair: str = PAIR) -> list[MarketBar]:
    return [_bar(i, 1000.0 + i * 0.5, pair=pair) for i in range(days * 24)]


def test_aggregate_4h_buckets_require_four_contiguous_bars() -> None:
    bars = [b for i, b in enumerate(_hourly_days(2)) if i != 5]
    four = aggregate_intraday_bars(bars, hours=4)
    starts = [b.open_time for b in four]
    assert T0 + timedelta(hours=4) not in starts  # bucket 4..8 lost the bar at hour 5
    assert T0 in starts and T0 + timedelta(hours=8) in starts
    assert all(b.close_time - b.open_time == timedelta(hours=4) for b in four)


def test_mtf_context_rows_are_closed_and_ready_at_bucket_close() -> None:
    ctx = build_mtf_context(_hourly_days(70))
    daily, four = ctx[PAIR]["daily"], ctx[PAIR]["four_hour"]
    assert len(daily) == 70
    assert (daily["row_ready_at"] >= daily["decision_ts"]).all()
    assert daily["closed"].all() and four["closed"].all()
    assert daily["ema_slow"].iloc[:49].isna().all()
    assert daily["ema_slow"].iloc[49:].notna().all()  # EMA50 needs 50 closed days
    assert math.isclose(daily["close"].iloc[0], 1000.0 + 23 * 0.5)


def test_c08_columns_join_only_context_ready_at_the_signal_time() -> None:
    bars = _hourly_days(70)
    ctx = build_mtf_context(bars)[PAIR]
    features = (
        "atr_14",
        "lower_prev_20_high",
        "daily_close",
        "daily_ema_fast",
        "daily_ema_slow",
        "four_hour_close",
        "four_hour_ema_fast",
        "four_hour_ema_slow",
    )
    frame = build_strategy_feature_rows(bars[-200:], features, mtf_context=ctx)
    for _, row in frame.iterrows():
        for prefix in ("daily", "four_hour"):
            ready = row[f"{prefix}_row_ready_at"]
            if pd.notna(ready):
                assert ready <= row["decision_ts"]
                assert row[f"{prefix}_decision_ts"] <= row["decision_ts"]
                assert bool(row[f"{prefix}_closed"]) is True
    last = frame.iloc[-1]
    assert bool(last["eligible"])
    # the hourly bar closing exactly at a day boundary may use that day's close
    midnight = frame[frame["decision_ts"] == T0 + timedelta(days=69)]
    assert midnight["daily_decision_ts"].iloc[0] == T0 + timedelta(days=69)
    inside = frame[frame["decision_ts"] == T0 + timedelta(days=69, hours=5)]
    assert inside["daily_decision_ts"].iloc[0] == T0 + timedelta(days=69)


def test_lower_prev_20_high_excludes_the_current_bar() -> None:
    bars = _quiet(40)
    frame = build_strategy_feature_rows(bars, ("atr_14", "lower_prev_20_high"))
    highs = [float(b.high) for b in bars]
    assert math.isclose(frame["lower_prev_20_high"].iloc[30], max(highs[10:30]))
    assert math.isnan(frame["lower_prev_20_high"].iloc[19])


def test_first_seen_by_pair_is_the_earliest_open() -> None:
    bars = _quiet(5) + [_bar(0, 5.0, pair="eth_idr")]
    seen = first_seen_by_pair(bars)
    assert seen == {PAIR: T0, "eth_idr": T0}
