"""ADR-015 format `xgboost_ubj_v1`: native XGBoost bytes, hash-verified, parity-checked, no pickle."""

from __future__ import annotations

import base64
import json
import math

import numpy as np
import pandas as pd
import pytest
import xgboost as xgb

from indodax_lab.contracts.workbench import ModelManifest
from indodax_lab.models import registry as registry_module
from indodax_lab.models.registry import (
    ARCHITECTURE_LOADERS,
    LOADER_ALLOWLIST,
    ArtifactHashMismatchError,
    FeatureFrame,
    FeatureSchemaMismatchError,
    LoaderNotAllowedError,
    ModelRegistry,
    RuntimeBlockedError,
)
from indodax_lab.models.xgb_bundle import (
    BundleIntegrityError,
    ParityFailedError,
    XgboostUbjLoader,
    build_xgboost_bundle,
)

NAMES = ["f_a", "f_b", "f_c"]


def _trained(seed: int = 4):
    rng = np.random.default_rng(seed)
    x = rng.normal(size=(400, 3))
    y = (x[:, 0] + 0.5 * x[:, 1] + rng.normal(scale=0.5, size=400) > 0).astype(int)
    means = x.mean(axis=0)
    stds = x.std(axis=0)
    scaled = (x - means) / stds
    booster = xgb.train(
        {"objective": "binary:logistic", "max_depth": 3, "eta": 0.2, "seed": seed, "nthread": 1},
        xgb.DMatrix(scaled.astype(np.float32), label=y),
        num_boost_round=25,
    )
    return booster, x, means, stds


def _reference(booster, rows, means, stds, a, b):
    scaled = (np.asarray(rows) - means) / stds
    margin = booster.predict(xgb.DMatrix(scaled.astype(np.float32)), output_margin=True)
    return 1.0 / (1.0 + np.exp(-(a * margin + b)))


def _bundle_bytes(**overrides) -> tuple[bytes, object, np.ndarray]:
    booster, x, means, stds = _trained()
    a, b = 0.9, 0.05
    rows = x[:8]
    kwargs = dict(
        model_id="M02_test",
        version="1.0.0",
        feature_names=NAMES,
        feature_set="tabular_bar_v1",
        ubj_bytes=bytes(booster.save_raw(raw_format="ubj")),
        feature_means=dict(zip(NAMES, map(float, means), strict=True)),
        feature_stds=dict(zip(NAMES, map(float, stds), strict=True)),
        calibration={"method": "platt", "a": a, "b": b},
        parity_rows=rows.tolist(),
        provenance={"source": "unit test"},
    )
    kwargs.update(overrides)
    return build_xgboost_bundle(**kwargs), booster, rows


def test_a_loaded_bundle_reproduces_the_reference_prediction() -> None:
    data, booster, rows = _bundle_bytes()
    bundle = XgboostUbjLoader().load_from_bytes(data)
    _, _, means, stds = _trained()
    expected = _reference(booster, rows, means, stds, 0.9, 0.05)
    got = bundle.predict_proba(pd.DataFrame(rows, columns=NAMES))
    assert np.allclose(got, expected, atol=1e-9)
    assert bundle.feature_names == NAMES and bundle.feature_set == "tabular_bar_v1"


def test_the_bundle_is_canonical_json_with_no_pickle() -> None:
    data, _, _ = _bundle_bytes()
    doc = json.loads(data)
    assert doc["format"] == "xgboost_ubj_v1"
    assert base64.b64decode(doc["ubj_b64"])[:1] == b"{"  # UBJSON object marker, not a pickle opcode
    assert b"pickle" not in data.lower() and b"joblib" not in data.lower()


