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

from indodax_lab.strategies.store import RUNNABLE_COMPONENTS

# Why a catalogued strategy cannot run in the bar-replay Research runtime today. Each names the
# missing input; none of them is guessed or defaulted.
BLOCKERS = {
    # Cross-pair: not in single-pair pipelines; runnable as shared-cash runs (ADR-016 slices 2-4).
    "C04": "ranks several pairs against each other: run it as a shared-cash run "
    "(python -m indodax_lab.cli.shared_cash), not in a single-pair pipeline",
    "C11": "allocates across pairs from cross-pair volatility: run it as a shared-cash run; its "
    "entries carry no stop, so the Production allocation policy refuses them",
    "C12": "ranks relative strength across pairs: run it as a shared-cash run "
    "(python -m indodax_lab.cli.shared_cash), not in a single-pair pipeline",
    # Wired (feature join, anchored daily table, fixed stop) but its targets need history from
    # the study's anchor, which no Workbench dataset or forward context loader provides.
    "C14": "C14_CONTEXT_DOES_NOT_REACH_ANCHOR: no runtime context loader reaches the study "
    "history anchor (btc/eth 2021-01-01, sol 2022-01-01), so C14 would abstain on every bar",
    "S01": "needs order-book depth and spread, which candles do not carry",
    "S04": "needs a level-5 order book and 10 s trade imbalance, which candles do not carry",
    "S05": "needs the bid/ask spread, which candles do not carry",
    "S07": "needs order-book depth and spread, which candles do not carry",
    "S08": "needs a level-5 order book, mid price and trade imbalance, which candles do not carry",
}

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
            spec = yaml.load(path.read_text(encoding="utf-8"), Loader=getattr(yaml, "CSafeLoader", yaml.SafeLoader))
            component = str(spec["strategy_id"])
        except Exception as exc:
            rows.append(
                {"strategy_id": path.stem, "state": "INVALID", "reason": type(exc).__name__}
            )
            continue
        executable = component in RUNNABLE_COMPONENTS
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
                BLOCKERS.get(component, "no approved built-in implementation in the Research runtime"),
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


_CONVERT_HINT = (
    "the converted bundle is registered by scripts/train_first_models.py "
    "(or installed from a model package)"
)


def _model_state(
    stem: str,
    full_id: str,
    weights: list[Path],
    registered: set[str],
    runnable: set[str],
) -> tuple[str, str | None]:
    if full_id in registered:
        if full_id in runnable:
            return "RUNNABLE", None
        return (
            "REGISTERED_NOT_RUNNABLE",
            "a runtime requirement of this model is unmet on this host (library, feature set "
            "or resource); see the Models registry entry for the exact reason",
        )
    suffixes = {path.suffix for path in weights}
    if ".ubj" in suffixes and stem.startswith("m02_xgboost_") and stem.endswith("_v2") and "omni" not in stem:
        return "CONVERTIBLE_NOT_REGISTERED", f"native XGBoost bytes with a full sidecar: {_CONVERT_HINT}"
    if ".ubj" in suffixes:
        return (
            "NOT_CONVERTED",
            "the artifact has no sidecar recording its feature order, scaling and calibration, "
            "so it cannot be replayed faithfully",
        )
    if ".pt" in suffixes:
        if stem.endswith("_v2") and not stem.endswith("_tuned_v2") and "_idr_" in stem:
            return (
                "NOT_CONVERTED",
                "a weights-only v2 checkpoint: its architecture and preprocessing are not recorded "
                "and the reported 2025 AUC could not be replicated from the repo's definitions, so "
                "it is not converted to onnx_v1. Train the repo's own D03 instead "
                "(scripts/train_first_models.py --dl)",
            )
        return (
            "NOT_CONVERTED",
            "a pickled checkpoint: the governed registry never unpickles model files",
        )
    return "NOT_CONVERTED", "no weights file is stored for this artifact"


def read_model_catalog(
    artifact_dir: Path,
    registered_model_ids: Iterable[str],
    runnable_model_ids: Iterable[str],
) -> list[dict[str, Any]]:
    """One row per model artifact on disk, with whether it is registered/runnable and why not.

    ``runnable_model_ids`` is required: a model is never assumed runnable.
    """
    registered = set(registered_model_ids)
    runnable = set(runnable_model_ids)
    rows: list[dict[str, Any]] = []
    directory = Path(artifact_dir)
    if not directory.is_dir():
        return rows
    stems = sorted(
        {path.stem for path in directory.glob("*.json")}
        | {path.stem for path in directory.iterdir() if path.suffix in WEIGHT_SUFFIXES}
    )
    for stem in stems:
        meta: dict[str, Any] = {}
        meta_path = directory / f"{stem}.json"
        if meta_path.is_file():
            try:
                meta = json.loads(meta_path.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                continue
        weights = [
            path for path in sorted(directory.glob(f"{stem}.*")) if path.suffix in WEIGHT_SUFFIXES
        ]
        if not meta and not weights:
            continue
        model_id, pair = _model_identity(stem)
        full_id = meta.get("model_id") if isinstance(meta.get("model_id"), str) else None
        full_id = full_id if full_id and "_" in full_id else (f"{model_id}_{pair}" if pair else model_id)
        metrics = meta.get("test_metrics_2025_oos") or meta.get("oos_2025") or {}
        auc = metrics.get("auc_roc", metrics.get("auc"))
        state, reason = _model_state(stem, full_id, weights, registered, runnable)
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
