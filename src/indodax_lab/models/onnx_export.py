"""Convert a trained torch module to an `onnx_v1` bundle (training host only; ADR-015).

The reference probabilities in the bundle come from the torch module itself, run on the same
standardized windows, so the conversion is proven against its source at export time (the bundle is
loaded back before it is returned) and on every host that later loads it.
"""

from __future__ import annotations

import hashlib
import io
from collections.abc import Mapping, Sequence
from typing import Any

import numpy as np

from indodax_lab.models.dl.checkpoint import require_torch
from indodax_lab.models.onnx_bundle import OnnxLoader, build_onnx_bundle

DEFAULT_OPSET = 17


def file_sha256(path: Any) -> str:
    return hashlib.sha256(open(path, "rb").read()).hexdigest()


def state_dict_sha256(module: Any) -> str:
    """Hash of a module's weights (names, shapes, dtypes and raw bytes), independent of pickling."""
    digest = hashlib.sha256()
    for name, tensor in sorted(module.state_dict().items()):
        array = tensor.detach().cpu().contiguous().numpy()
        digest.update(f"{name}|{array.dtype}|{array.shape}|".encode())
        digest.update(array.tobytes())
    return digest.hexdigest()


def export_torch_module(
    module: Any,
    *,
    model_id: str,
    version: str,
    architecture: str,
    feature_names: Sequence[str],
    feature_set: str,
    sequence_length: int,
    feature_means: Mapping[str, float],
    feature_stds: Mapping[str, float],
    calibration: Mapping[str, float],
    parity_windows: np.ndarray,
    source_sha256: str,
    opset: int = DEFAULT_OPSET,
) -> bytes:
    torch = require_torch()
    import onnx

    names = list(feature_names)
    windows = np.asarray(parity_windows, dtype=np.float64)
    means = np.array([feature_means[n] for n in names])
    stds = np.array([feature_stds[n] for n in names])
    scaled = torch.from_numpy(((windows - means) / stds).astype(np.float32))

    module = module.eval()
    with torch.no_grad():
        logits = module(scaled).reshape(len(scaled)).double().numpy()
    reference = 1.0 / (1.0 + np.exp(-np.clip(float(calibration["a"]) * logits + float(calibration["b"]), -50, 50)))

    example = scaled[:1]
    buffer = io.BytesIO()
    torch.onnx.export(
        module,
        example,
        buffer,
        input_names=["x"],
        output_names=["logit"],
        dynamic_axes={"x": {0: "n"}, "logit": {0: "n"}},
        opset_version=opset,
        dynamo=False,
    )
    onnx_bytes = buffer.getvalue()
    data = build_onnx_bundle(
        model_id=model_id,
        version=version,
        feature_names=names,
        feature_set=feature_set,
        sequence_length=sequence_length,
        onnx_bytes=onnx_bytes,
        feature_means=feature_means,
        feature_stds=feature_stds,
        calibration=calibration,
        parity_windows=windows,
        reference_probabilities=reference,
        provenance={
            "architecture": architecture,
            "source_sha256": source_sha256,
            "torch_version": torch.__version__,
            "onnx_version": onnx.__version__,
            "opset": opset,
            "exporter": "torch.onnx.export(dynamo=False)",
        },
    )
    OnnxLoader().load_from_bytes(data)  # the conversion must reproduce its source before it ships
    return data
