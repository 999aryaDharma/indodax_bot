"""Compile a published pipeline and a dataset into a verified runtime plan.

The experiment service runs a `VerifiedRuntimePlan`, not a pipeline. This is the step that was
missing between composing a pipeline and running it: it pins the byte hashes of every artifact the
run will read and records the feature schema the runtime must reproduce. It only accepts what the
Research runtime can actually execute today (one built-in technical strategy, optionally gated by
registered models that can only veto its entries, ADR-015); anything else is refused with a reason
instead of producing a plan that fails later.
"""

from __future__ import annotations

import hashlib
from collections.abc import Callable
from pathlib import Path
from typing import Any

from indodax_lab.contracts.identity import ArtifactRef, canonical_bytes
from indodax_lab.contracts.workbench import (
    RuntimePlan,
    VerifiedRuntimePlan,
    verify_runtime_plan_bytes,
)
from indodax_lab.backtest.feature_replay import STRATEGY_FEATURE_COLUMNS
from indodax_lab.runtime.candidate import _C02_FEATURE_COLUMNS, _C07_FEATURE_COLUMNS
from indodax_lab.runtime.model_gate import ModelGate, ModelGateError, default_feature_registry
from indodax_lab.strategies.registry import component_id_for_strategy

FEATURES_BY_COMPONENT: dict[str, tuple[str, ...]] = {
    "C07": tuple(dict.fromkeys(_C07_FEATURE_COLUMNS)),
    "C10": tuple(dict.fromkeys(_C07_FEATURE_COLUMNS)),
    "C13": tuple(dict.fromkeys(_C07_FEATURE_COLUMNS)),
    "C02": tuple(dict.fromkeys(_C02_FEATURE_COLUMNS)),
    **{component: tuple(columns) for component, columns in STRATEGY_FEATURE_COLUMNS.items()},
}
POLICY_FIELDS = (
    "sizing_policy_ref",
    "exit_policy_ref",
    "risk_policy_ref",
    "cost_policy_ref",
    "execution_policy_ref",
)


class PlanCompilationError(ValueError):
    """The composition cannot be turned into a runnable plan; the message is the reason."""


