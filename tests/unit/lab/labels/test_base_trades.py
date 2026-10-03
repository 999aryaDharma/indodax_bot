"""M05 learns from what C02's own entries did: the signal is C02's rule, the outcome is explicit."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from decimal import Decimal

import numpy as np
import pandas as pd

from indodax_lab.backtest.events import MarketBar
from indodax_lab.backtest.feature_replay import build_c02_feature_rows
from indodax_lab.labels.base_trades import (
    RUNTIME_TA_BARS,
    c02_meta_samples,
    c02_signal_mask,
    c02_windowed_signals,
)
from indodax_lab.strategies.base import create_decision_frame
from indodax_lab.strategies.c02 import c02_decide, load_c02_specification

START = datetime(2024, 1, 1, tzinfo=UTC)
HOUR = timedelta(hours=1)


def _bars(length: int, seed: int = 4) -> pd.DataFrame:
    rng = np.random.default_rng(seed)
    close = 1000 * np.exp(np.cumsum(rng.normal(0.0004, 0.01, length)))
    open_ = np.concatenate([[close[0]], close[:-1]])
    high = np.maximum(open_, close) * (1 + rng.uniform(0, 0.004, length))
    low = np.minimum(open_, close) * (1 - rng.uniform(0, 0.004, length))
    opens = [START + HOUR * i for i in range(length)]
    return pd.DataFrame(
        {
            "open_time": opens,
            "close_time": [t + HOUR for t in opens],
            "open": open_, "high": high, "low": low, "close": close,
            "base_volume": np.full(length, 10.0),
        }
    )


def _market_bars(frame: pd.DataFrame) -> list[MarketBar]:
    return [
        MarketBar(
            pair="btc_idr", open_time=r.open_time, close_time=r.close_time,
            open=Decimal(repr(r.open)), high=Decimal(repr(r.high)), low=Decimal(repr(r.low)),
            close=Decimal(repr(r.close)), base_volume=Decimal("10"), quote_volume=Decimal("1000"),
        )
        for r in frame.itertuples()
    ]


def test_the_signals_equal_c02_decide_on_the_runtime_window_for_every_bar() -> None:
    """The population M05 learns is the one the runtime will veto: same rolling window, same rule."""
    frame = _bars(500)
    bars = _market_bars(frame)
    spec = load_c02_specification()
    mult = float(spec.parameters.get("atr_multiplier", 1.5))
    signals, _atr = c02_windowed_signals(frame, atr_multiplier=mult)
    direct = []
    for i in range(len(bars)):
        window = bars[max(0, i + 1 - RUNTIME_TA_BARS) : i + 1]
        rows = build_c02_feature_rows(window)
        direct.append(bool(c02_decide(create_decision_frame(rows, bars[i].close_time), spec)))
    assert signals.tolist() == direct
    assert signals.sum() >= 5, "the series must actually trigger entries"


def test_full_history_indicators_would_have_produced_a_different_population() -> None:
    """Guards the reason for the window: a seed-weight difference moves the signal bars."""
    frame = _bars(1500, seed=9)
    mult = float(load_c02_specification().parameters.get("atr_multiplier", 1.5))
    windowed, _ = c02_windowed_signals(frame, atr_multiplier=mult)
    rows = build_c02_feature_rows(_market_bars(frame))
    full = c02_signal_mask(
        frame["close"].to_numpy(), frame["low"].to_numpy(),
        rows["ema_fast"].to_numpy(dtype=float), rows["ema_slow"].to_numpy(dtype=float),
        rows["atr_14"].to_numpy(dtype=float), mult,
    )
    assert (windowed[200:] != full[200:]).any()


def _features(frame: pd.DataFrame) -> pd.DataFrame:
    out = pd.DataFrame({"decision_ts": frame["close_time"], "f_a": np.arange(len(frame), dtype=float)})
    return out


def test_outcomes_use_the_stop_the_gap_and_the_horizon_and_net_of_cost() -> None:
    frame = _bars(500)
    mult = float(load_c02_specification().parameters.get("atr_multiplier", 1.5))
    samples = c02_meta_samples(
        frame, _features(frame), ["f_a"], atr_multiplier=mult, horizon=24, round_trip_cost=0.005
    )
    assert samples
    by_exit = {s.trade_id: s for s in samples}
    for s in samples:
        assert s.entry_time < s.exit_time <= s.entry_time + HOUR * 24
        assert s.label == (1 if s.realized_return > 0 else 0)
        # a stop can lose at most the stop distance plus a gap; never more than a few percent here
        assert s.realized_return > -0.2
        assert s.features["f_a"] == float(frame.index[frame["close_time"] == s.entry_time][0])
    assert len(by_exit) == len(samples)


def test_trades_never_overlap_and_the_unobservable_tail_is_dropped() -> None:
    frame = _bars(500)
    samples = c02_meta_samples(
        frame, _features(frame), ["f_a"], atr_multiplier=1.5, horizon=24, round_trip_cost=0.0
    )
    for earlier, later in zip(samples, samples[1:], strict=False):
        assert later.entry_time >= earlier.exit_time  # opens only after the earlier one closed
    assert all(s.exit_time <= frame["close_time"].iloc[-1] for s in samples)


def test_an_explicit_stop_gap_exits_at_the_open() -> None:
    frame = _bars(120)
    mult = 1.5
    base = c02_meta_samples(frame, _features(frame), ["f_a"], atr_multiplier=mult, horizon=24, round_trip_cost=0.0)
    assert base
    first = base[0]
    entry_index = int(frame.index[frame["close_time"] == first.entry_time][0])
    crashed = frame.copy()
    # the bar after entry gaps far below any stop: the trade must exit at that bar's open
    crashed.loc[entry_index + 1, ["open", "high", "low", "close"]] = [100.0, 101.0, 99.0, 100.0]
    again = c02_meta_samples(crashed, _features(crashed), ["f_a"], atr_multiplier=mult, horizon=24, round_trip_cost=0.0)
    hit = next(s for s in again if s.entry_time == first.entry_time)
    entry_close = float(frame["close"].iloc[entry_index])
    assert hit.exit_time == frame["close_time"].iloc[entry_index + 1]
    assert abs(hit.realized_return - (100.0 / entry_close - 1.0)) < 1e-12
    assert hit.label == 0
