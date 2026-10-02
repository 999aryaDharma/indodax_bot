"""Model veto gate (ADR-015): a registered model may remove technical entries, nothing else.

The gate sits between a technical strategy and sizing. For one decision it computes the model
features causally from the closed-bar window, asks each verified model for a probability and passes
the strategy's entry only when the (weighted) probability reaches the manifest threshold. A model
that cannot answer (warmup, unavailable feature, failing predictor) vetoes with a named reason; it
never degrades to a technical-only entry. Exits are not handled here and are never gated.
"""

from __future__ import annotations

import math
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from typing import Any

import pandas as pd

from indodax_lab.contracts.identity import ArtifactRef
from indodax_lab.contracts.workbench import PipelineManifest
from indodax_lab.features.builder import build_feature_frame
from indodax_lab.features.registry import FeatureRegistry, load_feature_registry
from indodax_lab.models.registry import FeatureFrame, ModelPredictor, ModelRegistry

# Recursive indicators (EMA, ADX, ATR) reach the full-history training values only with a long
# window: measured max feature error 5e-2 at 60 bars, 7e-6 at 200, 2e-9 at 400.
GATE_WINDOW_BARS = 400
# Technical strategies keep the window they were written for, so a gated run decides the same
# entries as the technical-only run and differs only by the veto.
TA_WINDOW_BARS = 50
VETO_THRESHOLD_KEY = "veto_threshold"

_DEFAULT_REGISTRY_PATH = Path(__file__).resolve().parents[3] / "configs" / "features" / "tabular_bar_v1.yaml"


class ModelGateError(Exception):
    """Gate construction failed; the message starts with the reason code."""

    def __init__(self, code: str, detail: str) -> None:
        super().__init__(f"{code}: {detail}")
        self.code = code


@lru_cache(maxsize=1)
def default_feature_registry() -> FeatureRegistry:
    return load_feature_registry(_DEFAULT_REGISTRY_PATH).registry


@dataclass(frozen=True)
class GateAudit:
    """One gate decision, kept as evidence."""

    node_id: str
    passed: bool
    probability: float | None
    threshold: float
    reason: str | None
    models: tuple[tuple[str, str, float], ...] = ()


def _bars_frame(bars: Sequence[Any]) -> pd.DataFrame:
    # Availability is enforced by the runtime before the gate runs, so every window bar is
    # presented as available at its close; the feature builder then judges only the history.
    return pd.DataFrame(
        {
            "pair": [bar.pair for bar in bars],
            "open_time": [bar.open_time for bar in bars],
            "close_time": [bar.close_time for bar in bars],
            "open": [float(bar.open) for bar in bars],
            "high": [float(bar.high) for bar in bars],
            "low": [float(bar.low) for bar in bars],
            "close": [float(bar.close) for bar in bars],
            "base_volume": [float(bar.base_volume) for bar in bars],
            "quote_volume": [float(bar.quote_volume) for bar in bars],
            "is_closed": [True] * len(bars),
            "available_at": [bar.close_time for bar in bars],
        }
    )


