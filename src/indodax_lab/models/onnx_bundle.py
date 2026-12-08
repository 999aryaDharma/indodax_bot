"""`onnx_v1`: a deep model as an ONNX graph derived from its training checkpoint (ADR-015).

Deep models are trained on the training host and converted there. The bundle is one canonical JSON
document holding the ONNX bytes (base64), the scaling the model was trained with, the Platt
calibration applied to the graph's logit, the conversion provenance (source checkpoint hash, torch,
onnx and opset versions) and reference windows with the SOURCE framework's own probabilities.

Loading verifies the document hash, then the graph hash, then opens the graph with the CPU-only
ONNX Runtime (single-threaded, no memory arena) and replays the reference windows: a drift larger
than the declared tolerance refuses the bundle (`PARITY_FAILED`). The measured per-decision latency
is kept so a host can refuse a model that exceeds its inference budget.

ONNX Runtime is imported lazily: a host without it can register and list the model but not run it.
"""

from __future__ import annotations

import base64
import hashlib
import json
import math
import time
from collections.abc import Mapping, Sequence
from typing import Any

import numpy as np
import pandas as pd

FORMAT_ID = "onnx_v1"
SCHEMA_VERSION = "1.0.0"
DEFAULT_PARITY_TOLERANCE = 1e-4
REQUIRED_PROVENANCE = (
    "architecture",
    "source_sha256",
    "torch_version",
    "onnx_version",
    "opset",
    "exporter",
)
_MAX_ONNX_BYTES = 128 * 1024 * 1024
_MAX_SEQUENCE = 512
_MAX_GRAPH_NODES = 2000
_ALLOWED_OP_DOMAINS = frozenset({"", "ai.onnx"})


class OnnxBundleIntegrityError(ValueError):
    """The bundle is malformed, tampered with or not the declared format."""


class OnnxParityFailedError(ValueError):
    """The loaded graph does not reproduce the reference windows shipped with it."""


class OnnxUnavailableError(RuntimeError):
    """ONNX Runtime is not importable on this host."""


def check_onnxruntime_availability() -> bool:
    try:
        import onnxruntime  # noqa: F401
    except Exception:
        return False
    return True


def _canonical(value: Any) -> bytes:
    return json.dumps(
        value, sort_keys=True, separators=(",", ":"), ensure_ascii=True, allow_nan=False
    ).encode("utf-8")


def _content_hash(doc: Mapping[str, Any]) -> str:
    return hashlib.sha256(_canonical({k: v for k, v in doc.items() if k != "bundle_hash"})).hexdigest()


def seal(doc: Mapping[str, Any]) -> bytes:
    body = {k: v for k, v in doc.items() if k != "bundle_hash"}
    body["bundle_hash"] = _content_hash(body)
    return _canonical(body)


def _finite(value: Any, what: str) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
        raise OnnxBundleIntegrityError(f"FINITE_VALUE_REQUIRED:{what}")
    return float(value)


def build_onnx_bundle(
    *,
    model_id: str,
    version: str,
    feature_names: Sequence[str],
    feature_set: str,
    sequence_length: int,
    onnx_bytes: bytes,
    feature_means: Mapping[str, float],
    feature_stds: Mapping[str, float],
    calibration: Mapping[str, float],
    parity_windows: np.ndarray,
    reference_probabilities: Sequence[float],
    provenance: Mapping[str, Any],
    parity_tolerance: float = DEFAULT_PARITY_TOLERANCE,
) -> bytes:
    names = list(feature_names)
    doc = {
        "format": FORMAT_ID,
        "schema_version": SCHEMA_VERSION,
        "model_id": model_id,
        "version": version,
        "feature_names": names,
        "feature_set": feature_set,
        "sequence_length": int(sequence_length),
        "preprocessing": {
            "mode": "standardize",
            "means": {n: float(feature_means[n]) for n in names},
            "stds": {n: float(feature_stds[n]) for n in names},
        },
        "calibration": {"method": "platt", "a": float(calibration["a"]), "b": float(calibration["b"])},
        "onnx_b64": base64.b64encode(onnx_bytes).decode("ascii"),
        "onnx_sha256": hashlib.sha256(onnx_bytes).hexdigest(),
        "provenance": dict(provenance),
        "parity": {
            "windows": np.asarray(parity_windows, dtype=np.float64).tolist(),
            "expected": [float(v) for v in reference_probabilities],
            "tolerance": float(parity_tolerance),
        },
    }
    return seal(doc)


