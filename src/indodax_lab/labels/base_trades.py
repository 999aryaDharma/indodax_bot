"""Base-strategy trade outcomes for meta-labeling (M05): what a C02 entry actually did.

A meta-label model learns TAKE/SKIP from the outcomes of the base strategy's own trades, never from
manual clicks. This module replays C02 over closed bars and reports each trade it would have taken:

* the signal is C02's own rule (held equal to `c02_decide` by a test), evaluated on closed bars over the
  same rolling window the runtime gives it (`RUNTIME_TA_BARS`): EMA and ATR seeds differ from a
  full-history computation, and the model must learn the population it will later veto;
* the entry price is the signal bar's close, the stop is ``close - atr_multiplier * ATR`` exactly as
  the strategy sets it, and a gap through the stop exits at the open;
* a trade that is not stopped exits at the close ``horizon`` bars later; trades do not overlap, so a
  new signal while one is open is ignored, as a single position per pair would;
* ``realized_return`` is net of the round-trip cost; ``label`` is 1 when it is positive.

The exit here is the stop and a fixed horizon, a documented simplification of the runtime exit
policy: the report must say so wherever it quotes the numbers. Features are read at the signal bar
only; the outcome (which looks forward) never reaches a feature.
"""

from __future__ import annotations

import math
from collections.abc import Sequence
from datetime import UTC, timedelta

import numpy as np
import pandas as pd

from indodax_lab.models.m05_meta_label import MetaTradeSample

# Closed bars the runtime hands C02: the kernel's 50-bar window plus the event bar.
RUNTIME_TA_BARS = 51

#: Semantic label version. ``1.0.0`` is the legacy bar-count horizon
#: (``horizon`` bars later, which drifts across data holes); ``1.1.0`` adds
#: the wall-clock horizon (GAP C2, 2026-10-06): the exit is the first bar at
#: or past entry + horizon, and a trade whose holding window spans a data
#: hole is excluded, fail-closed like triple_barrier's INTERIOR_BAR_GAP.
#: Evidence digests change with this semantic.
C02_META_LABEL_VERSION = "1.1.0"

#: A consecutive close-time step larger than this multiple of the expected bar
#: interval is a data hole (mirrors labels.forward_regime.TIME_GAP_FACTOR).
TIME_GAP_FACTOR = 1.5


def c02_signal_mask(
    close: np.ndarray,
    low: np.ndarray,
    ema_fast: np.ndarray,
    ema_slow: np.ndarray,
    atr: np.ndarray,
    atr_multiplier: float,
) -> np.ndarray:
    """C02's entry rule over whole arrays: uptrend, a pullback to the fast EMA, closed-bar recovery."""
    n = len(close)
    mask = np.zeros(n, dtype=bool)
    for i in range(1, n):
        values = (close[i], ema_fast[i], ema_slow[i], ema_fast[i - 1], atr[i], low[i - 1])
        if not all(math.isfinite(v) and v > 0 for v in values):
            continue
        stop = close[i] - atr_multiplier * atr[i]
        if not (math.isfinite(stop) and 0 < stop < close[i]):
            continue
        uptrend = close[i] > ema_slow[i] and ema_fast[i] > ema_slow[i]
        pulled_back = low[i - 1] <= ema_fast[i - 1]
        recovered = close[i] > ema_fast[i]
        mask[i] = uptrend and pulled_back and recovered
    return mask


def c02_windowed_signals(
    bars: pd.DataFrame,
    *,
    atr_multiplier: float,
    fast_period: int = 20,
    slow_period: int = 50,
    atr_period: int = 14,
    window: int = RUNTIME_TA_BARS,
) -> tuple[np.ndarray, np.ndarray]:
    """C02's entry signal per bar and its ATR, each computed on the rolling window the runtime uses."""
    from indodax_lab.features.technical import atr as atr_transform

    close_s = bars["close"].astype(float).reset_index(drop=True)
    high_s = bars["high"].astype(float).reset_index(drop=True)
    low_s = bars["low"].astype(float).reset_index(drop=True)
    n = len(close_s)
    atr = np.full(n, np.nan)
    signals = np.zeros(n, dtype=bool)
    for i in range(1, n):
        start = max(0, i + 1 - window)
        c, h, lo = close_s.iloc[start : i + 1], high_s.iloc[start : i + 1], low_s.iloc[start : i + 1]
        fast = c.ewm(span=fast_period, adjust=False).mean().to_numpy()
        slow = c.ewm(span=slow_period, adjust=False).mean().to_numpy()
        window_atr = atr_transform(h, lo, c, atr_period).to_numpy()
        atr[i] = window_atr[-1]
        signals[i] = c02_signal_mask(
            c.to_numpy()[-2:], lo.to_numpy()[-2:], fast[-2:], slow[-2:], window_atr[-2:], atr_multiplier
        )[-1]

    return signals, atr


