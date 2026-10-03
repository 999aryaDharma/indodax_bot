"""ADR-015 format `onnx_v1`: a torch model as a hash-verified, parity-checked ONNX graph."""

from __future__ import annotations

import base64
import json

import numpy as np
import pandas as pd
import pytest

torch = pytest.importorskip("torch")
pytest.importorskip("onnx")
pytest.importorskip("onnxruntime")

from indodax_lab.contracts.workbench import ModelManifest  # noqa: E402
from indodax_lab.models import registry as registry_module  # noqa: E402
from indodax_lab.models.dl.d03_resnet_lstm import ResNetLSTMConfig, ResNetLSTMModel  # noqa: E402
from indodax_lab.models.onnx_bundle import (  # noqa: E402
    OnnxBundleIntegrityError,
    OnnxLoader,
    OnnxParityFailedError,
    seal,
)
from indodax_lab.models.onnx_export import export_torch_module  # noqa: E402
from indodax_lab.models.registry import (  # noqa: E402
    ARCHITECTURE_LOADERS,
    LOADER_ALLOWLIST,
    FeatureFrame,
    ModelRegistry,
    RuntimeBlockedError,
)

NAMES = ["f_a", "f_b", "f_c", "f_d"]
T = 12


def _stats():
    return (
        {n: 0.1 * i for i, n in enumerate(NAMES)},
        {n: 1.0 + 0.5 * i for i, n in enumerate(NAMES)},
    )


def _windows(n: int = 10, seed: int = 4, sequence: bool = True) -> np.ndarray:
    rng = np.random.default_rng(seed)
    shape = (n, T, len(NAMES)) if sequence else (n, len(NAMES))
    return rng.normal(size=shape)


def _d03():
    torch.manual_seed(3)
    return ResNetLSTMModel(ResNetLSTMConfig(input_dim=4, conv_channels=(8, 8), lstm_hidden_dim=8))


def _d03_bundle(**overrides) -> tuple[bytes, object, np.ndarray]:
    means, stds = _stats()
    module = _d03()
    windows = _windows()
    kwargs = dict(
        model_id="D03_test", version="1.0.0", architecture="d03_resnet_lstm", feature_names=NAMES,
        feature_set="tabular_bar_v1", sequence_length=T, feature_means=means, feature_stds=stds,
        calibration={"a": 0.7, "b": -0.1}, parity_windows=windows, source_sha256="ab" * 32,
    )
    kwargs.update(overrides)
    return export_torch_module(module, **kwargs), module, windows


def _torch_probability(module, windows, a=0.7, b=-0.1) -> np.ndarray:
    means, stds = _stats()
    mu = np.array([means[n] for n in NAMES])
    sd = np.array([stds[n] for n in NAMES])
    x = torch.from_numpy(((windows - mu) / sd).astype(np.float32))
    with torch.no_grad():
        logit = module.eval()(x).reshape(len(x)).double().numpy()
    return 1.0 / (1.0 + np.exp(-(a * logit + b)))


def test_the_converted_sequence_model_reproduces_the_torch_probability() -> None:
    data, module, _ = _d03_bundle()
    bundle = OnnxLoader().load_from_bytes(data)
    fresh = _windows(40, seed=77)
    assert np.allclose(bundle.predict_windows(fresh), _torch_probability(module, fresh), atol=1e-5)
    assert bundle.sequence_length == T and bundle.latency_ms > 0


def test_a_flat_mlp_converts_too() -> None:
    torch.manual_seed(1)
    module = torch.nn.Sequential(torch.nn.Linear(4, 8), torch.nn.ReLU(), torch.nn.Linear(8, 1))
    means, stds = _stats()
    windows = _windows(10, sequence=False)
    data = export_torch_module(
        module, model_id="D01_test", version="1.0.0", architecture="d01_mlp", feature_names=NAMES,
        feature_set="tabular_bar_v1", sequence_length=1, feature_means=means, feature_stds=stds,
        calibration={"a": 1.0, "b": 0.0}, parity_windows=windows, source_sha256="cd" * 32,
    )
    bundle = OnnxLoader().load_from_bytes(data)
    mu = np.array([means[n] for n in NAMES])
    sd = np.array([stds[n] for n in NAMES])
    with torch.no_grad():
        expected = torch.sigmoid(module.eval()(torch.from_numpy(((windows - mu) / sd).astype(np.float32)))).numpy()
    assert np.allclose(bundle.predict_windows(windows), expected.reshape(-1), atol=1e-5)
    assert bundle.predict_proba(pd.DataFrame(windows, columns=NAMES)).shape == (10,)


