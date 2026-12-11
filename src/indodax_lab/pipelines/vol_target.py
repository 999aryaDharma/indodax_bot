"""Volatility-target sizing for Research pipelines (not Production: Risk Policy v1 sizes there).

Weight while long = min(cap, target_annual_vol / realized_annual_vol), realized vol from the last
``window`` daily log returns (ddof 0, annualised with sqrt(365): crypto trades every day). The
held weight moves only when the new weight differs from it by more than ``rebalance_band`` of
itself, so small vol wiggles cost no fees. Unknown vol (warmup, a hole) gives no weight (no
entry), never a default. Pure functions, no I/O, no clocks.
"""

from __future__ import annotations

import math
from collections.abc import Sequence

DAYS_PER_YEAR = 365


def realized_annual_vol(daily_log_returns: Sequence[float | None], *, window: int) -> float | None:
    if window < 2 or len(daily_log_returns) < window:
        return None
    recent = daily_log_returns[-window:]
    if not all(r is not None and math.isfinite(r) for r in recent):
        return None
    mean = sum(recent) / window
    var = sum((r - mean) ** 2 for r in recent) / window
    return math.sqrt(var * DAYS_PER_YEAR)


def vol_target_weight(
    daily_log_returns: Sequence[float | None],
    *,
    target_annual_vol: float,
    window: int = 30,
    cap: float = 1.0,
) -> float | None:
    if not (target_annual_vol > 0 and 0 < cap <= 1.0):
        raise ValueError("VOL_TARGET_PARAMETERS_INVALID")
    vol = realized_annual_vol(daily_log_returns, window=window)
    if vol is None:
        return None
    if vol == 0.0:
        return cap
    return min(cap, target_annual_vol / vol)


def rebalanced_weight(current: float, proposed: float, *, rebalance_band: float = 0.20) -> float:
    """The weight to hold: ``proposed`` when it moves more than the band (or opens / closes the
    position), else ``current``."""
    if current <= 0.0 or proposed <= 0.0:
        return proposed
    return proposed if abs(proposed - current) > rebalance_band * current else current


__all__ = ["DAYS_PER_YEAR", "realized_annual_vol", "rebalanced_weight", "vol_target_weight"]