def c02_meta_samples(
    bars: pd.DataFrame,
    features: pd.DataFrame,
    feature_names: Sequence[str],
    *,
    atr_multiplier: float,
    horizon: int | timedelta,
    round_trip_cost: float,
    fast_period: int = 20,
    slow_period: int = 50,
    atr_period: int = 14,
    window: int = RUNTIME_TA_BARS,
) -> list[MetaTradeSample]:
    """Trades C02 would have taken over ``bars`` with their outcome, ready for the M05 trainer.

    ``bars`` carries open/high/low/close and ``close_time`` (UTC), ascending. ``features`` is indexed
    by the same bar close time (`decision_ts`) and holds every name in ``feature_names``.

    ``horizon`` is the holding exit: an ``int`` counts bars (legacy 1.0.0
    semantics, unchanged), a ``timedelta`` is wall-clock (1.1.0): the exit is
    the first bar at or past entry + horizon, and a trade whose holding window
    spans a data hole is excluded rather than labelled across unseen price
    action.
    """
    signals, atr = c02_windowed_signals(
        bars, atr_multiplier=atr_multiplier, fast_period=fast_period, slow_period=slow_period,
        atr_period=atr_period, window=window,
    )
    close = bars["close"].astype(float).to_numpy()
    low = bars["low"].astype(float).to_numpy()
    open_ = bars["open"].astype(float).to_numpy()

    close_times = pd.to_datetime(bars["close_time"], utc=True).reset_index(drop=True)
    use_time_horizon = isinstance(horizon, timedelta)
    horizon_ns = (
        int(horizon.total_seconds() * 1_000_000_000) if use_time_horizon else None
    )
    stamps_ns = close_times.astype("int64").to_numpy() if use_time_horizon else None
    if use_time_horizon:
        if horizon <= timedelta(0) or close_times.isna().any():
            raise ValueError("C02_META_HORIZON_INVALID")
        diffs = np.diff(stamps_ns)
        expected_ns = int(np.median(diffs)) if len(diffs) else 0
        gap_ns = (
            int(expected_ns * TIME_GAP_FACTOR) if expected_ns > 0 else None
        )
    indexed = features.set_index(pd.to_datetime(features["decision_ts"], utc=True))
    samples: list[MetaTradeSample] = []
    busy_until = -1
    for i in np.flatnonzero(signals):
        if i <= busy_until:
            continue  # a position is open, as a single position per pair would
        if use_time_horizon:
            if gap_ns is None:
                continue  # bar step unknowable: fail closed
            target = stamps_ns[i] + horizon_ns
            j = int(np.searchsorted(stamps_ns, target, side="left"))
            if j <= i or j >= len(close):
                continue  # the outcome is not yet observable
            if (np.diff(stamps_ns[i : j + 1]) > gap_ns).any():
                continue  # the holding window spans a data hole: excluded
            exit_bar = j
        else:
            if i + horizon >= len(close):
                continue  # the outcome is not yet observable
            exit_bar = i + horizon
        stamp = close_times.iloc[i]
        if stamp not in indexed.index:
            continue
        row = indexed.loc[stamp]
        if isinstance(row, pd.DataFrame):
            row = row.iloc[-1]
        values = [row[name] for name in feature_names]
        if not all(isinstance(v, (int, float, np.floating)) and math.isfinite(float(v)) for v in values):
            continue
        entry = close[i]
        stop = entry - atr_multiplier * atr[i]
        exit_index, exit_price = exit_bar, close[exit_bar]
        for j in range(i + 1, exit_bar + 1):
            if open_[j] <= stop:
                exit_index, exit_price = j, open_[j]
                break
            if low[j] <= stop:
                exit_index, exit_price = j, stop
                break
        realized = float(exit_price / entry - 1.0 - round_trip_cost)
        busy_until = exit_index
        samples.append(
            MetaTradeSample(
                trade_id=f"c02_{stamp.strftime('%Y%m%dT%H%M%SZ')}",
                entry_time=stamp.to_pydatetime().astimezone(UTC),
                exit_time=close_times.iloc[exit_index].to_pydatetime().astimezone(UTC),
                features={name: float(row[name]) for name in feature_names},
                realized_return=realized,
                label=1 if realized > 0 else 0,
            )
        )
    return samples