class ModelGate:
    def __init__(
        self,
        *,
        node_id: str,
        predictors: Mapping[str, ModelPredictor],
        weights: Mapping[str, float],
        threshold: float,
        feature_registry: FeatureRegistry,
    ) -> None:
        self.node_id = node_id
        self.predictors = dict(predictors)
        self._weights = dict(weights)
        self.threshold = float(threshold)
        required: list[str] = []
        for predictor in self.predictors.values():
            for name in predictor.manifest.ordered_feature_schema:
                if name not in required:
                    required.append(name)
        self.required_features = tuple(required)
        known = {feature.name: feature for feature in feature_registry.features}
        missing = [name for name in self.required_features if name not in known]
        if missing:
            raise ModelGateError(
                "RUNTIME_MODEL_FEATURE_UNAVAILABLE",
                f"the feature registry cannot produce {missing} required by the declared models",
            )
        # Only the features the models read are computed: the gate runs on every candidate entry.
        self._registry = feature_registry.model_copy(
            update={"features": tuple(known[name] for name in self.required_features)}
        )

    @classmethod
    def build(
        cls,
        pipeline: PipelineManifest | None,
        models: ModelRegistry | None,
        refs: Sequence[ArtifactRef],
        feature_registry: FeatureRegistry | None = None,
    ) -> ModelGate | None:
        """Gate for a pipeline that declares models; ``None`` when it declares none."""
        if pipeline is None or not refs:
            return None
        nodes = {node.node_id: node for node in pipeline.nodes}
        model_nodes = [n for n in pipeline.nodes if n.kind in ("ml", "dl")]
        gates = [n for n in pipeline.nodes if n.kind == "gate_veto"]
        if len(gates) != 1:
            raise ModelGateError(
                "RUNTIME_MODEL_GATE_MISSING",
                f"models are declared but the pipeline has {len(gates)} gate_veto nodes (exactly one required)",
            )
        gate = gates[0]
        sources = [
            edge.source_node
            for edge in pipeline.edges
            if edge.target_node == gate.node_id and edge.target_port == "ProbabilityVector"
        ]
        params = dict(pipeline.ensemble_parameters)
        ref_by_node = {
            node.node_id: next((r for r in refs if r.id == node.node_id), None) for node in model_nodes
        }
        if len(sources) != 1:
            raise ModelGateError(
                "RUNTIME_MODEL_GATE_MISSING",
                f"gate {gate.node_id!r} must receive exactly one probability input, got {sources}",
            )
        source = nodes[sources[0]]
        if source.kind == "ensemble":
            members = list(params.get("inputs") or [])
            weights = {name: float(w) for name, w in dict(params.get("weights") or {}).items()}
            threshold = params.get("threshold")
        else:
            members = [source.node_id]
            weights = {source.node_id: 1.0}
            threshold = params.get(VETO_THRESHOLD_KEY)
        if set(members) != set(ref_by_node):
            raise ModelGateError(
                "RUNTIME_MODEL_GATE_MISSING",
                f"declared models {sorted(ref_by_node)} are not all feeding the gate ({sorted(members)})",
            )
        if isinstance(threshold, bool) or not isinstance(threshold, (int, float)) or not 0 < threshold < 1:
            raise ModelGateError(
                "RUNTIME_VETO_THRESHOLD_REQUIRED",
                f"gate {gate.node_id!r} needs a threshold in (0, 1) in the manifest",
            )
        assert models is not None  # refs are only non-empty after _verify_models resolved them
        predictors = {name: models.load_verified(ref_by_node[name]) for name in members}
        return cls(
            node_id=gate.node_id,
            predictors=predictors,
            weights=weights,
            threshold=float(threshold),
            feature_registry=feature_registry or default_feature_registry(),
        )

    def _features(self, bars: Sequence[Any]) -> tuple[dict[str, float] | None, str | None]:
        window = list(bars)[-GATE_WINDOW_BARS:]
        frame = build_feature_frame(
            _bars_frame(window), registry=self._registry, dataset_snapshot_id="runtime"
        )
        row = frame.iloc[-1]
        values = {name: float(row[name]) for name in self.required_features}
        if all(math.isfinite(v) for v in values.values()):
            return values, None
        codes = tuple(row["reason_codes"])
        if "INSUFFICIENT_LOOKBACK" in codes or "MISSING_REQUIRED_FEATURE" in codes:
            return None, "MODEL_FEATURES_WARMUP"
        return None, f"MODEL_FEATURES_UNAVAILABLE:{','.join(codes) or 'NON_FINITE'}"

    def evaluate(self, bars: Sequence[Any]) -> GateAudit:
        def veto(reason: str, probability: float | None = None, models: tuple = ()) -> GateAudit:
            return GateAudit(self.node_id, False, probability, self.threshold, reason, models)

        try:
            values, reason = self._features(bars)
        except Exception as exc:  # a failing feature path blocks the entry, never lets it through
            return veto(f"MODEL_GATE_BLOCKED:{type(exc).__name__}")
        if values is None:
            return veto(reason or "MODEL_FEATURES_UNAVAILABLE")
        per_model: list[tuple[str, str, float]] = []
        try:
            for predictor in self.predictors.values():
                schema = tuple(predictor.manifest.ordered_feature_schema)
                frame = FeatureFrame(
                    feature_names=schema, rows=(tuple(values[n] for n in schema),)
                )
                per_model.append(
                    (predictor.model_id, predictor.manifest.version, predictor.predict_proba(frame).probabilities[0])
                )
        except Exception as exc:
            return veto(f"MODEL_GATE_BLOCKED:{type(exc).__name__}", models=tuple(per_model))
        total = sum(self._weights[name] for name in self.predictors)
        probability = sum(
            self._weights[name] * p for name, (_, _, p) in zip(self.predictors, per_model, strict=True)
        ) / total
        passed = probability >= self.threshold
        return GateAudit(
            self.node_id, passed, probability, self.threshold, None if passed else "VETOED", tuple(per_model)
        )
