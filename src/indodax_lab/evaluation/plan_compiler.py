"""Compile a published pipeline and a dataset into a verified runtime plan.

The experiment service runs a `VerifiedRuntimePlan`, not a pipeline. This is the step that was
missing between composing a pipeline and running it: it pins the byte hashes of every artifact the
run will read and records the feature schema the runtime must reproduce. It only accepts what the
Research runtime can actually execute today (one built-in technical strategy); anything else is
refused with a reason instead of producing a plan that fails later.
"""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
from typing import Any

from indodax_lab.contracts.identity import ArtifactRef, canonical_bytes
from indodax_lab.contracts.workbench import (
    RuntimePlan,
    VerifiedRuntimePlan,
    verify_runtime_plan_bytes,
)
from indodax_lab.runtime.candidate import _C02_FEATURE_COLUMNS, _C07_FEATURE_COLUMNS
from indodax_lab.strategies.registry import component_id_for_strategy

FEATURES_BY_COMPONENT: dict[str, tuple[str, ...]] = {
    "C07": tuple(dict.fromkeys(_C07_FEATURE_COLUMNS)),
    "C02": tuple(dict.fromkeys(_C02_FEATURE_COLUMNS)),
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
    ) -> None:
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
        others = [ref.kind for ref in components if ref.kind != "strategy_manifest"]
        if others:
            raise PlanCompilationError(
                f"COMPONENT_NOT_EXECUTABLE:{','.join(sorted(set(others)))}: the Research runtime "
                "runs technical strategies only; model components are not executable yet"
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

        plan = RuntimePlan(
            plan_id=f"plan_{pipeline.pipeline_id}_{dataset_ref.sha256[:8]}_{seed}",
            version="1.0.0",
            universe=(dataset.pair,),
            timeframe=dataset.timeframe,
            dataset_refs=(dataset_ref,),
            pipeline_ref=pipeline_ref,
            feature_schema_hash=strategy.required_feature_schema_hash,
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
