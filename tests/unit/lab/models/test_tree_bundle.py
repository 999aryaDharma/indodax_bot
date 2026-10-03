"""ADR-015 format `tree_ensemble_json_v1`: sklearn trees as JSON, numpy traversal, hash + parity checked."""

from __future__ import annotations

import base64  # noqa: F401 - kept for symmetry with the xgboost bundle tests
import json
import sys

import numpy as np
import pandas as pd
import pytest
from sklearn.ensemble import GradientBoostingRegressor, IsolationForest, RandomForestClassifier

from indodax_lab.contracts.workbench import ModelManifest
from indodax_lab.models.registry import (
    ARCHITECTURE_LOADERS,
    LOADER_ALLOWLIST,
    FeatureFrame,
    ModelRegistry,
)
from indodax_lab.models.tree_bundle import (
    NotAVetoInputError,
    TreeBundleIntegrityError,
    TreeEnsembleLoader,
    TreeParityFailedError,
    seal,
)
from indodax_lab.models.tree_export import (
    export_gbr_quantile,
    export_isolation_forest,
    export_rf_classifier,
)

NAMES = ["f_a", "f_b", "f_c", "f_d"]


def _data(n: int = 600, seed: int = 3):
    rng = np.random.default_rng(seed)
    x = rng.normal(size=(n, 4))
    return x, rng


def _frame(x: np.ndarray) -> pd.DataFrame:
    return pd.DataFrame(x, columns=NAMES)


@pytest.fixture(scope="module")
def rf_binary():
    x, rng = _data()
    y = (x[:, 0] + 0.5 * x[:, 1] + rng.normal(scale=0.7, size=len(x)) > 0).astype(int)
    clf = RandomForestClassifier(n_estimators=40, max_depth=5, random_state=2, n_jobs=1).fit(x, y)
    data = export_rf_classifier(
        clf, model_id="M05_t", version="1.0.0", feature_names=NAMES, feature_set="tabular_bar_v1",
        positive_classes=[1], parity_rows=x[:12].tolist(), provenance={"source": "test"},
    )
    return clf, data, x


@pytest.fixture(scope="module")
def rf_regime():
    x, _ = _data(seed=5)
    y = np.digitize(x[:, 0], [-0.5, 0.5])  # three regimes 0,1,2
    clf = RandomForestClassifier(n_estimators=30, max_depth=6, min_samples_leaf=5, random_state=1).fit(x, y)
    data = export_rf_classifier(
        clf, model_id="M03_t", version="1.0.0", feature_names=NAMES, feature_set="tabular_bar_v1",
        positive_classes=[1, 2], parity_rows=x[:12].tolist(), provenance={},
    )
    return clf, data, x


@pytest.fixture(scope="module")
def iforest():
    x, _ = _data(seed=7)
    clf = IsolationForest(n_estimators=50, contamination=0.05, random_state=3, n_jobs=1).fit(x)
    threshold = float(np.percentile(-clf.score_samples(x), 95))
    data = export_isolation_forest(
        clf, threshold=threshold, model_id="M06_t", version="1.0.0", feature_names=NAMES,
        feature_set="tabular_bar_v1", parity_rows=x[:12].tolist(), provenance={},
    )
    return clf, threshold, data, x


@pytest.fixture(scope="module")
def gbr():
    x, rng = _data(seed=9)
    y = x[:, 0] * 0.01 + rng.normal(scale=0.01, size=len(x))
    lo = GradientBoostingRegressor(loss="quantile", alpha=0.1, n_estimators=40, max_depth=3, random_state=1).fit(x, y)
    hi = GradientBoostingRegressor(loss="quantile", alpha=0.9, n_estimators=40, max_depth=3, random_state=1).fit(x, y)
    data = export_gbr_quantile(
        lo, hi, model_id="M04_t", version="1.0.0", feature_names=NAMES, feature_set="tabular_bar_v1",
        parity_rows=x[:12].tolist(), provenance={},
    )
    return lo, hi, data, x


def test_a_random_forest_matches_sklearn_probabilities_exactly(rf_binary) -> None:
    clf, data, x = rf_binary
    bundle = TreeEnsembleLoader().load_from_bytes(data)
    fresh = np.random.default_rng(99).normal(size=(500, 4))
    assert np.allclose(bundle.class_probabilities(_frame(fresh)), clf.predict_proba(fresh), atol=1e-12)
    assert np.allclose(bundle.predict_proba(_frame(fresh)), clf.predict_proba(fresh)[:, 1], atol=1e-12)


