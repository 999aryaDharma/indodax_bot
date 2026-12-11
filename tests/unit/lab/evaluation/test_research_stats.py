"""Research-script statistics: trials counted, DSR/PBO or NOT_ESTIMABLE, turnover hurdle."""

from __future__ import annotations

import numpy as np

from indodax_lab.evaluation.research_stats import selection_statistics, turnover_hurdle


def test_selection_statistics_counts_every_trial_and_estimates() -> None:
    rng = np.random.default_rng(1)
    returns = rng.normal(0.002, 0.01, 400)
    matrix = rng.normal(0.0, 0.01, (12, 5))
    out = selection_statistics(returns, trial_sharpes=[0.05, 0.1, 0.0, 0.02, 0.2],
                               trials_counted=40, partition_matrix=matrix)
    assert out["trials_counted"] == 40
    assert out["deflated_sharpe"]["status"] == "ESTIMATED"
    assert 0.0 <= out["deflated_sharpe"]["probability"] <= 1.0
    assert out["deflated_sharpe"]["positive"] is (out["deflated_sharpe"]["probability"] > 0.5)
    assert out["pbo"]["status"] == "ESTIMATED"
    assert out["deflated_sharpe"]["sharpe_variance_source"] == "cross_trial:5"


def test_too_few_returns_or_trials_is_not_estimable_never_zero() -> None:
    out = selection_statistics([0.01] * 10, trial_sharpes=[0.1], trials_counted=1,
                               partition_matrix=None)
    assert out["deflated_sharpe"] == {
        "status": "NOT_ESTIMABLE", "probability": None, "positive": None,
        "sharpe_per_period": None,
        "sharpe_variance_source": "FALLBACK_0.5:fewer_than_2_finite_trial_sharpes_or_zero_variance",
    }
    assert out["pbo"] == {"status": "NOT_ESTIMABLE", "value": None}


def test_more_trials_deflate_more() -> None:
    rng = np.random.default_rng(2)
    returns = rng.normal(0.003, 0.01, 300)
    few = selection_statistics(returns, [0.1, 0.2], 2, None)["deflated_sharpe"]["probability"]
    many = selection_statistics(returns, [0.1, 0.2], 500, None)["deflated_sharpe"]["probability"]
    assert many < few


def test_turnover_hurdle_rejects_high_frequency() -> None:
    c02 = turnover_hurdle(200)
    assert abs(c02["hurdle_per_year"] - 200 * 0.00632) < 1e-12
    assert c02["verdict"] == "REJECT_TURNOVER"
    assert turnover_hurdle(6)["verdict"] == "OK"
