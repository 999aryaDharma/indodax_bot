"""M03-M06 trainers export a portable `tree_ensemble_json_v1` bundle that matches their own inference."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import numpy as np
import pandas as pd

from indodax_lab.models.m03_rf_regime import M03Config, M03RFRegimeTrainer
from indodax_lab.models.m04_quantile_risk import M04Config, M04QuantileTrainer
from indodax_lab.models.m05_meta_label import M05Config, M05MetaLabelTrainer, MetaTradeSample
from indodax_lab.models.m06_anomaly_gate import M06AnomalyGate, M06Config
from indodax_lab.models.tree_bundle import TreeEnsembleLoader

NAMES = ["atr_pct_14_1h", "bb_width_20_1h", "volume_z_20_1h"]


def _frame(n: int = 500, seed: int = 4) -> pd.DataFrame:
    rng = np.random.default_rng(seed)
    return pd.DataFrame(rng.normal(size=(n, 3)), columns=NAMES)


def _rows(frame: pd.DataFrame, k: int = 10) -> list[list[float]]:
    return frame[NAMES].iloc[:k].to_numpy().tolist()


def test_m03_regime_forest_exports_the_class_probabilities() -> None:
    x = _frame()
    y = pd.Series(np.digitize(x["atr_pct_14_1h"], [-0.5, 0.5]))
    trainer = M03RFRegimeTrainer(M03Config(n_estimators=20, max_depth=5, seed=1))
    trainer.train(x, y, NAMES)
    data = trainer.export_portable(
        feature_set="tabular_bar_v1", positive_classes=[1], parity_rows=_rows(x), provenance={"t": 1}
    )
    bundle = TreeEnsembleLoader().load_from_bytes(data)
    fresh = _frame(100, seed=9)
    assert np.allclose(bundle.class_probabilities(fresh), trainer.predict_regime_proba(fresh), atol=1e-12)
    assert bundle.model_id == "M03" and bundle.feature_names == NAMES


def test_m05_meta_label_exports_the_take_probability() -> None:
    x = _frame(300)
    base = datetime(2024, 1, 1, tzinfo=UTC)
    trades = [
        MetaTradeSample(
            trade_id=f"t{i}", entry_time=base + timedelta(hours=i), exit_time=base + timedelta(hours=i + 5),
            features={n: float(x.iloc[i][n]) for n in NAMES}, realized_return=0.01 if x.iloc[i, 0] > 0 else -0.01,
            label=int(x.iloc[i, 0] > 0),
        )
        for i in range(300)
    ]
    trainer = M05MetaLabelTrainer(M05Config(n_estimators=20, max_depth=3, seed=1))
    trainer.train(trades)
    data = trainer.export_portable(feature_set="tabular_bar_v1", parity_rows=_rows(x), provenance={})
    bundle = TreeEnsembleLoader().load_from_bytes(data)
    probe = trades[:40]
    expected = trainer.predict_take_proba(probe)
    got = bundle.predict_proba(pd.DataFrame([[t.features[n] for n in bundle.feature_names] for t in probe], columns=bundle.feature_names))
    assert np.allclose(got, expected, atol=1e-12)


def test_m06_anomaly_gate_exports_scores_and_the_frozen_threshold() -> None:
    x = _frame()
    gate = M06AnomalyGate(M06Config(n_estimators=30, contamination=0.05, seed=2))
    gate.train(x, NAMES)
    data = gate.export_portable(feature_set="tabular_bar_v1", parity_rows=_rows(x), provenance={})
    bundle = TreeEnsembleLoader().load_from_bytes(data)
    fresh = pd.concat([_frame(200, seed=11), pd.DataFrame([[15.0, 15.0, 15.0]], columns=NAMES)])
    assert np.allclose(bundle.anomaly_score(fresh), gate.score(fresh), atol=1e-12)
    decisions = gate.evaluate(fresh)
    assert np.array_equal(bundle.predict_proba(fresh) == 0.0, np.array([d.is_anomaly for d in decisions]))


def test_m04_quantile_pair_exports_the_interval_and_is_not_a_veto_input() -> None:
    x = _frame()
    y = x["atr_pct_14_1h"].to_numpy() * 0.01
    trainer = M04QuantileTrainer(M04Config(n_estimators=20, max_depth=2, seed=1))
    trainer.train(x, y, NAMES)
    data = trainer.export_portable(feature_set="tabular_bar_v1", parity_rows=_rows(x), provenance={})
    bundle = TreeEnsembleLoader().load_from_bytes(data)
    fresh = _frame(100, seed=13)
    lower, upper = trainer.predict_interval(fresh)
    got_lower, got_upper = bundle.predict_interval(fresh)
    assert np.allclose(got_lower, lower, atol=1e-12) and np.allclose(got_upper, upper, atol=1e-12)
    assert bundle.veto_capable is False
