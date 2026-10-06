"""M05 trade outcomes use TIME horizons across data holes (GAP C2).

A bar-count horizon exits 24 bars later even when a data hole removed hours in
between; the time-based horizon exits at the first bar at or past entry + 24h
and drops (excludes) any trade whose holding window spans a hole, fail-closed
like triple_barrier's INTERIOR_BAR_GAP.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import numpy as np
import pandas as pd

from indodax_lab.labels.base_trades import C02_META_LABEL_VERSION, c02_meta_samples

START = datetime(2024, 1, 1, tzinfo=UTC)
HOUR = timedelta(hours=1)


def _bars(length: int, seed: int = 4, start: datetime = START) -> pd.DataFrame:
    rng = np.random.default_rng(seed)
    close = 1000 * np.exp(np.cumsum(rng.normal(0.0004, 0.01, length)))
    open_ = np.concatenate([[close[0]], close[:-1]])
    high = np.maximum(open_, close) * (1 + rng.uniform(0, 0.004, length))
    low = np.minimum(open_, close) * (1 - rng.uniform(0, 0.004, length))
    opens = [start + HOUR * i for i in range(length)]
    return pd.DataFrame(
        {
            "open_time": opens,
            "close_time": [t + HOUR for t in opens],
            "open": open_,
            "high": high,
            "low": low,
            "close": close,
            "base_volume": np.full(length, 10.0),
        }
    )


def _features(frame: pd.DataFrame) -> pd.DataFrame:
    return pd.DataFrame(
        {"decision_ts": frame["close_time"], "f_a": np.arange(len(frame), dtype=float)}
    )


def _window_has_hole(frame: pd.DataFrame, entry, exit) -> bool:
    stamps = set(pd.to_datetime(frame["close_time"], utc=True))
    step = HOUR
    t = entry + step
    while t <= exit:
        if t not in stamps:
            return True
        t += step
    return False


def test_label_version_records_the_time_horizon_semantic_change() -> None:
    assert C02_META_LABEL_VERSION == "1.1.0"


def test_time_horizon_matches_bar_count_when_no_hole_exists() -> None:
    frame = _bars(500)
    by_bars = c02_meta_samples(
        frame, _features(frame), ["f_a"], atr_multiplier=1.5, horizon=24, round_trip_cost=0.0
    )
    by_time = c02_meta_samples(
        frame,
        _features(frame),
        ["f_a"],
        atr_multiplier=1.5,
        horizon=timedelta(hours=24),
        round_trip_cost=0.0,
    )
    assert by_bars, "the fixture must produce trades"
    assert [s.trade_id for s in by_time] == [s.trade_id for s in by_bars]
    assert [s.exit_time for s in by_time] == [s.exit_time for s in by_bars]


def test_no_time_horizon_trade_spans_a_data_hole() -> None:
    full = _bars(500, seed=4)
    probe = c02_meta_samples(
        full, _features(full), ["f_a"], atr_multiplier=1.5, horizon=24, round_trip_cost=0.0
    )
    assert probe, "the fixture must produce trades"
    first = probe[0]
    stamps = pd.to_datetime(full["close_time"], utc=True)
    entry_pos = int(stamps[stamps == first.entry_time].index[0])
    # remove the three bars right after entry: every exit of this trade must
    # cross the hole, while the entry signal itself (trailing window) is untouched
    drop = set(stamps.iloc[entry_pos + 1 : entry_pos + 4])
    assert len(drop) == 3
    frame = full[~stamps.isin(drop)].reset_index(drop=True)
    by_bars = c02_meta_samples(
        frame, _features(frame), ["f_a"], atr_multiplier=1.5, horizon=24, round_trip_cost=0.0
    )
    legacy_spanning = [
        s for s in by_bars if _window_has_hole(frame, s.entry_time, s.exit_time)
    ]
    assert legacy_spanning, "the fixture must show bar-count trades crossing the hole"
    by_time = c02_meta_samples(
        frame,
        _features(frame),
        ["f_a"],
        atr_multiplier=1.5,
        horizon=timedelta(hours=24),
        round_trip_cost=0.0,
    )
    assert by_time, "trades away from the hole must survive"
    assert not any(
        _window_has_hole(frame, s.entry_time, s.exit_time) for s in by_time
    )
    for s in by_time:
        # a stop may exit early, but no exit may run past the wall-clock horizon
        assert s.entry_time < s.exit_time <= s.entry_time + timedelta(hours=24)