class OnnxBundle:
    """A verified deep model: scaling -> ONNX graph logit -> Platt calibration."""

    # The loader replays reference vectors shipped inside the bundle before returning it.
    parity_checked = True

    def __init__(self, doc: Mapping[str, Any], session: Any) -> None:
        self.model_id: str = doc["model_id"]
        self.version: str = doc["version"]
        self.feature_names: list[str] = list(doc["feature_names"])
        self.feature_set: str = doc["feature_set"]
        self.sequence_length: int = int(doc["sequence_length"])
        self.provenance: dict[str, Any] = dict(doc["provenance"])
        self.bundle_hash: str = doc["bundle_hash"]
        self.latency_ms: float = 0.0
        self.graph_check: str = "NOT_RUN"
        self._session = session
        self._input = session.get_inputs()[0].name
        pre = doc["preprocessing"]
        self._means = np.array([pre["means"][n] for n in self.feature_names], dtype=np.float64)
        self._stds = np.array([pre["stds"][n] for n in self.feature_names], dtype=np.float64)
        self._a = float(doc["calibration"]["a"])
        self._b = float(doc["calibration"]["b"])

    def predict_windows(self, windows: np.ndarray) -> np.ndarray:
        """Probabilities for ``windows`` of shape (n, T, C), or (n, C) when T == 1."""
        arr = np.asarray(windows, dtype=np.float64)
        expected_ndim = 2 if self.sequence_length == 1 else 3
        if arr.ndim != expected_ndim or arr.shape[-1] != len(self.feature_names):
            raise ValueError(f"WINDOW_SHAPE_INVALID: got {arr.shape}")
        if self.sequence_length > 1 and arr.shape[1] != self.sequence_length:
            raise ValueError(
                f"SEQUENCE_LENGTH_MISMATCH: needs {self.sequence_length} rows, got {arr.shape[1]}"
            )
        if not np.isfinite(arr).all():
            raise ValueError("NON_FINITE_VALUE_REQUIRED: feature values must be finite")
        scaled = ((arr - self._means) / self._stds).astype(np.float32)
        logit = self._session.run(None, {self._input: scaled})[0].reshape(len(scaled)).astype(np.float64)
        return 1.0 / (1.0 + np.exp(-np.clip(self._a * logit + self._b, -50.0, 50.0)))

    def predict_proba(self, X: pd.DataFrame) -> np.ndarray:
        """One sequence (``sequence_length`` rows, oldest first) gives one probability; a flat
        model (T == 1) gives one probability per row."""
        missing = [f for f in self.feature_names if f not in X.columns]
        if missing:
            raise ValueError(f"MISSING_FEATURES: Input DataFrame is missing: {missing}")
        rows = X[self.feature_names].to_numpy(dtype=np.float64)
        if self.sequence_length == 1:
            return self.predict_windows(rows)
        if len(rows) != self.sequence_length:
            raise ValueError(
                f"SEQUENCE_LENGTH_MISMATCH: needs {self.sequence_length} rows, got {len(rows)}"
            )
        return self.predict_windows(rows[np.newaxis, :, :])


def check_graph(onnx_bytes: bytes) -> str:
    """Refuse graphs that reach outside the bytes or run custom operators (needs `onnx` to inspect).

    Returns "CHECKED" or "SKIPPED_ONNX_UNAVAILABLE": a host with only ONNX Runtime still relies on
    the hash, the CPU-only provider and the parity replay, and says so.
    """
    try:
        import onnx
    except Exception:
        return "SKIPPED_ONNX_UNAVAILABLE"
    try:
        model = onnx.load_model_from_string(onnx_bytes)
    except Exception as exc:
        raise OnnxBundleIntegrityError(f"ONNX_GRAPH_REFUSED: {type(exc).__name__}: {exc}") from exc
    graph = model.graph
    if len(graph.node) > _MAX_GRAPH_NODES:
        raise OnnxBundleIntegrityError(f"ONNX_GRAPH_REFUSED: {len(graph.node)} nodes exceeds the cap")
    for tensor in graph.initializer:
        if tensor.data_location == onnx.TensorProto.EXTERNAL or tensor.external_data:
            raise OnnxBundleIntegrityError(
                f"ONNX_GRAPH_REFUSED: initializer {tensor.name!r} reads external data"
            )
    domains = {node.domain for node in graph.node} | {imp.domain for imp in model.opset_import}
    foreign = sorted(domains - _ALLOWED_OP_DOMAINS)
    if foreign:
        raise OnnxBundleIntegrityError(f"ONNX_GRAPH_REFUSED: custom operator domains {foreign}")
    return "CHECKED"