def test_the_regime_forest_sums_the_declared_positive_classes(rf_regime) -> None:
    clf, data, x = rf_regime
    bundle = TreeEnsembleLoader().load_from_bytes(data)
    fresh = np.random.default_rng(1).normal(size=(300, 4))
    expected = clf.predict_proba(fresh)[:, 1] + clf.predict_proba(fresh)[:, 2]
    assert np.allclose(bundle.predict_proba(_frame(fresh)), expected, atol=1e-12)


def test_an_isolation_forest_matches_sklearn_scores_and_passes_normal_rows(iforest) -> None:
    clf, threshold, data, x = iforest
    bundle = TreeEnsembleLoader().load_from_bytes(data)
    fresh = np.vstack([np.random.default_rng(2).normal(size=(300, 4)), np.full((5, 4), 12.0)])
    assert np.allclose(bundle.anomaly_score(_frame(fresh)), -clf.score_samples(fresh), atol=1e-12)
    score = -clf.score_samples(fresh)
    assert np.array_equal(bundle.predict_proba(_frame(fresh)), (score <= threshold).astype(float))
    assert bundle.predict_proba(_frame(np.full((1, 4), 12.0)))[0] == 0.0  # an extreme row is vetoed


def test_the_quantile_pair_matches_sklearn_and_is_never_a_veto_input(gbr) -> None:
    lo, hi, data, x = gbr
    bundle = TreeEnsembleLoader().load_from_bytes(data)
    fresh = np.random.default_rng(4).normal(size=(200, 4))
    lower, upper = bundle.predict_interval(_frame(fresh))
    assert np.allclose(lower, np.minimum(lo.predict(fresh), hi.predict(fresh)), atol=1e-12)
    assert np.allclose(upper, np.maximum(lo.predict(fresh), hi.predict(fresh)), atol=1e-12)
    assert bundle.veto_capable is False
    with pytest.raises(NotAVetoInputError, match="NOT_A_VETO_INPUT"):
        bundle.predict_proba(_frame(fresh))


def test_the_bundle_is_plain_json_and_needs_no_sklearn_to_evaluate(rf_binary) -> None:
    _, data, _ = rf_binary
    doc = json.loads(data)
    assert doc["format"] == "tree_ensemble_json_v1" and doc["kind"] == "rf_classifier"
    assert b"pickle" not in data.lower() and b"joblib" not in data.lower()
    # the evaluator module itself never imports scikit-learn
    import indodax_lab.models.tree_bundle as module

    assert "sklearn" not in open(module.__file__, encoding="utf-8").read()
    assert "sklearn" in sys.modules  # (imported by this test file only)


@pytest.mark.parametrize(
    "mutation, error",
    [
        (lambda d: d["trees"][0]["threshold"].__setitem__(0, 123.0), "BUNDLE_CHECKSUM_MISMATCH"),
        (lambda d: d["provenance"].update(x=1), "BUNDLE_CHECKSUM_MISMATCH"),
    ],
)
def test_tampering_with_the_document_is_rejected(rf_binary, mutation, error) -> None:
    _, data, _ = rf_binary
    doc = json.loads(data)
    mutation(doc)
    with pytest.raises(TreeBundleIntegrityError, match=error):
        TreeEnsembleLoader().load_from_bytes(json.dumps(doc).encode())


def test_a_resealed_change_to_a_threshold_is_caught_by_the_parity_vectors(rf_binary) -> None:
    _, data, _ = rf_binary
    doc = json.loads(data)
    first = doc["trees"][0]
    inner = next(i for i, left in enumerate(first["left"]) if left >= 0)
    first["threshold"][inner] += 5.0
    with pytest.raises(TreeParityFailedError, match="PARITY_FAILED"):
        TreeEnsembleLoader().load_from_bytes(seal(doc))


@pytest.mark.parametrize(
    "mutation",
    [
        lambda d: d.update(format="pickle_v1"),
        lambda d: d.update(kind="mystery_forest"),
        lambda d: d.update(schema_version="0.0.1"),
        lambda d: d["trees"][0]["left"].pop(),
        lambda d: d["trees"][0]["feature"].__setitem__(0, 99),
        lambda d: d["trees"][0]["left"].__setitem__(0, 0),  # a node pointing at itself
        lambda d: d.update(feature_names=["f_a", "f_a", "f_c", "f_d"]),
        lambda d: d["output"].update(positive_classes=[7]),
        lambda d: d["parity"].update(tolerance=float("nan")),
    ],
)
def test_malformed_bundles_are_refused(rf_binary, mutation) -> None:
    _, data, _ = rf_binary
    doc = json.loads(data)
    mutation(doc)
    try:
        sealed = seal(doc)
    except ValueError:
        return  # a NaN cannot even be serialized: refused before it reaches a loader
    with pytest.raises((TreeBundleIntegrityError, TreeParityFailedError)):
        TreeEnsembleLoader().load_from_bytes(sealed)


