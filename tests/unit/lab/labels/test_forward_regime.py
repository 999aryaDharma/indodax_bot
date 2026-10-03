"""The regime label is a forward-looking target with an explicit cost band."""

from __future__ import annotations

import numpy as np
import pytest

from indodax_lab.labels.forward_regime import BEAR, BULL, SIDEWAYS, forward_regime_labels


def test_bull_bear_and_sideways_follow_the_cost_band() -> None:
    close = np.array([100.0, 100.0, 100.0, 100.0, 100.0, 103.0, 97.0, 100.2])
    labels = forward_regime_labels(close, horizon=5, band=0.01)
    assert labels[0] == BULL  # 103 vs 100
    assert labels[1] == BEAR  # 97 vs 100
    assert labels[2] == SIDEWAYS  # 100.2 vs 100 is inside the band


def test_the_tail_without_a_future_close_has_no_label() -> None:
    labels = forward_regime_labels(np.linspace(100, 110, 10), horizon=4, band=0.0)
    assert (labels[-4:] == -1).all() and (labels[:-4] != -1).all()


def test_a_short_series_has_no_labels_and_bad_parameters_are_refused() -> None:
    assert (forward_regime_labels(np.array([1.0, 2.0]), horizon=5, band=0.0) == -1).all()
    with pytest.raises(ValueError, match="FORWARD_REGIME_PARAMETERS_INVALID"):
        forward_regime_labels(np.array([1.0, 2.0]), horizon=0, band=0.0)
    with pytest.raises(ValueError, match="FORWARD_REGIME_PARAMETERS_INVALID"):
        forward_regime_labels(np.array([1.0, 2.0]), horizon=1, band=float("nan"))


def test_a_label_depends_on_the_future_not_on_the_past() -> None:
    base = np.array([100.0, 101.0, 102.0, 130.0, 90.0, 100.0, 100.0, 100.0])
    changed = base.copy()
    changed[:2] = 1.0  # rewriting history leaves the labels of later bars untouched
    a = forward_regime_labels(base, horizon=2, band=0.01)[2:]
    b = forward_regime_labels(changed, horizon=2, band=0.01)[2:]
    assert (a == b).all()