class OnnxLoader:
    """Guarded deserialization of an `onnx_v1` document."""

    def load_from_bytes(self, data: bytes) -> OnnxBundle:
        try:
            doc = json.loads(
                data.decode("utf-8"),
                parse_constant=lambda value: (_ for _ in ()).throw(
                    ValueError(f"FINITE_VALUE_REQUIRED: invalid JSON constant {value}")
                ),
            )
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise OnnxBundleIntegrityError(f"BUNDLE_NOT_JSON: {exc}") from exc
        if not isinstance(doc, dict):
            raise OnnxBundleIntegrityError("BUNDLE_OBJECT_REQUIRED")
        if doc.get("format") != FORMAT_ID:
            raise OnnxBundleIntegrityError(f"BUNDLE_FORMAT_UNSUPPORTED: {doc.get('format')!r}")
        if doc.get("schema_version") != SCHEMA_VERSION:
            raise OnnxBundleIntegrityError(f"SCHEMA_VERSION_UNSUPPORTED: {doc.get('schema_version')!r}")
        if doc.get("bundle_hash") != _content_hash(doc):
            raise OnnxBundleIntegrityError("BUNDLE_CHECKSUM_MISMATCH: document hash does not match")

        names = doc.get("feature_names")
        if (
            not isinstance(names, list)
            or not names
            or len(set(names)) != len(names)
            or not all(isinstance(n, str) and n for n in names)
        ):
            raise OnnxBundleIntegrityError("FEATURE_SCHEMA_INVALID: names must be unique, non-empty strings")
        if not isinstance(doc.get("feature_set"), str) or not doc["feature_set"]:
            raise OnnxBundleIntegrityError("FEATURE_SET_REQUIRED")
        sequence_length = doc.get("sequence_length")
        if isinstance(sequence_length, bool) or not isinstance(sequence_length, int) or not 1 <= sequence_length <= _MAX_SEQUENCE:
            raise OnnxBundleIntegrityError("SEQUENCE_LENGTH_INVALID")
        pre = doc.get("preprocessing") or {}
        if pre.get("mode") != "standardize":
            raise OnnxBundleIntegrityError("PREPROCESSING_UNSUPPORTED: only standardize is replayable")
        for n in names:
            _finite(pre.get("means", {}).get(n), f"preprocessing.means.{n}")
            if _finite(pre.get("stds", {}).get(n), f"preprocessing.stds.{n}") <= 0:
                raise OnnxBundleIntegrityError(f"FINITE_VALUE_REQUIRED:preprocessing.stds.{n} must be > 0")
        cal = doc.get("calibration") or {}
        _finite(cal.get("a"), "calibration.a")
        _finite(cal.get("b"), "calibration.b")
        prov = doc.get("provenance") or {}
        absent = [key for key in REQUIRED_PROVENANCE if key not in prov]
        if absent:
            raise OnnxBundleIntegrityError(f"PROVENANCE_REQUIRED: conversion provenance lacks {absent}")

        try:
            onnx_bytes = base64.b64decode(doc["onnx_b64"], validate=True)
        except Exception as exc:
            raise OnnxBundleIntegrityError(f"ONNX_ENCODING_INVALID: {exc}") from exc
        if not 0 < len(onnx_bytes) <= _MAX_ONNX_BYTES:
            raise OnnxBundleIntegrityError("ONNX_SIZE_INVALID")
        if hashlib.sha256(onnx_bytes).hexdigest() != doc.get("onnx_sha256"):
            raise OnnxBundleIntegrityError("ONNX_CHECKSUM_MISMATCH: graph bytes do not match their hash")

        graph_check = check_graph(onnx_bytes)
        if not check_onnxruntime_availability():
            raise OnnxUnavailableError("ONNXRUNTIME_UNAVAILABLE")
        import onnxruntime as ort

        ort.disable_telemetry_events()  # a trading host sends nothing to the library's vendor
        options = ort.SessionOptions()
        options.intra_op_num_threads = 1
        options.inter_op_num_threads = 1
        options.enable_cpu_mem_arena = False
        options.enable_mem_pattern = False
        try:
            session = ort.InferenceSession(onnx_bytes, options, providers=["CPUExecutionProvider"])
        except Exception as exc:
            raise OnnxBundleIntegrityError(f"ONNX_GRAPH_REFUSED: {type(exc).__name__}: {exc}") from exc
        bundle = OnnxBundle(doc, session)
        bundle.graph_check = graph_check

        parity = doc.get("parity") or {}
        windows = np.asarray(parity.get("windows") or [], dtype=np.float64)
        expected = np.asarray(parity.get("expected") or [], dtype=np.float64)
        tolerance = _finite(parity.get("tolerance"), "parity.tolerance")
        shape_ok = (
            windows.ndim == (2 if sequence_length == 1 else 3)
            and windows.shape[0] > 0
            and windows.shape[-1] == len(names)
            and len(expected) == len(windows)
        )
        if not shape_ok:
            raise OnnxBundleIntegrityError("PARITY_VECTORS_REQUIRED: reference windows are missing or malformed")
        got = bundle.predict_windows(windows)
        worst = float(np.max(np.abs(got - expected)))
        if not worst <= tolerance:
            raise OnnxParityFailedError(
                f"PARITY_FAILED: reference windows differ by {worst:.3e} (tolerance {tolerance:.1e})"
            )
        samples = []
        for window in windows[: min(len(windows), 8)]:
            started = time.perf_counter()
            bundle.predict_windows(window[np.newaxis, ...])
            samples.append((time.perf_counter() - started) * 1000.0)
        bundle.latency_ms = float(np.median(samples))
        return bundle
