"""Development standalone server for Indodax Research Workbench (APP-04, APP-12).

Mounts durable SQLite services for:
- Datasets, Strategies, Models, and Pipelines
- Durable ExperimentService & SQLite job queue (when enable_experiments=True)
- Research Read Repository & Pipeline Draft Repository
- DurableExperimentAdapter
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import tempfile
from contextlib import asynccontextmanager
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path
from typing import Any

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

_ROOT_DIR = Path(__file__).resolve().parent.parent
_SRC_DIR = _ROOT_DIR / "src"
if str(_SRC_DIR) not in sys.path:
    sys.path.insert(0, str(_SRC_DIR))

from indodax_lab.data.dataset_registry import DatasetRegistry  # noqa: E402
from indodax_lab.evaluation.candidates import CandidateRegistry  # noqa: E402
from indodax_lab.evaluation.experiment_service import ExperimentService  # noqa: E402
from indodax_lab.evaluation.plan_compiler import RuntimePlanCompiler  # noqa: E402
from indodax_lab.evaluation.promotion_requests import PromotionService  # noqa: E402
from indodax_lab.models.registry import ModelRegistry  # noqa: E402
from indodax_lab.paper.portfolio_shadow import PortfolioShadowService  # noqa: E402
from indodax_lab.paper.tournament_service import TournamentService  # noqa: E402
from indodax_lab.pipelines.registry import PipelineService  # noqa: E402
from indodax_lab.strategies.store import StrategyService, StrategyStore  # noqa: E402
from indodax_lab.universe.scout import read_latest as read_scout_report  # noqa: E402
from indodax_lab.web.catalog_reader import read_model_catalog, read_strategy_catalog  # noqa: E402
from indodax_lab.web.factor_reader import read_feature_sets  # noqa: E402
from indodax_lab.web.fee_rates import resolve_fee_rates  # noqa: E402
from indodax_lab.web.research_api import (  # noqa: E402
    VALID_COLLECTIONS,
    PipelineDraftRepository,
    ResearchReadRepository,
    create_research_app,
)
from indodax_lab.web.research_services import (  # noqa: E402
    DurableAgentAdapter,
    DurableCandidateAdapter,
    DurableExperimentAdapter,
    DurablePortfolioShadowAdapter,
    DurablePromotionAdapter,
    DurableTournamentAdapter,
)

_POLICY_CONTENT = b'{"policy_version": "1.0.0", "active": true}'


def _placeholder_policy_bytes(ref: Any) -> bytes | None:
    """Local research policies are placeholders; only bytes that match the pinned hash are valid."""
    import hashlib

    return _POLICY_CONTENT if hashlib.sha256(_POLICY_CONTENT).hexdigest() == ref.sha256 else None


def _git_sha() -> str:
    import subprocess

    try:
        out = subprocess.run(
            ["git", "rev-parse", "HEAD"], capture_output=True, text=True, timeout=5, check=True
        )
        return out.stdout.strip()
    except Exception:
        return "0" * 40


def create_local_research_app(
    state_root: Path | None = None,
    enable_experiments: bool = False,
    enable_lifecycle: bool = False,
    recover_experiments: bool = True,
    queue_agent_writes: bool = False,
    seeded_evidence: bool = False,
) -> FastAPI:
    """``seeded_evidence`` loads hand-seeded ``tournaments/evidence.json`` (written by
    ``seed_local_research.py``): local demo only, never the deployed console."""
    if state_root is None:
        state_root = Path(tempfile.gettempdir()) / "indodax-local-app" / "research"
    root = Path(state_root).resolve()
    root.mkdir(parents=True, exist_ok=True)

    strategy_store = StrategyStore(root / "strategies.sqlite")
    strategy_service = StrategyService(strategy_store)
    model_registry = ModelRegistry(root / "models")
    pipeline_service = None

    try:
        pipeline_service = PipelineService(
            root / "pipelines.sqlite", strategy_service, model_registry
        )
        dataset_dir = (
            root / "datasets" if (root / "datasets").exists() else (root / "datasets.sqlite")
        )
        dataset_registry = DatasetRegistry(dataset_dir)

        plan_compiler = RuntimePlanCompiler(
            pipeline_lookup=lambda ref: pipeline_service.store.get_published(ref),
            dataset_lookup=lambda ref: dataset_registry.get(ref),
            strategy_lookup=lambda ref: strategy_service.store.get(ref),
            policy_bytes=_placeholder_policy_bytes,
            plans_dir=root / "runtime_plans",
            git_sha=_git_sha(),
            environment_digest="local-research",
            models=model_registry,
        )

        read_repo = ResearchReadRepository(
            dataset_registry=dataset_registry,
            strategy_service=strategy_service,
            model_registry=model_registry,
            pipeline_service=pipeline_service,
            service_backed=True,
            db_root=root,
        )
        draft_repo = PipelineDraftRepository(service=pipeline_service)

        experiment_adapter = None
        if enable_experiments:
            def _resolve_pipeline_or_plan(ref: Any) -> Any:
                plan_file = root / "runtime_plans" / f"{ref.id}.json"
                if plan_file.exists():
                    from indodax_lab.contracts.workbench import VerifiedRuntimePlan

                    return VerifiedRuntimePlan.model_validate_json(
                        plan_file.read_text(encoding="utf-8")
                    )
                return pipeline_service.store.get_published(ref)

            from indodax_lab.paper.research_composition import strategy_resolver

            resolve_strategy = strategy_resolver(strategy_service)

            def _runtime_dependencies(plan: Any) -> dict[str, Any]:
                # Dependencies only: the service adds the replay's causal regime/MTF/listing
                # context, which a whole candidate factory would drop (C07/C08/C10/S06 abstain).
                return {
                    "pipeline": pipeline_service.store.get_published(plan.plan.pipeline_ref),
                    "strategy_resolver": resolve_strategy,
                    "models": model_registry,
                }

            experiment_service = ExperimentService(
                run_root=root / "experiments",
                queue_path=root / "exp_queue.sqlite",
                clock=lambda: datetime.now(UTC),
                dataset_resolver=lambda ref: dataset_registry.get(ref),
                pipeline_resolver=_resolve_pipeline_or_plan,
                runtime_dependencies=_runtime_dependencies,
                policy_versions={"1.0.0"},
                dataset_registry=dataset_registry,
            )
            experiment_adapter = DurableExperimentAdapter(service=experiment_service)
            if recover_experiments:  # a read-only console must not resume orphaned runs
                experiment_adapter.recover_all_in_background()

        candidate_adapter = None
        agent_adapter = None
        tournament_adapter = None
        shadow_adapter = None
        promotion_adapter = None

        if enable_lifecycle:
            from indodax_lab.paper.research_composition import (
                artifact_bytes_resolver,
                build_agent_factory,
            )

            # One bytes resolver for packaging and every later verify (the shadow feed uses the
            # same one), and agents whose behavior resolves from their candidate.
            candidate_registry = CandidateRegistry(
                root / "candidates",
                artifact_resolver=artifact_bytes_resolver(pipeline_service, strategy_service),
                clock=lambda: datetime.now(UTC),
            )
            agent_factory = build_agent_factory(
                root, clock=lambda: datetime.now(UTC), candidates=candidate_registry
            )
            from indodax_lab.paper.agent_evidence import forward_evidence

            tournament_service = TournamentService(
                root / "tournaments",
                agent_factory=agent_factory,
                clock=lambda: datetime.now(UTC),
                evidence_source=lambda record: forward_evidence(
                    agent_factory._store_path(record.namespace), record.initial_cash
                ),
            )
            evidence_file = root / "tournaments" / "evidence.json"
            if seeded_evidence and evidence_file.exists():
                ev_data = json.loads(evidence_file.read_text(encoding="utf-8"))
                for aid, ev in ev_data.items():
                    net_ret = (
                        Decimal(str(ev["net_return"])) if ev.get("net_return") else None
                    )
                    max_dd = (
                        Decimal(str(ev["max_drawdown"])) if ev.get("max_drawdown") else None
                    )
                    tournament_service.record_agent_evidence(
                        aid,
                        candidate_digest=ev.get("candidate_digest"),
                        forward_days=ev.get("forward_days", 0),
                        closed_trades_count=ev.get("closed_trades_count", 0),
                        net_return=net_ret,
                        max_drawdown=max_dd,
                    )
            shadow_service = PortfolioShadowService(
                root=root / "portfolio_shadow",
                agent_factory=agent_factory,
                clock=lambda: datetime.now(UTC),
            )
            promotion_service = PromotionService(
                root / "promotions",
                clock=lambda: datetime.now(UTC),
                candidate_registry=candidate_registry,
            )

            candidate_adapter = DurableCandidateAdapter(candidate_registry)
            if queue_agent_writes:  # another process (the shadow feed) owns the agent stores
                from indodax_lab.paper.agent_requests import REQUESTS_DIR, QueuedAgentWrites

                agent_adapter = DurableAgentAdapter(
                    QueuedAgentWrites(agent_factory, root / "agents" / REQUESTS_DIR)
                )
            else:
                agent_adapter = DurableAgentAdapter(agent_factory)
            tournament_adapter = DurableTournamentAdapter(tournament_service)
            shadow_adapter = DurablePortfolioShadowAdapter(shadow_service)
            promotion_adapter = DurablePromotionAdapter(promotion_service)

            read_repo.candidate_adapter = candidate_adapter
            read_repo.agent_adapter = agent_adapter
            read_repo.tournament_adapter = tournament_adapter
            read_repo.shadow_adapter = shadow_adapter
            read_repo.promotion_adapter = promotion_adapter

        app = create_research_app(
            read_repo,
            draft_repo=draft_repo,
            experiment_adapter=experiment_adapter,
            candidate_adapter=candidate_adapter,
            agent_adapter=agent_adapter,
            tournament_adapter=tournament_adapter,
            shadow_adapter=shadow_adapter,
            promotion_adapter=promotion_adapter,
            plan_compiler=plan_compiler,
            factor_reader=lambda: read_feature_sets(
                _ROOT_DIR / "configs" / "features", _ROOT_DIR / "configs" / "factors",
                root / "factors",
            ),
            scout_reader=lambda: read_scout_report(root / "scout"),
            catalog_reader=lambda: {
                "strategies": read_strategy_catalog(
                    _ROOT_DIR / "configs" / "strategies",
                    {ref.id.rsplit("-", 1)[-1] for ref in strategy_service.store.list_published()},
                ),
                "models": read_model_catalog(
                    _ROOT_DIR / "models" / "artifacts",
                    {entry.model_id for entry in model_registry.list_models() if entry.registered},
                    {
                        entry.model_id
                        for entry in model_registry.list_models()
                        if entry.registered and entry.runtime_eligible
                    },
                ),
            },
            fee_resolver=lambda: resolve_fee_rates(_ROOT_DIR / "configs" / "costs" / "indodax_idr_v1.yaml"),
        )
    except Exception:
        if pipeline_service is not None:
            pipeline_service.store.close()
        strategy_store.close()
        raise

    app.state.research_root = str(root)

    @asynccontextmanager
    async def lifespan(_app):
        try:
            yield
        finally:
            if pipeline_service is not None:
                pipeline_service.store.close()
            strategy_store.close()

    app.router.lifespan_context = lifespan

    @app.middleware("http")
    async def require_owned_source(request: Request, call_next):
        parts = request.url.path.strip("/").split("/")
        if (
            len(parts) >= 2
            and parts[0] == "research"
            and parts[1] in VALID_COLLECTIONS - read_repo.catalog.collections
        ):
            if parts[1] in {"experiments", "backtests"} and enable_experiments:
                return await call_next(request)
            lifecycle_collections = {
                "candidates",
                "agents",
                "tournament",
                "portfolio-shadow",
                "promotions",
            }
            if parts[1] in lifecycle_collections and enable_lifecycle:
                return await call_next(request)
            return JSONResponse(status_code=503, content={"detail": "RESEARCH_SOURCE_UNAVAILABLE"})
        return await call_next(request)

    return app


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--port", type=int, default=int(os.environ.get("RESEARCH_API_PORT", "8101"))
    )
    parser.add_argument(
        "--state-root",
        type=Path,
        default=Path(tempfile.gettempdir()) / "indodax-local-app" / "research",
    )
    parser.add_argument(
        "--experiments",
        action="store_true",
        default=True,
        help="Enable durable experiment execution",
    )
    parser.add_argument(
        "--lifecycle",
        action="store_true",
        default=True,
        help="Enable durable research lifecycle adapters",
    )
    parser.add_argument(
        "--seed",
        action="store_true",
        default=False,
        help="Seed sample research data (strategies, datasets, pipelines, experiments, lifecycle)",
    )
    args = parser.parse_args()

    if args.seed:
        # `python scripts/x.py` puts scripts/ (not the repo root) first on sys.path.
        _ROOT_DIR = Path(__file__).resolve().parent.parent
        if str(_ROOT_DIR) not in sys.path:
            sys.path.insert(0, str(_ROOT_DIR))
        from scripts.seed_local_research import seed_research_workspace

        seed_research_workspace(args.state_root)

    import uvicorn

    print(f"Starting local Research Workbench server on http://127.0.0.1:{args.port} ...")
    uvicorn.run(
        create_local_research_app(
            args.state_root,
            enable_experiments=args.experiments,
            enable_lifecycle=args.lifecycle,
            seeded_evidence=True,  # the local dev/demo server shows the seed's sample evidence
        ),
        host="127.0.0.1",
        port=args.port,
        proxy_headers=False,
    )
