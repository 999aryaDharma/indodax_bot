"""Selection statistics and the turnover hurdle for research scripts (audit 2026-12-10).

Thin wrappers over ``evaluation/statistics.py`` (DSR/PBO semantics unchanged): every research
report states how many trials were counted and gives DSR/PBO or an explicit NOT_ESTIMABLE.
"Deflated Sharpe > 0" means DSR probability > 0.5: the DSR statistic is positive exactly when the
observed per-period Sharpe exceeds the expected best Sharpe of ``trials_counted`` null trials.
"""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any

import numpy as np

from indodax_lab.evaluation.statistics import compute_deflated_sharpe_ratio, compute_pbo

#: Taker buy 0.2111% + sell 0.4211% (incl. PPh 0.21%), the current verified schedule's round trip.
ROUND_TRIP_COST = 0.00632
#: Declared upper bound of a plausible gross edge for a long-only spot strategy, per year.
PLAUSIBLE_GROSS_EDGE_PER_YEAR = 0.10


def selection_statistics(
    selected_returns: Sequence[float],
    trial_sharpes: Sequence[float],
    trials_counted: int,
    partition_matrix: Any = None,
) -> dict[str, Any]:
    """DSR of the selected series (per-period Sharpe) and PBO of the trial matrix.

    ``trial_sharpes``: per-period Sharpes of the trials whose series exist (for the variance);
    ``trials_counted``: every trial tried, failed and earlier ones included.
    """
    r = np.asarray(selected_returns, dtype=float)
    sd = float(np.std(r, ddof=1)) if r.size > 1 else 0.0
    sharpe = float(np.mean(r) / sd) if sd > 0 else float("nan")
    s = np.asarray([x for x in trial_sharpes if np.isfinite(x)], dtype=float)
    variance = float(np.var(s, ddof=1)) if s.size > 1 else None
    # statistics.py substitutes 0.5 when no usable cross-trial variance is given: say so.
    source = (f"cross_trial:{s.size}" if variance else
              "FALLBACK_0.5:fewer_than_2_finite_trial_sharpes_or_zero_variance")
    prob, status = compute_deflated_sharpe_ratio(sharpe, trials_counted, r, variance)
    pbo, pbo_status = compute_pbo(partition_matrix)
    return {
        "trials_counted": trials_counted,
        "deflated_sharpe": {
            "status": status,
            "probability": prob,
            "positive": None if prob is None else prob > 0.5,
            "sharpe_per_period": sharpe if status == "ESTIMATED" else None,
            "sharpe_variance_source": source,
        },
        "pbo": {"status": pbo_status, "value": pbo},
    }


def turnover_hurdle(
    round_trips_per_year: float,
    *,
    round_trip_cost: float = ROUND_TRIP_COST,
    plausible_gross_edge: float = PLAUSIBLE_GROSS_EDGE_PER_YEAR,
) -> dict[str, Any]:
    """Pre-backtest rule: reject when the yearly cost of trading exceeds a plausible gross edge."""
    hurdle = float(round_trips_per_year) * round_trip_cost
    return {
        "round_trips_per_year": float(round_trips_per_year),
        "hurdle_per_year": hurdle,
        "plausible_gross_edge_per_year": plausible_gross_edge,
        "verdict": "REJECT_TURNOVER" if hurdle > plausible_gross_edge else "OK",
    }


__all__ = [
    "PLAUSIBLE_GROSS_EDGE_PER_YEAR",
    "ROUND_TRIP_COST",
    "selection_statistics",
    "turnover_hurdle",
]
