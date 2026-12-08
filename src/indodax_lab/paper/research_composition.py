"""Compose a shadow `AgentFactory` whose agents run the strategy their candidate was packaged with.

The default factory behavior is a no-op, so an agent built without this only advances coverage.
Here each agent's behavior is resolved from the research root exactly as an experiment resolves
it: candidate (verified against its packaged lineage) → runtime plan → published pipeline →
registered strategy component → `CandidateRuntime.evaluate`. If any link is missing the agent
fails closed (`AGENT_BEHAVIOR_UNRESOLVED`); it never silently degrades to a no-op.

Research only: no credentials, no venue, no Production state.
"""

from __future__ import annotations

import os
from collections.abc import Callable, Mapping
from datetime import datetime
from decimal import Decimal
from pathlib import Path
from types import SimpleNamespace
from typing import Any

from indodax_lab.backtest.costs import OrderSide
from indodax_lab.contracts.identity import ArtifactRef
from indodax_lab.contracts.workbench import VerifiedRuntimePlan
from indodax_lab.evaluation.candidates import CandidateRegistry
from indodax_lab.execution.simulator_venue import SimulatorVenueAdapter
from indodax_lab.models.registry import ModelRegistry
from indodax_lab.paper.agents import AgentError, AgentFactory
from indodax_lab.pipelines.registry import PipelineService
from indodax_lab.runtime.candidate import CandidateRuntime
from indodax_lab.runtime.model_sandbox import policy_from_env
from indodax_lab.strategies.registry import StrategyRegistry, component_id_for_strategy
from indodax_lab.strategies.store import StrategyService, StrategyStore

STRATEGY_CONFIG_DIR = Path("configs/strategies")


class PlanDirectory:
    """Resolve a verified runtime plan by its reference from `<root>/runtime_plans/*.json`."""

    def __init__(self, directory: Path) -> None:
        self._directory = Path(directory)

    def __call__(self, ref: ArtifactRef) -> VerifiedRuntimePlan:
        for path in sorted(self._directory.glob("*.json")):
            plan = VerifiedRuntimePlan.model_validate_json(path.read_text(encoding="utf-8"))
            if (
                plan.plan_digest == ref.sha256
                and plan.plan.plan_id == ref.id
                and plan.plan.version == ref.version
            ):
                return plan
        raise KeyError(f"RUNTIME_PLAN_NOT_FOUND:{ref.id}:{ref.version}")


def strategy_resolver(
    strategy_service: StrategyService, config_dir: Path = STRATEGY_CONFIG_DIR
) -> Callable[[ArtifactRef], Any]:
    """Resolve a strategy manifest ref to its allowlisted built-in implementation."""
    registry = StrategyRegistry()

    def resolve(ref: ArtifactRef) -> Any:
        manifest = strategy_service.store.get(ref)
        component = component_id_for_strategy(manifest.strategy_id)
        spec = registry.load_specification_from_yaml(Path(config_dir) / f"{component}_v1.yaml")
        return registry.register_builtin(spec)

    return resolve


class CandidateBehaviorResolver:
    """`behavior_resolver` for `AgentFactory`; bind the factory after constructing both."""

    def __init__(
        self,
        *,
        candidates: CandidateRegistry,
        pipelines: PipelineService,
        plan_resolver: Callable[[ArtifactRef], VerifiedRuntimePlan],
        strategies: Callable[[ArtifactRef], Any],
        models: ModelRegistry,
        model_isolation: Any = None,
        context_provider: Callable[[str], Any] | None = None,
    ) -> None:
        self._candidates = candidates
        self._pipelines = pipelines
        self._plans = plan_resolver
        self._strategies = strategies
        self._models = models
        # Long-lived agents run models in a worker process under a deadline and a memory ceiling.
        self._model_isolation = model_isolation
        # Causal regime / MTF / first-seen context grown from the feed's closed bars (E1).
        self._context_provider = context_provider
        self._factory: AgentFactory | None = None

    @property
    def candidates(self) -> CandidateRegistry:
        return self._candidates

    def plan_of(self, candidate_ref: ArtifactRef) -> VerifiedRuntimePlan:
        """The verified runtime plan a candidate pins (its feature names select the context)."""
        return self._plans(self._candidates.verify(candidate_ref).candidate.runtime_plan_ref)

    def bind(self, factory: AgentFactory) -> None:
        self._factory = factory

    def runtime_for(self, candidate_ref: ArtifactRef, **context: Any) -> CandidateRuntime:
        """The verified candidate's runtime; ``context`` is a provider or a replay's context."""
        verified = self._candidates.verify(candidate_ref)
        plan = self._plans(verified.candidate.runtime_plan_ref)
        pipeline = self._pipelines.store.get_published(verified.candidate.pipeline_ref)
        return CandidateRuntime.load(
            verified,
            plan=plan,
            pipeline=pipeline,
            strategy_resolver=self._strategies,
            models=self._models,
            model_isolation=self._model_isolation,
            **context,
        )

    def __call__(self, agent_id: str) -> Callable[[Any, Any], tuple]:
        if self._factory is None:
            raise AgentError(f"AGENT_BEHAVIOR_UNRESOLVED:{agent_id}:FACTORY_NOT_BOUND")
        try:
            record = self._factory.get(agent_id)
            runtime = self.runtime_for(
                record.candidate_ref, context_provider=self._context_provider
            )
        except Exception as exc:  # noqa: BLE001 - every unresolved link must fail closed, typed
            raise AgentError(
                f"AGENT_BEHAVIOR_UNRESOLVED:{agent_id}:{type(exc).__name__}"
            ) from exc

        def evaluate(event: Any, state: Any) -> tuple:
            return tuple(runtime.evaluate(event, state))

        evaluate.runtime = runtime  # type: ignore[attr-defined]  # inspectable, e.g. by tests
        return evaluate


