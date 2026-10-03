"""Model veto gate (ADR-015): a registered model may remove technical entries, nothing else.

The gate sits between a technical strategy and sizing. For one decision it computes the model
features causally from the closed-bar window, asks each verified model for a probability and passes
the strategy's entry only when the (weighted) probability reaches the manifest threshold. A model
that cannot answer (warmup, unavailable feature, failing predictor) vetoes with a named reason; it
never degrades to a technical-only entry. Exits are not handled here and are never gated.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from typing import Any

from indodax_lab.contracts.identity import ArtifactRef
from indodax_lab.contracts.workbench import PipelineManifest
from indodax_lab.features.registry import FeatureRegistry, load_feature_registry
from indodax_lab.models.registry import FeatureFrame, ModelPredictor, ModelRegistry
from indodax_lab.runtime.feature_providers import (
    DEFAULT_FEATURE_SET,
    TABULAR_WINDOW,
    FeatureProvider,
    FeatureSetUnavailableError,
    provider_for,
)

# Default (tabular) causal window. Recursive indicators (EMA, ADX, ATR) reach the full-history
# training values only with a long window: measured max feature error 5e-2 at 60 bars, 7e-6 at 200,
# 2e-9 at 400. A model on a longer-memory feature set raises `ModelGate.window` itself.
GATE_WINDOW_BARS = TABULAR_WINDOW
# Technical strategies keep the window they were written for, so a gated run decides the same
# entries as the technical-only run and differs only by the veto.
TA_WINDOW_BARS = 50
VETO_THRESHOLD_KEY = "veto_threshold"
# Per-decision inference budget on the host that loads the model (measured when the bundle loads).
# The 4-core, 3.8 GB Research host has to fit this next to its other work (ADR-015).
INFERENCE_BUDGET_MS = 250.0

_DEFAULT_REGISTRY_PATH = (
    Path(__file__).resolve().parents[3] / "configs" / "features" / "tabular_bar_v1.yaml"
)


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


def feature_set_of(predictor: ModelPredictor) -> str:
    return predictor.manifest.runtime_requirements.get("feature_set", DEFAULT_FEATURE_SET)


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
        for predictor in self.predictors.values():
            bundle_set = getattr(predictor._bundle, "feature_set", None)  # noqa: SLF001
            if bundle_set is not None and bundle_set != feature_set_of(predictor):
                raise ModelGateError(
                    "FEATURE_SET_MISMATCH",
                    f"{predictor.model_id}: the manifest declares {feature_set_of(predictor)!r}, "
                    f"the bundle was built for {bundle_set!r}",
                )
        names_by_set: dict[str, list[str]] = {}
        for predictor in self.predictors.values():
            names = names_by_set.setdefault(feature_set_of(predictor), [])
            for name in predictor.manifest.ordered_feature_schema:
                if name not in names:
                    names.append(name)
        self._rows_needed: dict[str, int] = {}
        for predictor in self.predictors.values():
            feature_set = feature_set_of(predictor)
            self._rows_needed[feature_set] = max(
                self._rows_needed.get(feature_set, 1), predictor.sequence_length
            )
        try:
            self._providers: dict[str, FeatureProvider] = {
                feature_set: provider_for(feature_set, names, feature_registry)
                for feature_set, names in names_by_set.items()
            }
        except FeatureSetUnavailableError as exc:
            raise ModelGateError(exc.code, str(exc)) from exc
        required: list[str] = []
        for names in names_by_set.values():
            for name in names:
                if name not in required:
                    required.append(name)
        self.required_features = tuple(required)
        self.window = max(provider.window for provider in self._providers.values())

    @classmethod
    def build(
        cls,
        pipeline: PipelineManifest | None,
        models: ModelRegistry | None,
        refs: Sequence[ArtifactRef],
        feature_registry: FeatureRegistry | None = None,
        isolation: Any = None,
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
                f"models are declared but the pipeline has {len(gates)} gate_veto nodes "
                "(exactly one required)",
            )
        gate = gates[0]
        sources = [
            edge.source_node
            for edge in pipeline.edges
            if edge.target_node == gate.node_id and edge.target_port == "ProbabilityVector"
        ]
        params = dict(pipeline.ensemble_parameters)
        ref_by_node = {
            node.node_id: next((r for r in refs if r.id == node.node_id), None)
            for node in model_nodes
        }
        unresolved = sorted(name for name, ref in ref_by_node.items() if ref is None)
        if unresolved:
            raise ModelGateError(
                "RUNTIME_MODEL_GATE_MISSING", f"model nodes {unresolved} have no model reference"
            )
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
                f"declared models {sorted(ref_by_node)} are not all feeding the gate "
                f"({sorted(members)})",
            )
        if (
            isinstance(threshold, bool)
            or not isinstance(threshold, (int, float))
            or not 0 < threshold < 1
        ):
            raise ModelGateError(
                "RUNTIME_VETO_THRESHOLD_REQUIRED",
                f"gate {gate.node_id!r} needs a threshold in (0, 1) in the manifest",
            )
        bad_weights = [
            name
            for name in members
            if isinstance(weights.get(name), bool)
            or not isinstance(weights.get(name), (int, float))
            or not weights[name] >= 0
        ]
        if bad_weights or sum(weights.get(name, 0.0) for name in members) <= 0:
            raise ModelGateError(
                "RUNTIME_MODEL_GATE_MISSING",
                f"gate {gate.node_id!r} has no usable weight for {bad_weights or members}",
            )
        assert models is not None  # refs are only non-empty after _verify_models resolved them
        if isolation is None:
            predictors = {name: models.load_verified(ref_by_node[name]) for name in members}
        else:
            from indodax_lab.runtime.model_sandbox import isolate

            predictors = {}
            try:
                for name in members:
                    predictors[name] = isolate(models, ref_by_node[name], isolation)
            except Exception:
                for started in predictors.values():  # no worker may outlive a failed build
                    started.close()
                raise
        slow = [n for n, p in predictors.items() if p.latency_ms > INFERENCE_BUDGET_MS]
        if slow:
            cls._close_all(predictors)
            raise ModelGateError(
                "RUNTIME_MODEL_OVER_BUDGET",
                f"{slow} exceed the {INFERENCE_BUDGET_MS:g} ms per-decision inference budget on this host",
            )
        not_veto = [name for name, predictor in predictors.items() if not predictor.veto_capable]
        if not_veto:
            cls._close_all(predictors)
            raise ModelGateError(
                "RUNTIME_MODEL_NOT_A_VETO_INPUT",
                f"{not_veto} feed risk and sizing policies, not entry vetoes",
            )
        return cls(
            node_id=gate.node_id,
            predictors=predictors,
            weights=weights,
            threshold=float(threshold),
            feature_registry=feature_registry or default_feature_registry(),
        )

    @staticmethod
    def _close_all(predictors: Mapping[str, Any]) -> None:
        for predictor in predictors.values():
            closer = getattr(predictor, "close", None)
            if callable(closer):
                closer()

    def close(self) -> None:
        """Stop sandbox workers, if the models run in any."""
        for predictor in self.predictors.values():
            closer = getattr(predictor, "close", None)
            if callable(closer):
                closer()

    def isolation_report(self) -> list[dict[str, Any]]:
        """Latency, memory and kill counters of every sandboxed model (empty when in-process)."""
        return [p.describe() for p in self.predictors.values() if hasattr(p, "describe")]

    def evaluate(self, bars: Sequence[Any]) -> GateAudit:
        def veto(reason: str, probability: float | None = None, models: tuple = ()) -> GateAudit:
            return GateAudit(self.node_id, False, probability, self.threshold, reason, models)

        values: dict[str, list[dict[str, float]]] = {}
        for feature_set, provider in self._providers.items():
            try:
                computed, reason = provider.compute(bars, self._rows_needed[feature_set])
            except Exception as exc:  # a failing feature path blocks the entry, never passes it
                return veto(f"MODEL_GATE_BLOCKED:{type(exc).__name__}")
            if computed is None:
                return veto(reason or "MODEL_FEATURES_UNAVAILABLE")
            values[feature_set] = computed
        per_model: list[tuple[str, str, float]] = []
        try:
            for predictor in self.predictors.values():
                schema = tuple(predictor.manifest.ordered_feature_schema)
                history = values[feature_set_of(predictor)][-predictor.sequence_length :]
                frame = FeatureFrame(
                    feature_names=schema,
                    rows=tuple(tuple(row[n] for n in schema) for row in history),
                )
                per_model.append(
                    (
                        predictor.model_id,
                        predictor.manifest.version,
                        predictor.predict_proba(frame).probabilities[0],
                    )
                )
        except Exception as exc:
            return veto(f"MODEL_GATE_BLOCKED:{type(exc).__name__}", models=tuple(per_model))
        total = sum(self._weights[name] for name in self.predictors)
        probability = (
            sum(
                self._weights[name] * p
                for name, (_, _, p) in zip(self.predictors, per_model, strict=True)
            )
            / total
        )
        passed = probability >= self.threshold
        return GateAudit(
            self.node_id,
            passed,
            probability,
            self.threshold,
            None if passed else "VETOED",
            tuple(per_model),
        )
