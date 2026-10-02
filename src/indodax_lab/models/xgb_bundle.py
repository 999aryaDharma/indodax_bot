"""`xgboost_ubj_v1`: an XGBoost model as hash-verified native UBJSON bytes (ADR-015).

One self-contained canonical JSON document holds the native booster bytes (base64 of XGBoost's own
UBJSON format, never pickle/joblib), the per-feature scaling the model was trained with, the Platt
calibration, and reference vectors produced on the training host. Loading verifies, in order and
before XGBoost sees any bytes: the document hash, the booster byte hash; then it replays the
reference vectors and refuses the bundle when the answer drifts (`PARITY_FAILED`).

XGBoost is imported lazily so a host without it can still register and list the model; it is just
not runnable there (`check_xgboost_availability`).
"""

from __future__ import annotations

import base64
import hashlib
import json
import math
from collections.abc import Mapping, Sequence
from typing import Any

import numpy as np
import pandas as pd

FORMAT_ID = "xgboost_ubj_v1"
SCHEMA_VERSION = "1.0.0"
DEFAULT_PARITY_TOLERANCE = 1e-6
_MAX_UBJ_BYTES = 64 * 1024 * 1024


class BundleIntegrityError(ValueError):
    """The bundle is malformed, tampered with or not the declared format."""


class ParityFailedError(ValueError):
    """The loaded model does not reproduce the reference vectors shipped with it."""


class XgboostUnavailableError(RuntimeError):
    """XGBoost is not importable on this host."""


def check_xgboost_availability() -> bool:
    try:
        import xgboost  # noqa: F401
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
    """Serialize a bundle document with its content hash recomputed."""
    body = {k: v for k, v in doc.items() if k != "bundle_hash"}
    body["bundle_hash"] = _content_hash(body)
    return _canonical(body)


def _finite(value: Any, what: str) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
        raise BundleIntegrityError(f"FINITE_VALUE_REQUIRED:{what}")
    return float(value)


def _predict(
    booster: Any,
    rows: np.ndarray,
    means: np.ndarray,
    stds: np.ndarray,
    a: float,
    b: float,
) -> np.ndarray:
    import xgboost as xgb

    scaled = ((rows - means) / stds).astype(np.float32)
    margin = booster.predict(xgb.DMatrix(scaled), output_margin=True).astype(np.float64)
    logits = np.clip(a * margin + b, -50.0, 50.0)
    return 1.0 / (1.0 + np.exp(-logits))


def build_xgboost_bundle(
    *,
    model_id: str,
    version: str,
    feature_names: Sequence[str],
    feature_set: str,
    ubj_bytes: bytes,
    feature_means: Mapping[str, float],
    feature_stds: Mapping[str, float],
    calibration: Mapping[str, Any],
    parity_rows: Sequence[Sequence[float]],
    provenance: Mapping[str, Any],
    parity_tolerance: float = DEFAULT_PARITY_TOLERANCE,
) -> bytes:
    """Build a bundle on the training host; the reference vectors come from the native booster."""
    import xgboost as xgb

    names = list(feature_names)
    booster = xgb.Booster()
    booster.load_model(bytearray(ubj_bytes))
    means = np.array([feature_means[n] for n in names], dtype=np.float64)
    stds = np.array([feature_stds[n] for n in names], dtype=np.float64)
    rows = np.asarray(parity_rows, dtype=np.float64)
    expected = _predict(booster, rows, means, stds, float(calibration["a"]), float(calibration["b"]))
    doc = {
        "format": FORMAT_ID,
        "schema_version": SCHEMA_VERSION,
        "model_id": model_id,
        "version": version,
        "feature_names": names,
        "feature_set": feature_set,
        "preprocessing": {
            "mode": "standardize",
            "means": {n: float(feature_means[n]) for n in names},
            "stds": {n: float(feature_stds[n]) for n in names},
        },
        "calibration": {k: (float(v) if k in ("a", "b") else v) for k, v in dict(calibration).items()},
        "xgboost_version": xgb.__version__,
        "ubj_b64": base64.b64encode(ubj_bytes).decode("ascii"),
        "ubj_sha256": hashlib.sha256(ubj_bytes).hexdigest(),
        "parity": {
            "rows": [[float(v) for v in row] for row in rows.tolist()],
            "expected": [float(v) for v in expected],
            "tolerance": float(parity_tolerance),
        },
        "provenance": dict(provenance),
    }
    return seal(doc)