def artifact_bytes_resolver(
    pipelines: PipelineService, strategy_service: StrategyService
) -> Callable[[ArtifactRef], bytes]:
    """The candidate lineage resolver of a research root: published bytes, never objects.

    Packaging and every later `verify` must hash the same bytes, so the server and the shadow
    feed share this one resolver.
    """

    def artifact_bytes(ref: ArtifactRef) -> bytes:
        if ref.kind in ("pipeline", "pipeline_manifest"):
            return pipelines.store.get_published(ref).model_dump_json().encode("utf-8")
        if ref.kind == "strategy_manifest":
            return strategy_service.store.get(ref).model_dump_json().encode("utf-8")
        return b"{}"

    return artifact_bytes


def research_resolver(
    research_root: Path | str,
    *,
    clock: Callable[[], datetime] | None = None,
    config_dir: Path = STRATEGY_CONFIG_DIR,
    candidates: CandidateRegistry | None = None,
    context_provider: Callable[[str], Any] | None = None,
) -> CandidateBehaviorResolver:
    """Candidate → runtime resolution of a research root (agents, Portfolio Shadow replays)."""
    root = Path(research_root)
    strategy_service = StrategyService(StrategyStore(root / "strategies.sqlite"))
    models = ModelRegistry(root / "models")
    pipelines = PipelineService(root / "pipelines.sqlite", strategy_service, models)

    if candidates is None:
        candidates = CandidateRegistry(
            root / "candidates",
            artifact_resolver=artifact_bytes_resolver(pipelines, strategy_service),
            clock=clock,
        )
    return CandidateBehaviorResolver(
        candidates=candidates,
        pipelines=pipelines,
        plan_resolver=PlanDirectory(root / "runtime_plans"),
        strategies=strategy_resolver(strategy_service, config_dir),
        models=models,
        model_isolation=policy_from_env(os.environ),
        context_provider=context_provider,
    )


def build_agent_factory(
    research_root: Path | str,
    *,
    clock: Callable[[], datetime] | None = None,
    config_dir: Path = STRATEGY_CONFIG_DIR,
    candidates: CandidateRegistry | None = None,
    context_provider: Callable[[str], Any] | None = None,
    fee_rates: Mapping[OrderSide, Decimal] | None = None,
    book: Callable[[str], Any] | None = None,
) -> AgentFactory:
    """The agent factory of a research root, with candidate-resolved strategy behavior."""
    root = Path(research_root)
    resolver = research_resolver(
        root,
        clock=clock,
        config_dir=config_dir,
        candidates=candidates,
        context_provider=context_provider,
    )
    candidates = resolver.candidates

    def bind_candidate(ref: ArtifactRef) -> Any:
        verified = candidates.verify(ref)
        # The kernel binds state to the runtime plan digest, which the candidate pins.
        return SimpleNamespace(
            candidate_digest=verified.candidate_digest,
            plan_digest=verified.candidate.runtime_plan_ref.sha256,
        )

    factory = AgentFactory(
        root / "agents",
        candidate_resolver=bind_candidate,
        behavior_resolver=resolver,
        clock=clock,
        fee_rates=fee_rates,
        # With a public book, live fills pay the spread and depth (measured slippage).
        venue_factory=None if book is None else (lambda _agent: SimulatorVenueAdapter(book=book)),
    )
    resolver.bind(factory)
    return factory
