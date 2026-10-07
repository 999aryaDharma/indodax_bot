"""C1 parity: the runtime 50-bar-window ADX equals the registry value within tolerance.

The registry feature ``adx_14_1h`` (configs/features/tabular_bar_v1.yaml) and the
replay transform ``adx_14`` (backtest/feature_replay.py) share one definition --
``features.technical:adx_di_component`` with period 14, SMA seed, normalized to
0..1. The runtime only ever sees a trailing 50-bar window (plus the event bar),
so its Wilder seed differs from a full-history computation. This test pins:

* name/definition unification: ``adx_14`` and ``adx_14_1h`` agree exactly,
* definition parity: the trailing-window recompute equals the replay row exactly,
* warmup: windows shorter than the registry lookback (2*14-1 = 27) are null and
  the replay row is ineligible (INSUFFICIENT_LOOKBACK), never a neutral zero,
* tolerance parity: the windowed value matches the full-history registry value
  within ADX_PARITY_TOLERANCE on fixed seeds (Wilder seed transient bound).
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from decimal import Decimal

import numpy as np
import pandas as pd

from indodax_lab.backtest.events import MarketBar
from indodax_lab.backtest.feature_replay import (
    ADX_MIN_BARS,
    ADX_PARITY_TOLERANCE,
    RUNTIME_ADX_WINDOW_BARS,
    _STRATEGY_TRANSFORMS,
    build_strategy_feature_rows,
    runtime_adx_1h,
)
from indodax_lab.features import technical as ta
from indodax_lab.labels.base_trades import RUNTIME_TA_BARS

START = datetime(2024, 1, 1, tzinfo=UTC)
HOUR = timedelta(hours=1)


def _ohlcv(length: int, seed: int = 4) -> tuple[pd.Series, pd.Series, pd.Series]:
    rng = np.random.default_rng(seed)
    close = 1000 * np.exp(np.cumsum(rng.normal(0.0004, 0.01, length)))
    open_ = np.concatenate([[close[0]], close[:-1]])
    high = np.maximum(open_, close) * (1 + rng.uniform(0, 0.004, length))
    low = np.minimum(open_, close) * (1 - rng.uniform(0, 0.004, length))
    return (
        pd.Series(high, dtype="float64"),
        pd.Series(low, dtype="float64"),
        pd.Series(close, dtype="float64"),
    )


def _market_bars(high: pd.Series, low: pd.Series, close: pd.Series) -> list[MarketBar]:
    return [
        MarketBar(
            pair="btc_idr",
            open_time=START + HOUR * i,
            close_time=START + HOUR * (i + 1),
            open=Decimal(repr(float(close.iloc[i]))),
            high=Decimal(repr(float(high.iloc[i]))),
            low=Decimal(repr(float(low.iloc[i]))),
            close=Decimal(repr(float(close.iloc[i]))),
            base_volume=Decimal("10"),
            quote_volume=Decimal("1000"),
        )
        for i in range(len(close))
    ]


def test_runtime_window_mirrors_the_c02_runtime_window() -> None:
    assert RUNTIME_ADX_WINDOW_BARS == RUNTIME_TA_BARS == 51


def test_registry_lookback_matches_adx_minimum() -> None:
    assert ADX_MIN_BARS == 2 * 14 - 1 == 27


def test_adx_14_and_adx_14_1h_are_one_definition() -> None:
    high, low, close = _ohlcv(120)
    left = np.asarray(_STRATEGY_TRANSFORMS["adx_14"](ta, high, low, close, None), dtype=float)
    right = np.asarray(_STRATEGY_TRANSFORMS["adx_14_1h"](ta, high, low, close, None), dtype=float)
    assert np.array_equal(left, right, equal_nan=True)
    assert np.isfinite(left[ADX_MIN_BARS - 1:]).all()


def test_windowed_recompute_equals_the_replay_row_exactly() -> None:
    high, low, close = _ohlcv(200)
    rows = build_strategy_feature_rows(
        _market_bars(high, low, close), ("adx_14_1h", "atr_14")
    )
    assert bool(rows["eligible"].iloc[-1])
    windowed = runtime_adx_1h(
        high.iloc[-RUNTIME_ADX_WINDOW_BARS:],
        low.iloc[-RUNTIME_ADX_WINDOW_BARS:],
        close.iloc[-RUNTIME_ADX_WINDOW_BARS:],
    )
    # Same definition and same window on both sides; the replay row runs the
    # vectorized kernel while the runtime entry runs scalar adx_di, so float
    # op-order noise up to 1 ULP is allowed (far below decision relevance).
    assert abs(float(windowed) - float(rows["adx_14_1h"].iloc[-1])) <= 1e-9


def test_short_windows_are_warmup_null_and_ineligible() -> None:
    high, low, close = _ohlcv(ADX_MIN_BARS - 1)
    assert np.isnan(runtime_adx_1h(high, low, close))
    rows = build_strategy_feature_rows(
        _market_bars(high, low, close), ("adx_14_1h", "atr_14")
    )
    assert not bool(rows["eligible"].iloc[-1])
    assert pd.isna(rows["adx_14_1h"].iloc[-1])


def test_windowed_value_matches_full_history_within_tolerance() -> None:
    for seed in (3, 4, 5, 6, 9):
        high, low, close = _ohlcv(500, seed=seed)
        registry = ta.adx_di(high, low, close, period=14)["adx"].iloc[-1]
        windowed = runtime_adx_1h(
            high.iloc[-RUNTIME_ADX_WINDOW_BARS:],
            low.iloc[-RUNTIME_ADX_WINDOW_BARS:],
            close.iloc[-RUNTIME_ADX_WINDOW_BARS:],
        )
        assert abs(float(windowed) - float(registry)) <= ADX_PARITY_TOLERANCE


def test_leading_rows_come_from_one_pass_and_equal_the_per_row_trailing_window() -> None:
    """D4: rows 0..50 share a window start at bar 0, so one adx_di pass must give the exact value
    each row would get from its own trailing window (exact, warmup stays NaN)."""
    import numpy as np
    import pandas as pd

    from indodax_lab.backtest.feature_replay import (
        ADX_MIN_BARS,
        RUNTIME_ADX_WINDOW_BARS,
        _windowed_adx_family,
    )
    from indodax_lab.features import technical as ta

    rng = np.random.default_rng(42)
    close = pd.Series(1000 * np.exp(np.cumsum(rng.normal(0, 0.01, 130))))
    high, low = close * 1.004, close * 0.996
    for count in (10, ADX_MIN_BARS - 1, ADX_MIN_BARS, 40, RUNTIME_ADX_WINDOW_BARS, 90, 130):
        adx, spread = _windowed_adx_family(high.iloc[:count], low.iloc[:count], close.iloc[:count])
        for index in range(count):
            start = max(0, index - RUNTIME_ADX_WINDOW_BARS + 1)
            if index + 1 - start < ADX_MIN_BARS:
                assert np.isnan(adx[index]) and np.isnan(spread[index])
                continue
            frame = ta.adx_di(
                high.iloc[start : index + 1],
                low.iloc[start : index + 1],
                close.iloc[start : index + 1],
                period=14,
            )
            if index < RUNTIME_ADX_WINDOW_BARS:  # the single-pass rows: exact
                assert adx[index] == frame["adx"].iloc[-1]
                assert spread[index] == frame["di_spread"].iloc[-1]
            else:  # strided full windows: <= 1 ULP of float op-order noise (module docstring)
                assert np.isclose(adx[index], frame["adx"].iloc[-1], rtol=1e-12, atol=0)
                expected = frame["di_spread"].iloc[-1]
                assert np.isclose(spread[index], expected, rtol=1e-12, atol=1e-15)
