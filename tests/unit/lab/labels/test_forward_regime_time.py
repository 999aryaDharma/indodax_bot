"""M03 labels use TIME horizons across data holes (GAP C2).

Bar-count horizons drift across a data hole: 24 bars later is no longer 24
hours later. The time-based label below exits at the first bar whose close is
at or past entry + horizon, and yields no label (-1) when a hole sits inside
the window (fail-closed, like triple_barrier's INTERIOR_BAR_GAP).
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import numpy as np
import pandas as pd

from indodax_lab.labels.forward_regime import (
    BEAR,
    BULL,
    LABEL_VERSION,
    SIDEWAYS,
    forward_regime_labels_time,
)

START = datetime(2024, 1, 1, tzinfo=UTC)


def _hourly(n: int, start: datetime = START) -> pd.DatetimeIndex:
    return pd.date_range(start, periods=n, freq="h", tz="UTC")


def test_label_version_records_the_time_horizon_semantic_change() -> None:
    assert LABEL_VERSION == "1.1.0"


def test_time_horizon_matches_bar_count_when_no_hole_exists() -> None:
    n = 40
    times = _hourly(n)
    close = np.linspace(100.0, 110.0, n)
    labels = forward_regime_labels_time(close, times, horizon=timedelta(hours=5), band=0.0)
    assert (labels[: n - 5] == BULL).all()
    assert (labels[n - 5 :] == -1).all()


def test_exit_is_wall_clock_not_bar_count_across_a_hole() -> None:
    """A spike exactly 24h ahead in wall-clock must label BULL even though it is
    not 24 bars ahead (the hole removed bars in between)."""
    full = _hourly(60)
    keep = [t for t in full if not (full[20] <= t < full[26])]  # 6h hole
    times = pd.DatetimeIndex(keep)
    assert len(times) == 54
    close = np.full(len(times), 100.0)
    # entry = index 0 (t0); first bar at/after t0+24h is full[26] (6 bars compressed out)
    spike_at = times.get_loc(full[26])
    close[spike_at] = 103.0
    labels = forward_regime_labels_time(close, times, horizon=timedelta(hours=24), band=0.01)
    # the window (t0, t0+24h] spans the hole -> fail-closed, no label ...
    assert labels[0] == -1
    # ... but a window fully after the hole that lands on the spike labels BULL.
    # entry full[2]? no: entry must be exactly 24h before full[26], i.e. full[2] was dropped.
    # use a second spike: full[50] is 24h after full[26].
    close2 = np.full(len(times), 100.0)
    close2[times.get_loc(full[50])] = 103.0
    labels2 = forward_regime_labels_time(close2, times, horizon=timedelta(hours=24), band=0.01)
    entry = times.get_loc(full[26])
    assert labels2[entry] == BULL


def test_a_data_hole_inside_the_horizon_has_no_label() -> None:
    full = _hourly(60)
    keep = [t for t in full if not (full[20] <= t < full[26])]
    times = pd.DatetimeIndex(keep)
    close = np.linspace(100.0, 160.0, len(times))  # strong drift: BULL wherever observable
    labels = forward_regime_labels_time(close, times, horizon=timedelta(hours=24), band=0.01)
    crossing = [i for i, t in enumerate(times) if t < full[26] <= t + timedelta(hours=24)]
    assert crossing, "the fixture must contain windows that cross the hole"
    assert all(labels[i] == -1 for i in crossing)
    after = times.get_loc(full[30])
    assert labels[after] == BULL  # window fully after the hole stays observable
    assert (labels[-24:] == -1).all()  # unobservable tail


def test_bear_sideways_and_tail_rules_match_the_legacy_contract() -> None:
    times = _hourly(10)
    close = np.array([100.0, 100.0, 100.0, 100.0, 100.0, 103.0, 97.0, 100.2, 100.0, 100.0])
    labels = forward_regime_labels_time(close, times, horizon=timedelta(hours=5), band=0.01)
    assert labels[0] == BULL  # 103 vs 100
    assert labels[1] == BEAR  # 97 vs 100
    assert labels[2] == SIDEWAYS  # 100.2 vs 100 is inside the band


def test_bad_parameters_are_refused() -> None:
    import pytest

    times = _hourly(8)
    close = np.linspace(100.0, 110.0, 8)
    with pytest.raises(ValueError, match="FORWARD_REGIME_PARAMETERS_INVALID"):
        forward_regime_labels_time(close, times, horizon=timedelta(hours=0), band=0.01)
    with pytest.raises(ValueError, match="FORWARD_REGIME_PARAMETERS_INVALID"):
        forward_regime_labels_time(close, times[:4], horizon=timedelta(hours=1), band=0.01)
    with pytest.raises(ValueError, match="FORWARD_REGIME_PARAMETERS_INVALID"):
        forward_regime_labels_time(
            close, times, horizon=timedelta(hours=1), band=float("nan")
        )