class RuntimePlanCompiler:
    def __init__(
        self,
        *,
        pipeline_lookup: Callable[[ArtifactRef], Any],
        dataset_lookup: Callable[[ArtifactRef], Any],
        strategy_lookup: Callable[[ArtifactRef], Any],
        policy_bytes: Callable[[ArtifactRef], bytes | None],
        plans_dir: Path,
        git_sha: str,
        environment_digest: str,
        models: Any | None = None,
    ) -> None:
        self._models = models
        self._pipeline = pipeline_lookup
        self._dataset = dataset_lookup
        self._strategy = strategy_lookup
        self._policy_bytes = policy_bytes
        self._plans_dir = Path(plans_dir)
        self._git_sha = git_sha
        self._environment_digest = environment_digest

    def compile(
        self, pipeline_ref: ArtifactRef, dataset_ref: ArtifactRef, seed: int
    ) -> VerifiedRuntimePlan:
        try:
            pipeline = self._pipeline(pipeline_ref)
        except Exception as exc:
            raise PlanCompilationError(f"PIPELINE_NOT_PUBLISHED:{type(exc).__name__}") from exc
        try:
            dataset = self._dataset(dataset_ref)
        except Exception as exc:
            raise PlanCompilationError(f"DATASET_NOT_REGISTERED:{type(exc).__name__}") from exc

        components = list(pipeline.component_refs)
        strategies = [ref for ref in components if ref.kind == "strategy_manifest"]
        model_refs = [ref for ref in components if ref.kind == "model"]
        others = [
            ref.kind for ref in components if ref.kind not in ("strategy_manifest", "model")
        ]
        if others or (model_refs and self._models is None):
            kinds = sorted(set(others) | ({"model"} if model_refs and self._models is None else set()))
            raise PlanCompilationError(
                f"COMPONENT_NOT_EXECUTABLE:{','.join(kinds)}: the Research runtime runs technical "
                "strategies, optionally gated by registered models, and nothing else"
            )
        if len(strategies) != 1:
            raise PlanCompilationError(f"EXACTLY_ONE_STRATEGY_REQUIRED:found {len(strategies)}")
        strategy_ref = strategies[0]
        strategy = self._strategy(strategy_ref)
        try:
            component = component_id_for_strategy(strategy.strategy_id)
        except ValueError as exc:
            raise PlanCompilationError(str(exc)) from exc
        features = FEATURES_BY_COMPONENT.get(component)
        if features is None:
            raise PlanCompilationError(f"STRATEGY_NOT_EXECUTABLE:{strategy.strategy_id}")

        allowed = pipeline.dataset_timeframe_constraints.get(dataset.pair)
        if allowed is None or dataset.timeframe not in allowed:
            raise PlanCompilationError(
                f"DATASET_NOT_ALLOWED_BY_PIPELINE:{dataset.pair}/{dataset.timeframe}"
            )
        if dataset.timeframe not in strategy.timeframe_constraints:
            raise PlanCompilationError(
                f"DATASET_TIMEFRAME_NOT_SUPPORTED_BY_STRATEGY:{dataset.timeframe}"
            )

        schema_hash = strategy.required_feature_schema_hash
        if model_refs:
            try:
                gate = ModelGate.build(pipeline, self._models, model_refs)
            except ModelGateError as exc:
                raise PlanCompilationError(str(exc)) from exc
            except Exception as exc:
                raise PlanCompilationError(f"MODEL_NOT_RUNNABLE:{type(exc).__name__}:{exc}") from exc
            assert gate is not None
            interval = default_feature_registry().decision_interval
            if dataset.timeframe != interval:
                raise PlanCompilationError(
                    f"MODEL_TIMEFRAME_MISMATCH:{dataset.timeframe} (model features are {interval})"
                )
            for name, predictor in gate.predictors.items():
                bound = predictor.manifest.runtime_requirements.get("base_strategy")
                if bound and bound.strip().upper() != component:
                    raise PlanCompilationError(
                        f"MODEL_BASE_STRATEGY_MISMATCH:{name} was trained on {bound} trade "
                        f"outcomes and cannot gate {component}"
                    )
                universe = {u.lower().replace("-", "_") for u in predictor.manifest.universe}
                if universe and dataset.pair not in universe:
                    raise PlanCompilationError(
                        f"MODEL_UNIVERSE_MISMATCH:{name} is trained for {sorted(universe)}, "
                        f"not {dataset.pair}"
                    )
            features = tuple(
                dict.fromkeys((*features, *gate.required_features))
            )
            schema_hash = hashlib.sha256(
                canonical_bytes({"version": "v1", "features": list(features)})
            ).hexdigest()

        plan = RuntimePlan(
            plan_id=f"plan_{pipeline.pipeline_id}_{dataset_ref.sha256[:8]}_{seed}",
            version="1.0.0",
            universe=(dataset.pair,),
            timeframe=dataset.timeframe,
            dataset_refs=(dataset_ref,),
            pipeline_ref=pipeline_ref,
            feature_schema_hash=schema_hash,
            ordered_feature_names=features,
            sizing_policy_ref=pipeline.sizing_policy_ref,
            exit_policy_ref=pipeline.exit_policy_ref,
            risk_policy_ref=pipeline.risk_policy_ref,
            cost_policy_ref=pipeline.cost_policy_ref,
            execution_policy_ref=pipeline.execution_policy_ref,
            git_sha=self._git_sha,
            environment_digest=self._environment_digest,
            seed=seed,
        )

        artifacts: dict[ArtifactRef, bytes] = {
            pipeline_ref: canonical_bytes(pipeline, exclude_audit=True),
            dataset_ref: canonical_bytes(dataset, exclude_audit=True),
            strategy_ref: canonical_bytes(strategy, exclude_audit=True),
        }
        for field in POLICY_FIELDS:
            ref = getattr(pipeline, field)
            data = self._policy_bytes(ref)
            if data is None:
                raise PlanCompilationError(f"POLICY_BYTES_UNAVAILABLE:{ref.kind}:{ref.id}")
            artifacts[ref] = data
        try:
            verified = verify_runtime_plan_bytes(plan, artifacts)
        except ValueError as exc:
            raise PlanCompilationError(str(exc)) from exc

        self._plans_dir.mkdir(parents=True, exist_ok=True)
        (self._plans_dir / f"{pipeline.pipeline_id}.json").write_text(
            verified.model_dump_json(indent=2), encoding="utf-8"
        )
        return verified
