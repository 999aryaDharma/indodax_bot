"""Turnover controls shared by low-frequency strategies (Research Workbench).

Indodax charges ~0.63% per taker round trip, so a signal that flips often loses to fees whatever
its edge. Two pieces live here because they shape the signal itself:

- ``hysteresis_with_min_hold``: enter at ``enter`` strength, leave only at ``exit`` strength
  (``exit < enter``), and never leave on the signal before ``min_hold`` closes have passed;
- the third piece, "no entry unless the expected move is at least 2x the round-trip cost", only
  removes entries, so it is a ``gate_veto``: ``pipelines/entry_gates.py: cost_gate``.

Pure functions, no I/O, no clocks.
"""

from __future__ import annotations

import math
from collections.abc import Iterable


def hysteresis_with_min_hold(
    strength: Iterable[float | None], *, enter: float, exit: float, min_hold: int
) -> list[float]:
    """Causal LONG (1.0) / FLAT (0.0) target per step; NaN where the strength is unknown.

    FLAT -> LONG when ``strength >= enter``. LONG -> FLAT when ``strength <= exit`` and at least
    ``min_hold`` steps have closed since the entry step. A strength strictly between the two
    thresholds keeps the previous target. An unknown strength gives an unknown target (the
    strategy abstains) and keeps the state, so a hole never forces an exit or an entry.
    """
    if not (0.0 <= exit < enter <= 1.0):
        raise ValueError("TURNOVER_THRESHOLDS_INVALID: need 0 <= exit < enter <= 1")
    if min_hold < 0:
        raise ValueError("TURNOVER_MIN_HOLD_INVALID")
    state, held = 0.0, 0
    out: list[float] = []
    for value in strength:
        if value is None or not math.isfinite(value):
            out.append(math.nan)
            continue
        if state == 0.0:
            if value >= enter:
                state, held = 1.0, 0
        else:
            held += 1
            if value <= exit and held >= min_hold:
                state = 0.0
        out.append(state)
    return out


__all__ = ["hysteresis_with_min_hold"]
