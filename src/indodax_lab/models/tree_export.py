"""Export fitted scikit-learn tree ensembles to `tree_ensemble_json_v1` (training host only).

scikit-learn is imported by the callers (the trainers), never here, and never on a host that only
runs the bundle. Each exporter takes the source model's own predictions on the reference rows,
seals them into the bundle, and immediately loads the bundle back, so an exporter that disagrees
with scikit-learn fails at export time instead of on another host.
"""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any

import numpy as np

from indodax_lab.models.tree_bundle import (
    TreeEnsembleBundle,
    TreeEnsembleLoader,
    build_bundle,
)


def _tree(tree_: Any, value: np.ndarray, *, with_samples: bool = False) -> dict[str, Any]:
    out: dict[str, Any] = {
        "left": [int(v) for v in tree_.children_left],
        "right": [int(v) for v in tree_.children_right],
        "feature": [int(v) for v in tree_.feature],
        "threshold": [float(v) for v in tree_.threshold],
        "value": value.tolist(),
    }
    if with_samples:
        out["n_node_samples"] = [float(v) for v in tree_.n_node_samples]
    return out


def export_rf_classifier(
    clf: Any,
    *,
    model_id: str,
    version: str,
    feature_names: Sequence[str],
    feature_set: str,
    positive_classes: Sequence[Any],
    parity_rows: Sequence[Sequence[float]],
    provenance: dict[str, Any],
) -> bytes:
    classes = [c.item() if hasattr(c, "item") else c for c in clf.classes_]
    reference = clf.predict_proba(np.asarray(parity_rows, dtype=np.float64))
    data = build_bundle(
        model_id=model_id,
        version=version,
        kind="rf_classifier",
        feature_names=feature_names,
        feature_set=feature_set,
        trees=[_tree(est.tree_, est.tree_.value[:, 0, :]) for est in clf.estimators_],
        output={"classes": classes, "positive_classes": list(positive_classes)},
        extra={},
        parity_rows=parity_rows,
        reference=reference,
        provenance=provenance,
    )
    TreeEnsembleLoader().load_from_bytes(data)
    return data


def export_isolation_forest(
    clf: Any,
    *,
    threshold: float,
    model_id: str,
    version: str,
    feature_names: Sequence[str],
    feature_set: str,
    parity_rows: Sequence[Sequence[float]],
    provenance: dict[str, Any],
) -> bytes:
    rows = np.asarray(parity_rows, dtype=np.float64)
    reference = (-clf.score_samples(rows)).reshape(-1, 1)
    data = build_bundle(
        model_id=model_id,
        version=version,
        kind="isolation_forest",
        feature_names=feature_names,
        feature_set=feature_set,
        trees=[
            _tree(est.tree_, np.zeros((est.tree_.node_count, 1)), with_samples=True)
            for est in clf.estimators_
        ],
        output={"decision": "pass_when_anomaly_score_within_threshold"},
        extra={
            "isolation": {
                "max_samples": float(clf.max_samples_),
                "anomaly_threshold": float(threshold),
                "features": [[int(i) for i in feats] for feats in clf.estimators_features_],
            }
        },
        parity_rows=parity_rows,
        reference=reference,
        provenance=provenance,
    )
    TreeEnsembleLoader().load_from_bytes(data)
    return data


def export_gbr_quantile(
    lower: Any,
    upper: Any,
    *,
    model_id: str,
    version: str,
    feature_names: Sequence[str],
    feature_set: str,
    parity_rows: Sequence[Sequence[float]],
    provenance: dict[str, Any],
) -> bytes:
    if lower.learning_rate != upper.learning_rate:
        raise ValueError("GBR_LEARNING_RATE_MISMATCH: the interval pair must share one learning rate")
    rows = np.asarray(parity_rows, dtype=np.float64)
    low, up = lower.predict(rows), upper.predict(rows)
    reference = np.column_stack([np.minimum(low, up), np.maximum(low, up)])
    zero = np.zeros((1, len(feature_names)))

    def member(model: Any) -> dict[str, Any]:
        return {
            "init": float(model.init_.predict(zero)[0]),
            "trees": [
                _tree(stage[0].tree_, stage[0].tree_.value[:, 0, :]) for stage in model.estimators_
            ],
        }

    data = build_bundle(
        model_id=model_id,
        version=version,
        kind="gbr_quantile",
        feature_names=feature_names,
        feature_set=feature_set,
        trees=[],
        output={"decision": "risk_and_sizing_only"},
        extra={
            "gbr": {
                "learning_rate": float(lower.learning_rate),
                "members": {"lower": member(lower), "upper": member(upper)},
            }
        },
        parity_rows=parity_rows,
        reference=reference,
        provenance=provenance,
    )
    TreeEnsembleLoader().load_from_bytes(data)
    return data


def loaded(data: bytes) -> TreeEnsembleBundle:
    return TreeEnsembleLoader().load_from_bytes(data)


__all__ = [
    "export_gbr_quantile",
    "export_isolation_forest",
    "export_rf_classifier",
    "loaded",
]