def test_missing_and_non_finite_inputs_are_refused(rf_binary) -> None:
    _, data, x = rf_binary
    bundle = TreeEnsembleLoader().load_from_bytes(data)
    with pytest.raises(ValueError, match="MISSING_FEATURES"):
        bundle.predict_proba(_frame(x[:3]).drop(columns=["f_d"]))
    bad = _frame(x[:3])
    bad.iloc[0, 0] = float("nan")
    with pytest.raises(ValueError, match="NON_FINITE"):
        bundle.predict_proba(bad)


def test_the_registry_serves_every_kind_through_the_allowlisted_loader(tmp_path, rf_binary, rf_regime, iforest, gbr) -> None:
    assert "tree_ensemble_json_v1" in LOADER_ALLOWLIST
    for arch in ("m03_rf_regime", "m04_quantile_risk", "m05_meta_label", "m06_anomaly_gate"):
        assert ARCHITECTURE_LOADERS[arch] == "tree_ensemble_json_v1"
    registry = ModelRegistry(tmp_path / "models")
    cases = [
        ("M03_t", "m03_rf_regime", rf_regime[1]),
        ("M04_t", "m04_quantile_risk", gbr[2]),
        ("M05_t", "m05_meta_label", rf_binary[1]),
        ("M06_t", "m06_anomaly_gate", iforest[2]),
    ]
    refs = {}
    for model_id, arch, data in cases:
        bundle_ref = registry.put_bytes(data, kind="model", artifact_id=f"{model_id}_bundle", version="1.0.0")
        refs[model_id] = registry.register(
            ModelManifest(
                model_id=model_id, architecture=arch, version="1.0.0", artifact_refs=(bundle_ref,),
                ordered_feature_schema=tuple(NAMES), universe=("btc_idr",),
                runtime_requirements={"feature_set": "tabular_bar_v1"},
            )
        )
    entries = {e.model_id: e for e in registry.list_models() if e.registered}
    assert all(e.verified and e.compatible and e.runtime_eligible for e in entries.values())
    predictor = registry.load_verified(refs["M05_t"])
    prob = predictor.predict_proba(FeatureFrame(feature_names=tuple(NAMES), rows=((0.1, 0.2, 0.3, 0.4),))).probabilities[0]
    assert 0.0 <= prob <= 1.0
    assert registry.load_verified(refs["M04_t"]).veto_capable is False
    assert registry.load_verified(refs["M06_t"]).veto_capable is True


def test_a_manifest_architecture_must_agree_with_the_bundle_kind(tmp_path, rf_binary) -> None:
    registry = ModelRegistry(tmp_path / "models")
    ref = registry.put_bytes(rf_binary[1], kind="model", artifact_id="M06_wrong_bundle", version="1.0.0")
    mref = registry.register(
        ModelManifest(
            model_id="M06_wrong", architecture="m06_anomaly_gate", version="1.0.0", artifact_refs=(ref,),
            ordered_feature_schema=tuple(NAMES), universe=("btc_idr",),
        )
    )
    from indodax_lab.models.registry import ModelManifestInvalidError

    with pytest.raises(ModelManifestInvalidError, match="BUNDLE_KIND_MISMATCH"):
        registry.load_verified(mref)


def test_a_forest_with_negative_or_empty_leaf_values_is_refused(rf_binary) -> None:
    _, data, _ = rf_binary
    for mutate in (
        lambda tree, leaf: tree["value"][leaf].__setitem__(0, -1.0),
        lambda tree, leaf: tree["value"].__setitem__(leaf, [0.0, 0.0]),
    ):
        doc = json.loads(data)
        tree = doc["trees"][0]
        leaf = next(i for i, left in enumerate(tree["left"]) if left < 0)
        mutate(tree, leaf)
        with pytest.raises(TreeBundleIntegrityError, match="RF_LEAF_VALUES_INVALID"):
            TreeEnsembleLoader().load_from_bytes(seal(doc))
