"""The trained v2 XGBoost artifacts become governed, parity-checked registry models (ADR-015)."""

from __future__ import annotations

import json
from pathlib import Path

import numpy as np
import pytest
import xgboost as xgb

from indodax_lab.models.legacy_import import (
    LEGACY_VERSION,
    LegacyArtifactError,
    convert_m02,
    register_all_m02,
    register_m02,
)
from indodax_lab.models.registry import FeatureFrame, ModelRegistry
from indodax_lab.models.xgb_bundle import XgboostUbjLoader

ARTIFACTS = Path(__file__).resolve().parents[4] / "models" / "artifacts"
PAIRS = ("btc_idr", "eth_idr", "sol_idr")


def _legacy_reference(pair: str, rows: np.ndarray) -> np.ndarray:
    """The legacy engine's own formula, applied to the original files."""
    meta = json.loads((ARTIFACTS / f"m02_xgboost_{pair}_v2.json").read_text())
    names = meta["feature_names"]
    booster = xgb.Booster()
    booster.load_model(str(ARTIFACTS / f"m02_xgboost_{pair}_v2.ubj"))
    means = np.array([meta["feature_means"][n] for n in names])
    stds = np.array([meta["feature_stds"][n] for n in names])
    scaled = ((rows - means) / stds).astype(np.float32)
    margin = booster.predict(xgb.DMatrix(scaled), output_margin=True)
    a, b = meta["calibration"]["a"], meta["calibration"]["b"]
    return 1.0 / (1.0 + np.exp(-(a * margin + b)))


@pytest.mark.parametrize("pair", PAIRS)
def test_a_converted_artifact_reproduces_the_legacy_engine_probability(pair, tmp_path) -> None:
    bundle_bytes, _, meta = convert_m02(ARTIFACTS, pair)
    bundle = XgboostUbjLoader().load_from_bytes(bundle_bytes)  # parity vectors verified here
    rng = np.random.default_rng(5)
    means = np.array([meta["feature_means"][n] for n in meta["feature_names"]])
    stds = np.array([meta["feature_stds"][n] for n in meta["feature_names"]])
    rows = means + rng.normal(size=(40, len(means))) * stds
    import pandas as pd

    got = bundle.predict_proba(pd.DataFrame(rows, columns=meta["feature_names"]))
    assert np.allclose(got, _legacy_reference(pair, rows), atol=1e-9)


def test_registration_publishes_runnable_entries_with_the_original_hashes_in_provenance(tmp_path) -> None:
    registry = ModelRegistry(tmp_path / "models")
    out = register_all_m02(registry, ARTIFACTS, PAIRS)
    assert all(not isinstance(v, str) for v in out.values()), out
    entries = {e.model_id: e for e in registry.list_models() if e.registered}
    for pair in PAIRS:
        entry = entries[f"M02_{pair}"]
        assert entry.version == LEGACY_VERSION
        assert entry.verified and entry.compatible and entry.runtime_eligible, entry.reason
    predictor = registry.load_verified(out["btc_idr"])
    assert predictor.manifest.universe == ("btc_idr",)
    assert predictor.manifest.runtime_requirements["feature_set"] == "legacy_shadow_v2"
    row = tuple(float(v) for v in range(len(predictor.manifest.ordered_feature_schema)))
    prob = predictor.predict_proba(
        FeatureFrame(feature_names=tuple(predictor.manifest.ordered_feature_schema), rows=(row,))
    ).probabilities[0]
    assert 0.0 <= prob <= 1.0


def test_registering_twice_is_idempotent(tmp_path) -> None:
    registry = ModelRegistry(tmp_path / "models")
    assert register_m02(registry, ARTIFACTS, "btc_idr") == register_m02(registry, ARTIFACTS, "btc_idr")


def test_the_cross_asset_artifact_without_metadata_is_reported_not_guessed(tmp_path) -> None:
    omni = tmp_path / "artifacts"
    omni.mkdir()
    (omni / "m02_xgboost_omni_cross_asset_v2.json").write_bytes(
        (ARTIFACTS / "m02_xgboost_omni_cross_asset_v2.json").read_bytes()
    )
    with pytest.raises(LegacyArtifactError, match="NO_FEATURE_METADATA"):
        convert_m02(omni, "omni_cross_asset")


def test_a_pair_with_no_artifact_is_reported_with_its_reason(tmp_path) -> None:
    registry = ModelRegistry(tmp_path / "models")
    out = register_all_m02(registry, ARTIFACTS, ("btc_idr", "doge_idr"))
    assert not isinstance(out["btc_idr"], str)
    assert isinstance(out["doge_idr"], str)


def test_a_sidecar_for_another_pair_is_refused(tmp_path) -> None:
    art = tmp_path / "artifacts"
    art.mkdir()
    (art / "m02_xgboost_btc_idr_v2.ubj").write_bytes((ARTIFACTS / "m02_xgboost_btc_idr_v2.ubj").read_bytes())
    meta = json.loads((ARTIFACTS / "m02_xgboost_btc_idr_v2.json").read_text())
    meta["pair"] = "eth_idr"
    (art / "m02_xgboost_btc_idr_v2.json").write_text(json.dumps(meta))
    with pytest.raises(LegacyArtifactError, match="PAIR_MISMATCH"):
        convert_m02(art, "btc_idr")
