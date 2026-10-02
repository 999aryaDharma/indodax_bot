"""Read-only inventory of what exists on disk versus what the governed registries hold.

Strategies come from `configs/strategies/*_v1.yaml`; trained artifacts from `models/artifacts`.
Nothing here loads, unpickles or executes an artifact: it lists identity, a byte hash of each file
and the metrics the exporter wrote, and states plainly why an entry is not runnable yet.
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Iterable
from pathlib import Path
from typing import Any

import yaml

from indodax_lab.strategies.registry import component_id_for_strategy

WEIGHT_SUFFIXES = (".pt", ".ubj", ".pkl", ".joblib", ".npz")
# The governed model registry loads exactly one pinned, non-pickle format.
GOVERNED_MODEL_FORMAT = "portable_bundle_json_v2"


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def read_strategy_catalog(
    config_dir: Path, registered_component_ids: Iterable[str]
) -> list[dict[str, Any]]:
    registered = set(registered_component_ids)
    rows: list[dict[str, Any]] = []
    for path in sorted(Path(config_dir).glob("*_v1.yaml")):
        try:
            spec = yaml.safe_load(path.read_text(encoding="utf-8"))
            component = str(spec["strategy_id"])
        except Exception as exc:
            rows.append(
                {"strategy_id": path.stem, "state": "INVALID", "reason": type(exc).__name__}
            )
            continue
        try:
            component_id_for_strategy(component)
            executable = True
        except ValueError:
            executable = False
        if component in registered:
            state, reason = "REGISTERED", None
        elif executable:
            state, reason = (
                "EXECUTABLE_NOT_REGISTERED",
                "implementation exists but no strategy manifest is published",
            )
        else:
            state, reason = (
                "CATALOG_ONLY",
                "no approved built-in implementation in the Research runtime",
            )
        rows.append(
            {
                "strategy_id": component,
                "family": spec.get("family"),
                "universe_tier": spec.get("universe_tier"),
                "timeframes": spec.get("timeframes", []),
                "status": spec.get("status"),
                "description": spec.get("description"),
                "state": state,
                "reason": reason,
            }
        )
    return rows


def _model_identity(stem: str) -> tuple[str, str | None]:
    parts = stem.split("_")
    return parts[0].upper(), next(
        (f"{a}_{b}" for a, b in zip(parts, parts[1:], strict=False) if b == "idr"), None
    )


def read_model_catalog(
    artifact_dir: Path, registered_model_ids: Iterable[str]
) -> list[dict[str, Any]]:
    registered = set(registered_model_ids)
    rows: list[dict[str, Any]] = []
    directory = Path(artifact_dir)
    if not directory.is_dir():
        return rows
    for meta_path in sorted(directory.glob("*.json")):
        stem = meta_path.stem
        try:
            meta = json.loads(meta_path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        weights = [
            path for path in sorted(directory.glob(f"{stem}.*")) if path.suffix in WEIGHT_SUFFIXES
        ]
        model_id, pair = _model_identity(stem)
        metrics = meta.get("test_metrics_2025_oos") or meta.get("oos_2025") or {}
        auc = metrics.get("auc_roc", metrics.get("auc"))
        if model_id in registered:
            state, reason = "REGISTERED", None
        elif weights:
            state = "TRAINED_NOT_REGISTERED"
            reason = (
                f"weights are {weights[0].suffix} files; the governed registry loads only "
                f"{GOVERNED_MODEL_FORMAT} (no pickle, no framework checkpoints)"
            )
        else:
            state = "TRAINED_NOT_REGISTERED"
            reason = (
                f"exporter wrote metrics only; no {GOVERNED_MODEL_FORMAT} weights bundle exists"
            )
        rows.append(
            {
                "model_id": model_id,
                "artifact": stem,
                "pair": pair,
                "oos_auc": auc,
                "calibrated": "calibration" in meta,
                "exported_at_utc": meta.get("exported_at_utc"),
                "files": [
                    {"name": path.name, "sha256": _sha256(path), "bytes": path.stat().st_size}
                    for path in weights
                ],
                "state": state,
                "reason": reason,
            }
        )
    return rows
