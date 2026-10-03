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

import numpy as np

BEAR, SIDEWAYS, BULL = 0, 1, 2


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