def test_tampered_model_bytes_are_rejected_before_xgboost_sees_them(monkeypatch) -> None:
    data, _, _ = _bundle_bytes()
    doc = json.loads(data)
    raw = bytearray(base64.b64decode(doc["ubj_b64"]))
    raw[len(raw) // 2] ^= 0x01
    doc["ubj_b64"] = base64.b64encode(bytes(raw)).decode()
    from indodax_lab.models.xgb_bundle import seal

    doc = json.loads(seal(doc))  # re-sealed, so only the booster byte hash can catch it
    calls: list[int] = []
    monkeypatch.setattr(xgb.Booster, "load_model", lambda self, *a, **k: calls.append(1))
    with pytest.raises(BundleIntegrityError, match="UBJ_CHECKSUM_MISMATCH"):
        XgboostUbjLoader().load_from_bytes(json.dumps(doc).encode())
    assert calls == []


def test_tampered_scaling_or_calibration_is_rejected() -> None:
    data, _, _ = _bundle_bytes()
    doc = json.loads(data)
    doc["calibration"]["a"] = 5.0
    with pytest.raises(BundleIntegrityError, match="BUNDLE_CHECKSUM_MISMATCH"):
        XgboostUbjLoader().load_from_bytes(json.dumps(doc).encode())


def test_a_parity_vector_that_disagrees_blocks_the_load() -> None:
    booster, x, means, stds = _trained()
    data, _, rows = _bundle_bytes()
    doc = json.loads(data)
    doc["parity"]["expected"][0] += 0.2
    # Re-seal the hash so only the parity check can catch it.
    from indodax_lab.models.xgb_bundle import seal

    with pytest.raises(ParityFailedError, match="PARITY_FAILED"):
        XgboostUbjLoader().load_from_bytes(seal(doc))


@pytest.mark.parametrize(
    "mutation",
    [
        lambda d: d.update(format="pickle_v1"),
        lambda d: d.update(schema_version="9.9.9"),
        lambda d: d["preprocessing"]["stds"].update(f_a=0.0),
        lambda d: d["calibration"].update(a=float("nan")),
        lambda d: d.update(feature_names=["f_a", "f_a", "f_c"]),
    ],
)
def test_malformed_bundles_are_refused(mutation) -> None:
    from indodax_lab.models.xgb_bundle import seal

    data, _, _ = _bundle_bytes()
    doc = json.loads(data)
    mutation(doc)
    with pytest.raises((BundleIntegrityError, ValueError)):
        XgboostUbjLoader().load_from_bytes(seal(doc))


def test_missing_and_non_finite_inputs_are_refused() -> None:
    data, _, rows = _bundle_bytes()
    bundle = XgboostUbjLoader().load_from_bytes(data)
    with pytest.raises(Exception, match="MISSING_FEATURES"):
        bundle.predict_proba(pd.DataFrame(rows[:, :2], columns=NAMES[:2]))
    bad = pd.DataFrame(rows, columns=NAMES)
    bad.iloc[0, 0] = float("inf")
    with pytest.raises(Exception, match="NON_FINITE"):
        bundle.predict_proba(bad)


def test_the_registry_serves_it_through_the_allowlisted_loader(tmp_path) -> None:
    assert "xgboost_ubj_v1" in LOADER_ALLOWLIST
    assert ARCHITECTURE_LOADERS["m02_xgboost"] == "xgboost_ubj_v1"
    data, booster, rows = _bundle_bytes()
    registry = ModelRegistry(tmp_path / "models")
    bundle_ref = registry.put_bytes(data, kind="model", artifact_id="M02_test_bundle", version="1.0.0")
    ref = registry.register(
        ModelManifest(
            model_id="M02_test", architecture="m02_xgboost", version="1.0.0",
            artifact_refs=(bundle_ref,), ordered_feature_schema=tuple(NAMES), universe=("btc_idr",),
            runtime_requirements={"xgboost": "2"},
        )
    )
    predictor = registry.load_verified(ref)
    _, _, means, stds = _trained()
    probs = predictor.predict_proba(
        FeatureFrame(feature_names=tuple(NAMES), rows=tuple(tuple(map(float, r)) for r in rows))
    ).probabilities
    assert np.allclose(probs, _reference(booster, rows, means, stds, 0.9, 0.05), atol=1e-9)
    entry = next(e for e in registry.list_models() if e.model_id == "M02_test")
    assert entry.runtime_eligible and entry.compatible and entry.verified


def test_the_manifest_schema_must_match_the_bundle_schema(tmp_path) -> None:
    data, _, _ = _bundle_bytes()
    registry = ModelRegistry(tmp_path / "models")
    bundle_ref = registry.put_bytes(data, kind="model", artifact_id="M02_bad_bundle", version="1.0.0")
    ref = registry.register(
        ModelManifest(
            model_id="M02_bad", architecture="m02_xgboost", version="1.0.0",
            artifact_refs=(bundle_ref,), ordered_feature_schema=("f_c", "f_b", "f_a"), universe=("btc_idr",),
        )
    )
    with pytest.raises(FeatureSchemaMismatchError):
        registry.load_verified(ref)


def test_a_host_without_xgboost_blocks_with_a_named_reason_and_still_lists_the_model(tmp_path, monkeypatch) -> None:
    data, _, _ = _bundle_bytes()
    registry = ModelRegistry(tmp_path / "models")
    bundle_ref = registry.put_bytes(data, kind="model", artifact_id="M02_nox_bundle", version="1.0.0")
    ref = registry.register(
        ModelManifest(
            model_id="M02_nox", architecture="m02_xgboost", version="1.0.0",
            artifact_refs=(bundle_ref,), ordered_feature_schema=tuple(NAMES), universe=("btc_idr",),
            runtime_requirements={"xgboost": "2"},
        )
    )
    monkeypatch.setattr(registry_module, "check_xgboost_availability", lambda: False)
    with pytest.raises(RuntimeBlockedError, match="XGBOOST_UNAVAILABLE"):
        registry.load_verified(ref)
    entry = next(e for e in registry.list_models() if e.model_id == "M02_nox")
    assert entry.registered and not entry.runtime_eligible and "XGBOOST_UNAVAILABLE" in entry.reason


def test_a_tampered_stored_bundle_fails_the_registry_hash_check(tmp_path) -> None:
    data, _, _ = _bundle_bytes()
    registry = ModelRegistry(tmp_path / "models")
    bundle_ref = registry.put_bytes(data, kind="model", artifact_id="M02_t_bundle", version="1.0.0")
    ref = registry.register(
        ModelManifest(
            model_id="M02_t", architecture="m02_xgboost", version="1.0.0",
            artifact_refs=(bundle_ref,), ordered_feature_schema=tuple(NAMES), universe=("btc_idr",),
        )
    )
    registry.object_path(bundle_ref).write_bytes(data + b" ")
    with pytest.raises(ArtifactHashMismatchError):
        registry.load_verified(ref)


def test_unknown_architecture_still_has_no_loader(tmp_path) -> None:
    registry = ModelRegistry(tmp_path / "models")
    data, _, _ = _bundle_bytes()
    ref = registry.put_bytes(data, kind="model", artifact_id="X_bundle", version="1.0.0")
    with pytest.raises(LoaderNotAllowedError):
        registry.register(
            ModelManifest(
                model_id="X", architecture="m02_xgboost_pickle", version="1.0.0",
                artifact_refs=(ref,), ordered_feature_schema=tuple(NAMES), universe=("btc_idr",),
            )
        )


def test_probabilities_are_finite_and_in_range() -> None:
    data, _, rows = _bundle_bytes()
    bundle = XgboostUbjLoader().load_from_bytes(data)
    probs = bundle.predict_proba(pd.DataFrame(rows * 50, columns=NAMES))
    assert np.isfinite(probs).all() and (probs >= 0).all() and (probs <= 1).all()
    assert math.isclose(float(probs[0]), float(probs[0]))