def test_one_window_of_rows_gives_one_probability() -> None:
    data, _, windows = _d03_bundle()
    bundle = OnnxLoader().load_from_bytes(data)
    one = bundle.predict_proba(pd.DataFrame(windows[0], columns=NAMES))
    assert one.shape == (1,) and np.isclose(one[0], bundle.predict_windows(windows[:1])[0])
    with pytest.raises(ValueError, match="SEQUENCE_LENGTH_MISMATCH"):
        bundle.predict_proba(pd.DataFrame(windows[0][:-1], columns=NAMES))


def test_the_bundle_carries_the_conversion_provenance_and_no_pickle() -> None:
    data, _, _ = _d03_bundle()
    doc = json.loads(data)
    prov = doc["provenance"]
    assert prov["source_sha256"] == "ab" * 32 and prov["architecture"] == "d03_resnet_lstm"
    assert {"torch_version", "onnx_version", "opset", "exporter"} <= set(prov)
    assert b"pickle" not in data.lower()
    assert base64.b64decode(doc["onnx_b64"])[:2] != b"PK"


def test_tampered_graph_bytes_are_rejected_before_the_runtime_sees_them(monkeypatch) -> None:
    data, _, _ = _d03_bundle()
    doc = json.loads(data)
    raw = bytearray(base64.b64decode(doc["onnx_b64"]))
    raw[len(raw) // 2] ^= 0x01
    doc["onnx_b64"] = base64.b64encode(bytes(raw)).decode()
    import onnxruntime as ort

    opened: list[int] = []
    monkeypatch.setattr(ort, "InferenceSession", lambda *a, **k: opened.append(1))
    with pytest.raises(OnnxBundleIntegrityError, match="ONNX_CHECKSUM_MISMATCH"):
        OnnxLoader().load_from_bytes(seal(doc))
    assert opened == []


def test_a_change_to_the_scaling_or_calibration_is_rejected() -> None:
    data, _, _ = _d03_bundle()
    doc = json.loads(data)
    doc["calibration"]["a"] = 9.0
    with pytest.raises(OnnxBundleIntegrityError, match="BUNDLE_CHECKSUM_MISMATCH"):
        OnnxLoader().load_from_bytes(json.dumps(doc).encode())


def test_a_resealed_calibration_change_is_caught_by_parity() -> None:
    data, _, _ = _d03_bundle()
    doc = json.loads(data)
    doc["calibration"]["b"] = 3.0
    with pytest.raises(OnnxParityFailedError, match="PARITY_FAILED"):
        OnnxLoader().load_from_bytes(seal(doc))


@pytest.mark.parametrize(
    "mutation",
    [
        lambda d: d.update(format="onnx_pickle"),
        lambda d: d.update(schema_version="0"),
        lambda d: d.update(sequence_length=0),
        lambda d: d.update(sequence_length=100000),
        lambda d: d["provenance"].pop("source_sha256"),
        lambda d: d["preprocessing"]["stds"].update(f_a=0.0),
        lambda d: d.update(feature_names=["f_a", "f_a", "f_c", "f_d"]),
        lambda d: d.update(onnx_b64="not base64 !!"),
        lambda d: d["parity"].update(windows=[]),
    ],
)
def test_malformed_bundles_are_refused(mutation) -> None:
    data, _, _ = _d03_bundle()
    doc = json.loads(data)
    mutation(doc)
    with pytest.raises((OnnxBundleIntegrityError, OnnxParityFailedError)):
        OnnxLoader().load_from_bytes(seal(doc))


def test_a_graph_that_is_not_onnx_is_refused_with_a_reason() -> None:
    import hashlib

    data, _, _ = _d03_bundle()
    doc = json.loads(data)
    junk = b"this is not an onnx graph"
    doc["onnx_b64"] = base64.b64encode(junk).decode()
    doc["onnx_sha256"] = hashlib.sha256(junk).hexdigest()
    with pytest.raises(OnnxBundleIntegrityError, match="ONNX_GRAPH_REFUSED"):
        OnnxLoader().load_from_bytes(seal(doc))


def test_the_registry_serves_every_deep_architecture_through_the_loader(tmp_path) -> None:
    assert "onnx_v1" in LOADER_ALLOWLIST
    for arch in ("d01_mlp", "d02_tcn", "d03_resnet_lstm", "d04_itransformer"):
        assert ARCHITECTURE_LOADERS[arch] == "onnx_v1"
    data, module, windows = _d03_bundle()
    registry = ModelRegistry(tmp_path / "models")
    bundle_ref = registry.put_bytes(data, kind="model", artifact_id="D03_test_bundle", version="1.0.0")
    ref = registry.register(
        ModelManifest(
            model_id="D03_test", architecture="d03_resnet_lstm", version="1.0.0", artifact_refs=(bundle_ref,),
            ordered_feature_schema=tuple(NAMES), universe=("btc_idr",),
            runtime_requirements={"onnxruntime": "1", "feature_set": "tabular_bar_v1"},
        )
    )
    predictor = registry.load_verified(ref)
    assert predictor.sequence_length == T
    prob = predictor.predict_proba(
        FeatureFrame(feature_names=tuple(NAMES), rows=tuple(tuple(map(float, r)) for r in windows[0]))
    ).probabilities
    assert prob[0] == pytest.approx(_torch_probability(module, windows[:1])[0], abs=1e-5)
    entry = next(e for e in registry.list_models() if e.model_id == "D03_test")
    assert entry.verified and entry.compatible and entry.runtime_eligible


def test_a_host_without_onnxruntime_blocks_with_a_named_reason_but_still_lists_the_model(tmp_path, monkeypatch) -> None:
    data, _, _ = _d03_bundle()
    registry = ModelRegistry(tmp_path / "models")
    bundle_ref = registry.put_bytes(data, kind="model", artifact_id="D03_nort_bundle", version="1.0.0")
    ref = registry.register(
        ModelManifest(
            model_id="D03_nort", architecture="d03_resnet_lstm", version="1.0.0", artifact_refs=(bundle_ref,),
            ordered_feature_schema=tuple(NAMES), universe=("btc_idr",),
            runtime_requirements={"onnxruntime": "1"},
        )
    )
    monkeypatch.setattr(registry_module, "check_onnxruntime_availability", lambda: False)
    with pytest.raises(RuntimeBlockedError, match="ONNXRUNTIME_UNAVAILABLE"):
        registry.load_verified(ref)
    entry = next(e for e in registry.list_models() if e.model_id == "D03_nort")
    assert entry.registered and not entry.runtime_eligible and "ONNXRUNTIME_UNAVAILABLE" in entry.reason


def test_a_manifest_architecture_must_agree_with_the_graph_provenance(tmp_path) -> None:
    data, _, _ = _d03_bundle()
    registry = ModelRegistry(tmp_path / "models")
    bundle_ref = registry.put_bytes(data, kind="model", artifact_id="D04_wrong_bundle", version="1.0.0")
    ref = registry.register(
        ModelManifest(
            model_id="D04_wrong", architecture="d04_itransformer", version="1.0.0", artifact_refs=(bundle_ref,),
            ordered_feature_schema=tuple(NAMES), universe=("btc_idr",),
        )
    )
    from indodax_lab.models.registry import ModelManifestInvalidError

    with pytest.raises(ModelManifestInvalidError, match="BUNDLE_KIND_MISMATCH"):
        registry.load_verified(ref)


def test_the_weight_hash_is_stable_and_changes_with_the_weights() -> None:
    from indodax_lab.models.onnx_export import state_dict_sha256

    a, b = _d03(), _d03()
    assert state_dict_sha256(a) == state_dict_sha256(b)  # same seed, same weights
    with torch.no_grad():
        next(iter(b.parameters())).add_(1e-3)
    assert state_dict_sha256(a) != state_dict_sha256(b)


def test_a_graph_with_a_custom_operator_domain_is_refused() -> None:
    onnx = pytest.importorskip("onnx")
    from onnx import TensorProto, helper

    from indodax_lab.models.onnx_bundle import OnnxBundleIntegrityError, check_graph

    node = helper.make_node("Foo", ["x"], ["y"], domain="evil.example")
    graph = helper.make_graph(
        [node],
        "g",
        [helper.make_tensor_value_info("x", TensorProto.FLOAT, [1])],
        [helper.make_tensor_value_info("y", TensorProto.FLOAT, [1])],
    )
    model = helper.make_model(graph, opset_imports=[helper.make_opsetid("evil.example", 1)])
    with pytest.raises(OnnxBundleIntegrityError, match="custom operator"):
        check_graph(model.SerializeToString())
    assert onnx is not None