class XgboostUbjBundle:
    """A verified, loaded model: scaling -> native booster margin -> Platt calibration."""

    # The loader replays reference vectors shipped inside the bundle before returning it.
    parity_checked = True

    def __init__(self, doc: Mapping[str, Any], booster: Any) -> None:
        self.model_id: str = doc["model_id"]
        self.version: str = doc["version"]
        self.feature_names: list[str] = list(doc["feature_names"])
        self.feature_set: str = doc["feature_set"]
        self.provenance: dict[str, Any] = dict(doc["provenance"])
        self.bundle_hash: str = doc["bundle_hash"]
        self._booster = booster
        pre = doc["preprocessing"]
        self._means = np.array([pre["means"][n] for n in self.feature_names], dtype=np.float64)
        self._stds = np.array([pre["stds"][n] for n in self.feature_names], dtype=np.float64)
        self._a = float(doc["calibration"]["a"])
        self._b = float(doc["calibration"]["b"])

    def predict_proba(self, X: pd.DataFrame) -> np.ndarray:
        missing = [f for f in self.feature_names if f not in X.columns]
        if missing:
            raise ValueError(f"MISSING_FEATURES: Input DataFrame is missing: {missing}")
        rows = X[self.feature_names].to_numpy(dtype=np.float64)
        if not np.isfinite(rows).all():
            raise ValueError("NON_FINITE_VALUE_REQUIRED: feature values must be finite")
        return _predict(self._booster, rows, self._means, self._stds, self._a, self._b)


class XgboostUbjLoader:
    """Guarded deserialization of an `xgboost_ubj_v1` document."""

    def load_from_bytes(self, data: bytes) -> XgboostUbjBundle:
        try:
            doc = json.loads(
                data.decode("utf-8"),
                parse_constant=lambda value: (_ for _ in ()).throw(
                    ValueError(f"FINITE_VALUE_REQUIRED: invalid JSON constant {value}")
                ),
            )
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise BundleIntegrityError(f"BUNDLE_NOT_JSON: {exc}") from exc
        if not isinstance(doc, dict):
            raise BundleIntegrityError("BUNDLE_OBJECT_REQUIRED")
        if doc.get("format") != FORMAT_ID:
            raise BundleIntegrityError(f"BUNDLE_FORMAT_UNSUPPORTED: {doc.get('format')!r}")
        if doc.get("schema_version") != SCHEMA_VERSION:
            raise BundleIntegrityError(f"SCHEMA_VERSION_UNSUPPORTED: {doc.get('schema_version')!r}")
        if doc.get("bundle_hash") != _content_hash(doc):
            raise BundleIntegrityError("BUNDLE_CHECKSUM_MISMATCH: document hash does not match")

        names = doc.get("feature_names")
        if (
            not isinstance(names, list)
            or not names
            or len(set(names)) != len(names)
            or not all(isinstance(n, str) and n for n in names)
        ):
            raise BundleIntegrityError("FEATURE_SCHEMA_INVALID: names must be unique, non-empty strings")
        pre = doc.get("preprocessing") or {}
        if pre.get("mode") != "standardize":
            raise BundleIntegrityError("PREPROCESSING_UNSUPPORTED: only standardize is replayable")
        for n in names:
            _finite(pre.get("means", {}).get(n), f"preprocessing.means.{n}")
            if _finite(pre.get("stds", {}).get(n), f"preprocessing.stds.{n}") <= 0:
                raise BundleIntegrityError(f"FINITE_VALUE_REQUIRED:preprocessing.stds.{n} must be > 0")
        cal = doc.get("calibration") or {}
        _finite(cal.get("a"), "calibration.a")
        _finite(cal.get("b"), "calibration.b")
        if not isinstance(doc.get("feature_set"), str) or not doc["feature_set"]:
            raise BundleIntegrityError("FEATURE_SET_REQUIRED")

        try:
            ubj = base64.b64decode(doc["ubj_b64"], validate=True)
        except Exception as exc:
            raise BundleIntegrityError(f"UBJ_ENCODING_INVALID: {exc}") from exc
        if len(ubj) > _MAX_UBJ_BYTES:
            raise BundleIntegrityError("UBJ_TOO_LARGE")
        if hashlib.sha256(ubj).hexdigest() != doc.get("ubj_sha256"):
            raise BundleIntegrityError("UBJ_CHECKSUM_MISMATCH: booster bytes do not match their hash")

        if not check_xgboost_availability():
            raise XgboostUnavailableError("XGBOOST_UNAVAILABLE")
        import xgboost as xgb

        booster = xgb.Booster()
        booster.load_model(bytearray(ubj))
        if booster.num_features() != len(names):
            raise BundleIntegrityError(
                f"FEATURE_COUNT_MISMATCH: booster has {booster.num_features()} features, bundle {len(names)}"
            )
        bundle = XgboostUbjBundle(doc, booster)

        parity = doc.get("parity") or {}
        rows = np.asarray(parity.get("rows") or [], dtype=np.float64)
        expected = np.asarray(parity.get("expected") or [], dtype=np.float64)
        tolerance = _finite(parity.get("tolerance"), "parity.tolerance")
        if rows.ndim != 2 or rows.shape[0] == 0 or rows.shape[1] != len(names) or len(expected) != len(rows):
            raise BundleIntegrityError("PARITY_VECTORS_REQUIRED: reference vectors are missing or malformed")
        got = bundle.predict_proba(pd.DataFrame(rows, columns=names))
        worst = float(np.max(np.abs(got - expected)))
        if not worst <= tolerance:
            raise ParityFailedError(
                f"PARITY_FAILED: reference vectors differ by {worst:.3e} (tolerance {tolerance:.1e})"
            )
        return bundle
