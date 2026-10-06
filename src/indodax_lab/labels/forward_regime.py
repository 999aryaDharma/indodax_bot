"""Forward-return regime labels for the M03 regime gate (an explicit, owner-visible definition).

The repository has no governed regime-label definition, so this one is stated here and recorded in
the model's provenance. Per decision bar, the label looks FORWARD (it is a training target and never
a feature):

* 2 (BULL)     the close ``horizon`` bars later beats the entry by more than ``band``,
* 0 (BEAR)     it falls short of the entry by more than ``band``,
* 1 (SIDEWAYS) otherwise.

Bars whose future close does not exist yet get no label (-1).
"""

from __future__ import annotations

from collections.abc import Sequence
from datetime import timedelta

import numpy as np
import pandas as pd

BEAR, SIDEWAYS, BULL = 0, 1, 2

#: Semantic label version. ``1.0.0`` is the legacy bar-count horizon
#: (``horizon`` bars later, which drifts across data holes); ``1.1.0`` adds
#: the time-based horizon (GAP C2, 2026-10-06): the exit is the first bar at
#: or past entry + horizon in wall-clock time, and a window spanning a data
#: hole yields no label (-1), fail-closed like triple_barrier's
#: INTERIOR_BAR_GAP. Evidence digests change with this semantic.
LABEL_VERSION = "1.1.0"

#: A consecutive close-time step larger than this multiple of the expected bar
#: interval is a data hole. 1.5x tolerates no jitter but accepts exactly one
#: missing bar (2x step) as a hole while keeping exact hourly fixtures stable.
TIME_GAP_FACTOR = 1.5


def forward_regime_labels(close: np.ndarray, *, horizon: int, band: float) -> np.ndarray:
    """Labels 0/1/2 per bar, or -1 where the future close is not yet observable."""
    close = np.asarray(close, dtype=float)
    if horizon < 1 or not np.isfinite(band) or band < 0:
        raise ValueError("FORWARD_REGIME_PARAMETERS_INVALID")
    labels = np.full(len(close), -1, dtype=np.int64)
    if len(close) <= horizon:
        return labels
    forward = close[horizon:] / close[:-horizon] - 1.0
    classes = np.where(forward > band, BULL, np.where(forward < -band, BEAR, SIDEWAYS))
    labels[: len(forward)] = np.where(np.isfinite(forward), classes, -1)
    return labels


def forward_regime_labels_time(
    close: np.ndarray,
    close_time: Sequence | np.ndarray | pd.Series,
    *,
    horizon: timedelta,
    band: float,
    bar_interval: timedelta | None = None,
) -> np.ndarray:
    """Labels 0/1/2 per bar over a wall-clock horizon, or -1 where unobservable.

    The exit for entry ``i`` is the first bar with ``close_time >=
    close_time[i] + horizon`` (never ``i + N bars``). A window whose traversed
    steps contain a data hole (a step over ``TIME_GAP_FACTOR`` times the
    expected bar interval) yields -1: unseen price action inside the window
    makes the outcome untrustworthy. Bars with no exit bar yet also get -1.

    ``close_time`` is UTC bar close times, ascending, one per close.
    ``bar_interval`` pins the expected step; when omitted it is the median
    step of the series.
    """
    closes = np.asarray(close, dtype=float)
    times = pd.to_datetime(pd.Series(np.asarray(close_time)).reset_index(drop=True), utc=True)
    if (
        len(closes) != len(times)
        or times.isna().any()
        or not isinstance(horizon, timedelta)
        or horizon <= timedelta(0)
        or not np.isfinite(band)
        or band < 0
    ):
        raise ValueError("FORWARD_REGIME_PARAMETERS_INVALID")
    labels = np.full(len(closes), -1, dtype=np.int64)
    if len(closes) == 0:
        return labels
    stamps = times.astype("int64").to_numpy()  # ns since epoch, UTC
    if bar_interval is not None:
        expected_ns = int(bar_interval.total_seconds() * 1_000_000_000)
    else:
        diffs = np.diff(stamps)
        if len(diffs) == 0:
            return labels
        expected_ns = int(np.median(diffs))
    if expected_ns <= 0:
        raise ValueError("FORWARD_REGIME_PARAMETERS_INVALID")
    gap_ns = int(expected_ns * TIME_GAP_FACTOR)
    step_bad = np.zeros(len(closes), dtype=bool)
    step_bad[1:] = np.diff(stamps) > gap_ns
    bad_prefix = np.cumsum(step_bad)
    target_ns = stamps + int(horizon.total_seconds() * 1_000_000_000)
    exit_index = np.searchsorted(stamps, target_ns, side="left")
    for i in range(len(closes)):
        j = int(exit_index[i])
        if j <= i or j >= len(closes):
            continue  # exit not yet observable
        if bad_prefix[j] - bad_prefix[i] > 0:
            continue  # a data hole sits inside the window
        forward = closes[j] / closes[i] - 1.0
        if not np.isfinite(forward):
            continue
        labels[i] = BULL if forward > band else (BEAR if forward < -band else SIDEWAYS)
    return labels
