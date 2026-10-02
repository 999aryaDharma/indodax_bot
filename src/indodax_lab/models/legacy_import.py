"""Convert the trained v2 XGBoost artifacts (`models/artifacts/m02_xgboost_<pair>_v2.{ubj,json}`)
into governed `xgboost_ubj_v1` bundles and register them (ADR-015).

Nothing is retrained and nothing is unpickled: the `.ubj` bytes are XGBoost's own format and are
carried verbatim; the sidecar JSON supplies the feature order, the scaling and the Platt
calibration the model was trained with. Reference vectors are produced from the native booster on
the conversion host so the loader can prove parity on every other host.
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Sequence
from pathlib import Path
from typing import Any

import numpy as np

from indodax_lab.contracts.identity import ArtifactRef
from indodax_lab.contracts.workbench import ModelManifest
from indodax_lab.models.registry import ModelRegistry
from indodax_lab.models.xgb_bundle import build_xgboost_bundle

LEGACY_FEATURE_SET = "legacy_shadow_v2"
LEGACY_VERSION = "2.0.0"
PARITY_ROWS = 16


class LegacyArtifactError(ValueError):
    """The legacy artifact cannot be converted; the message starts with the reason code."""


def _sidecar(path: Path) -> dict[str, Any]:
    try:
        meta = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise LegacyArtifactError(f"SIDECAR_UNREADABLE: {path.name}: {exc}") from exc
    needed = ("model_id", "pair", "feature_names", "feature_means", "feature_stds", "calibration")
    absent = [key for key in needed if key not in meta]
    if absent:
        raise LegacyArtifactError(
            f"NO_FEATURE_METADATA: {path.name} lacks {absent}; the model cannot be replayed "
            "without its feature order, scaling and calibration"
        )
    return meta


def parity_rows_from(
    meta: dict[str, Any], real_rows: Sequence[Sequence[float]] | None = None
) -> list[list[float]]:
    """Reference inputs: real feature rows when supplied, else a seeded draw around the training
    distribution (deterministic, so the same artifact always gets the same vectors)."""
    names = meta["feature_names"]
    if real_rows is not None and len(real_rows) >= PARITY_ROWS:
        return [list(map(float, row)) for row in list(real_rows)[-PARITY_ROWS:]]
    seed = int(hashlib.sha256(meta["model_id"].encode()).hexdigest()[:8], 16)
    rng = np.random.default_rng(seed)
    means = np.array([meta["feature_means"][n] for n in names])
    stds = np.array([meta["feature_stds"][n] for n in names])
    return (means + rng.normal(size=(PARITY_ROWS, len(names))) * stds).tolist()


def convert_m02(
    artifacts_dir: Path,
    pair: str,
    *,
    real_rows: Sequence[Sequence[float]] | None = None,
) -> tuple[bytes, ModelManifest, dict[str, Any]]:
    """Build the bundle bytes and the manifest (artifact ref filled in by `register_m02`)."""
    ubj_path = Path(artifacts_dir) / f"m02_xgboost_{pair}_v2.ubj"
    meta = _sidecar(Path(artifacts_dir) / f"m02_xgboost_{pair}_v2.json")
    if meta["pair"] != pair:
        raise LegacyArtifactError(f"PAIR_MISMATCH: sidecar is for {meta['pair']}, not {pair}")
    ubj = ubj_path.read_bytes()
    bundle = build_xgboost_bundle(
        model_id=meta["model_id"],
        version=LEGACY_VERSION,
        feature_names=meta["feature_names"],
        feature_set=LEGACY_FEATURE_SET,
        ubj_bytes=ubj,
        feature_means=meta["feature_means"],
        feature_stds=meta["feature_stds"],
        calibration={"method": "platt", **meta["calibration"]},
        parity_rows=parity_rows_from(meta, real_rows),
        provenance={
            "source": "legacy v2 artifact",
            "ubj_file": ubj_path.name,
            "ubj_sha256": hashlib.sha256(ubj).hexdigest(),
            "sidecar_sha256": hashlib.sha256(
                (Path(artifacts_dir) / f"m02_xgboost_{pair}_v2.json").read_bytes()
            ).hexdigest(),
            "oos_2025": meta.get("oos_2025"),
        },
    )
    return bundle, _manifest_stub(meta), meta


def _manifest_stub(meta: dict[str, Any]) -> ModelManifest:
    placeholder = ArtifactRef(kind="model", id="pending", version=LEGACY_VERSION, sha256="0" * 64)
    return ModelManifest(
        model_id=meta["model_id"],
        architecture="m02_xgboost",
        version=LEGACY_VERSION,
        artifact_refs=(placeholder,),
        ordered_feature_schema=tuple(meta["feature_names"]),
        universe=(meta["pair"],),
        runtime_requirements={"xgboost": "2", "feature_set": LEGACY_FEATURE_SET},
    )


def register_m02(
    registry: ModelRegistry,
    artifacts_dir: Path,
    pair: str,
    *,
    real_rows: Sequence[Sequence[float]] | None = None,
) -> ArtifactRef:
    """Convert and register one pair's M02; idempotent (same bytes give the same identity)."""
    bundle, stub, meta = convert_m02(artifacts_dir, pair, real_rows=real_rows)
    bundle_ref = registry.put_bytes(
        bundle, kind="model", artifact_id=f"{meta['model_id']}_bundle", version=LEGACY_VERSION
    )
    manifest = stub.model_copy(update={"artifact_refs": (bundle_ref,)})
    return registry.register(manifest)


def register_all_m02(
    registry: ModelRegistry, artifacts_dir: Path, pairs: Sequence[str]
) -> dict[str, ArtifactRef | str]:
    """Register every pair that converts; the rest map to the reason they could not."""
    result: dict[str, ArtifactRef | str] = {}
    for pair in pairs:
        try:
            result[pair] = register_m02(registry, artifacts_dir, pair)
        except (LegacyArtifactError, FileNotFoundError) as exc:
            result[pair] = str(exc)
    return result
