"""Research Workbench read models and API router (RW8-01)."""

from __future__ import annotations

import copy
import json
import uuid
from collections.abc import Mapping, Sequence
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path
from typing import Any, Generic, TypeVar

from fastapi import Depends, FastAPI, HTTPException, Query, Request
from pydantic import BaseModel, ConfigDict, Field

from indodax_lab.contracts.identity import ArtifactRef, manifest_digest
from indodax_lab.contracts.workbench import PipelineEdge, PipelineManifest, PipelineNode
from indodax_lab.evaluation.backtest_detail import build_backtest_detail
from indodax_lab.evaluation.trade_metrics import (
    compute_gross_metrics,
    realized_equity_curve,
)
from indodax_lab.pipelines.validation import canonicalize, import_yaml
from indodax_lab.web.research_arenas import build_experiment_arena, build_shadow_arena
from indodax_lab.web.research_services import (
    DurableAgentAdapter,
    DurableCandidateAdapter,
    DurableExperimentAdapter,
    DurablePipelineDraftAdapter,
    DurablePortfolioShadowAdapter,
    DurablePromotionAdapter,
    DurableTournamentAdapter,
    ResearchCatalog,
)

T = TypeVar("T")

VALID_COLLECTIONS = frozenset(
    {
        "datasets",
        "strategies",
        "models",
        "pipelines",
        "experiments",
        "backtests",
        "candidates",
        "tournament",
        "agents",
        "portfolio-shadow",
        "promotions",
        "promotion-requests",
    }
)


class ResearchItem(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    id: str
    name: str = ""
    status: str = "ACTIVE"
    created_at_utc: datetime = Field(default_factory=lambda: datetime.now(UTC))
    metadata: dict[str, Any] = Field(default_factory=dict)
    metrics: dict[str, Any] = Field(default_factory=dict)


class PaginatedResponse(BaseModel, Generic[T]):
    model_config = ConfigDict(frozen=True, extra="forbid")

    collection: str
    items: list[T]
    next_cursor: str | None = None
    total_count: int


class ResearchAgent(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    agent_id: str
    candidate_id: str
    candidate_digest: str
    namespace: str
    strategy_id: str
    pair: str
    status: str = "ACTIVE"
    created_at_utc: datetime = Field(default_factory=lambda: datetime.now(UTC))
    updated_at_utc: datetime = Field(default_factory=lambda: datetime.now(UTC))
    metrics: dict[str, Any] = Field(default_factory=dict)


class PaperAgentStore:
    def __init__(self, db_path: Path | str | None = None) -> None:
        self.db_path = db_path
        self._agents: dict[str, ResearchAgent] = {}

    def create_agent(self, agent: ResearchAgent) -> ResearchAgent:
        self._agents[agent.agent_id] = agent
        return agent

    def get_agent(self, agent_id: str) -> ResearchAgent | None:
        return self._agents.get(agent_id)

    def list_agents(self, limit: int = 50, cursor: str | None = None) -> list[ResearchAgent]:
        sorted_keys = sorted(self._agents.keys())
        if cursor:
            sorted_keys = [k for k in sorted_keys if k > cursor]
        return [self._agents[k] for k in sorted_keys[:limit]]


class TournamentRankItem(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    rank: int
    candidate_id: str
    agent_id: str
    score: Decimal
    sharpe_ratio: Decimal | None = None
    max_drawdown: Decimal | None = None
    win_rate: Decimal | None = None
    is_qualified: bool = False


class LeaderboardStore:
    def __init__(self, db_path: Path | str | None = None) -> None:
        self.db_path = db_path
        self._cohorts: dict[str, list[TournamentRankItem]] = {}
        self._all_items: list[TournamentRankItem] = []

    def record_rankings(
        self,
        cohort_id: str,
        items: Sequence[TournamentRankItem],
        as_of: datetime | None = None,
    ) -> None:
        self._cohorts[cohort_id] = list(items)
        for it in items:
            if not any(x.candidate_id == it.candidate_id for x in self._all_items):
                self._all_items.append(it)

    def get_rankings(self, cohort_id: str) -> list[TournamentRankItem]:
        return self._cohorts.get(cohort_id, [])

    def get_all(self, limit: int = 50, cursor: str | None = None) -> list[TournamentRankItem]:
        sorted_items = sorted(self._all_items, key=lambda x: x.candidate_id)
        if cursor:
            sorted_items = [x for x in sorted_items if x.candidate_id > cursor]
        return sorted_items[:limit]


class ResearchReadRepository:
    """Authoritative repository aggregating data across research services."""

    def __init__(
        self,
        agent_store: Any = None,
        shadow_store: Any = None,
        leaderboard_store: Any = None,
        agent_factory: Any = None,
        shadow_service: Any = None,
        tournament_service: Any = None,
        candidate_registry: Any = None,
        promotion_service: Any = None,
        db_root: Path | None = None,
        *,
        dataset_registry: Any = None,
        strategy_service: Any = None,
        model_registry: Any = None,
        pipeline_service: Any = None,
        service_backed: bool = False,
        candidate_adapter: DurableCandidateAdapter | None = None,
        agent_adapter: DurableAgentAdapter | None = None,
        tournament_adapter: DurableTournamentAdapter | None = None,
        shadow_adapter: DurablePortfolioShadowAdapter | None = None,
        promotion_adapter: DurablePromotionAdapter | None = None,
    ) -> None:
        self.agent_store = agent_store
        self.shadow_store = shadow_store
        self.leaderboard_store = leaderboard_store
        self.agent_factory = agent_factory
        self.shadow_service = shadow_service
        self.tournament_service = tournament_service
        self.candidate_registry = candidate_registry
        self.promotion_service = promotion_service
        self.db_root = db_root
        self.service_backed = service_backed

        self.candidate_adapter = candidate_adapter
        if self.candidate_adapter is None and candidate_registry is not None:
            self.candidate_adapter = DurableCandidateAdapter(candidate_registry)

        self.agent_adapter = agent_adapter
        if self.agent_adapter is None and agent_factory is not None:
            self.agent_adapter = DurableAgentAdapter(agent_factory)

        self.tournament_adapter = tournament_adapter
        if self.tournament_adapter is None and tournament_service is not None:
            self.tournament_adapter = DurableTournamentAdapter(tournament_service)

        self.shadow_adapter = shadow_adapter
        if self.shadow_adapter is None and shadow_service is not None:
            self.shadow_adapter = DurablePortfolioShadowAdapter(shadow_service)

        self.promotion_adapter = promotion_adapter
        if self.promotion_adapter is None and promotion_service is not None:
            self.promotion_adapter = DurablePromotionAdapter(promotion_service)

        self.catalog = (
            ResearchCatalog(dataset_registry, strategy_service, model_registry, pipeline_service)
            if service_backed or any(owner is not None for owner in (
                dataset_registry, strategy_service, model_registry, pipeline_service
            )) else None
        )

        # In-memory stores for collections
        self._collections: dict[str, dict[str, dict[str, Any]]] = {
            c: {} for c in VALID_COLLECTIONS
        }
        self._coverages: dict[str, dict[str, Any]] = {}

    def add_candidate(
        self,
        candidate_id: str,
        digest: str,
        name: str = "",
        status: str = "QUALIFIED",
        metrics: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        data = {
            "id": candidate_id,
            "candidate_id": candidate_id,
            "digest": digest,
            "name": name,
            "status": status,
            "metrics": metrics or {},
        }
        self._collections["candidates"][candidate_id] = data
        return data

    def seed_dataset_coverage(
        self,
        dataset_id: str,
        requested_start: datetime,
        requested_end: datetime,
        per_pair: dict[str, Any],
        top_exclusions: list[dict[str, Any]],
    ) -> None:
        self._coverages[dataset_id] = {
            "dataset_id": dataset_id,
            "requested_start": requested_start.isoformat(),
            "requested_end": requested_end.isoformat(),
            "per_pair": per_pair,
            "top_exclusions": top_exclusions,
            "untracked_error_rate": None,
        }

    def get_coverage(self, dataset_id: str) -> dict[str, Any] | None:
        if self.catalog is not None:
            return self.catalog.coverage(dataset_id)
        return self._coverages.get(dataset_id)

    def list_collection(
        self,
        collection: str,
        limit: int = 50,
        cursor: str | None = None,
    ) -> tuple[list[dict[str, Any]], str | None, int]:
        if collection not in VALID_COLLECTIONS:
            raise KeyError(f"UNKNOWN_COLLECTION:{collection}")
        if self.catalog is not None and collection in self.catalog.collections:
            return self.catalog.list_collection(collection, limit, cursor)

        if collection == "candidates":
            if self.candidate_adapter is not None:
                return self.candidate_adapter.list(limit=limit, cursor=cursor)
            if self.service_backed:
                raise HTTPException(status_code=503, detail="RESEARCH_SOURCE_UNAVAILABLE")

        if collection == "agents":
            if self.agent_adapter is not None:
                return self.agent_adapter.list(limit=limit, cursor=cursor)
            if self.agent_store is not None and hasattr(self.agent_store, "list_agents"):
                raw_agents = self.agent_store.list_agents(limit=limit, cursor=cursor)
                items = [
                    {
                        "id": a.agent_id,
                        "agent_id": a.agent_id,
                        "candidate_id": a.candidate_id,
                        "candidate_digest": a.candidate_digest,
                        "namespace": a.namespace,
                        "strategy_id": a.strategy_id,
                        "status": a.status,
                        "pair": a.pair,
                    }
                    for a in raw_agents
                ]
                next_cur = items[-1]["id"] if len(items) == limit else None
                return items, next_cur, len(items)
            if self.service_backed:
                raise HTTPException(status_code=503, detail="RESEARCH_SOURCE_UNAVAILABLE")

        if collection == "tournament":
            if self.tournament_adapter is not None:
                return self.tournament_adapter.list_cohorts(limit=limit, cursor=cursor)
            if self.leaderboard_store is not None:
                all_ranks = self.leaderboard_store.get_all(limit=limit, cursor=cursor)
                items = [
                    {
                        "id": r.candidate_id,
                        "candidate_id": r.candidate_id,
                        "agent_id": r.agent_id,
                        "rank": r.rank,
                        "score": str(r.score),
                        "sharpe_ratio": str(r.sharpe_ratio) if r.sharpe_ratio is not None else None,
                        "max_drawdown": str(r.max_drawdown) if r.max_drawdown is not None else None,
                        "win_rate": str(r.win_rate) if r.win_rate is not None else None,
                        "is_qualified": r.is_qualified,
                    }
                    for r in all_ranks
                ]
                next_cur = items[-1]["id"] if len(items) == limit else None
                return items, next_cur, len(items)
            if self.service_backed:
                raise HTTPException(status_code=503, detail="RESEARCH_SOURCE_UNAVAILABLE")

        if collection == "portfolio-shadow":
            if self.shadow_adapter is not None:
                return self.shadow_adapter.list_runs(limit=limit, cursor=cursor)
            if self.service_backed:
                raise HTTPException(status_code=503, detail="RESEARCH_SOURCE_UNAVAILABLE")

        if collection in ("promotions", "promotion-requests"):
            if self.promotion_adapter is not None:
                return self.promotion_adapter.list(limit=limit, cursor=cursor)
            if self.service_backed:
                raise HTTPException(status_code=503, detail="RESEARCH_SOURCE_UNAVAILABLE")

        items_dict = self._collections[collection]
        sorted_keys = sorted(items_dict.keys())
        if cursor:
            sorted_keys = [k for k in sorted_keys if k > cursor]

        paged_keys = sorted_keys[:limit]
        items = [items_dict[k] for k in paged_keys]
        has_more = len(paged_keys) == limit and len(sorted_keys) > limit
        next_cursor = paged_keys[-1] if has_more else None
        return items, next_cursor, len(items_dict)

    def get_item(self, collection: str, item_id: str) -> dict[str, Any] | None:
        if self.catalog is not None and collection in self.catalog.collections:
            return self.catalog.get_item(collection, item_id)
        if collection not in VALID_COLLECTIONS:
            return None

        if collection == "candidates":
            if self.candidate_adapter is not None:
                return self.candidate_adapter.get(item_id)
            if self.service_backed:
                raise HTTPException(status_code=503, detail="RESEARCH_SOURCE_UNAVAILABLE")

        if collection == "agents":
            if self.agent_adapter is not None:
                return self.agent_adapter.get(item_id)
            if self.agent_store is not None and hasattr(self.agent_store, "get_agent"):
                agent = self.agent_store.get_agent(item_id)
                if agent:
                    return {
                        "id": agent.agent_id,
                        "agent_id": agent.agent_id,
                        "candidate_id": agent.candidate_id,
                        "candidate_digest": agent.candidate_digest,
                        "namespace": agent.namespace,
                        "strategy_id": agent.strategy_id,
                        "pair": agent.pair,
                        "status": agent.status,
                    }
            if self.service_backed:
                raise HTTPException(status_code=503, detail="RESEARCH_SOURCE_UNAVAILABLE")

        if collection == "tournament":
            if self.tournament_adapter is not None:
                return self.tournament_adapter.get_cohort(item_id)
            if self.service_backed:
                raise HTTPException(status_code=503, detail="RESEARCH_SOURCE_UNAVAILABLE")

        if collection == "portfolio-shadow":
            if self.shadow_adapter is not None:
                return self.shadow_adapter.get_run(item_id)
            if self.service_backed:
                raise HTTPException(status_code=503, detail="RESEARCH_SOURCE_UNAVAILABLE")

        if collection in ("promotions", "promotion-requests"):
            if self.promotion_adapter is not None:
                return self.promotion_adapter.get(item_id)
            if self.service_backed:
                raise HTTPException(status_code=503, detail="RESEARCH_SOURCE_UNAVAILABLE")

        return self._collections[collection].get(item_id)


KNOWN_EXECUTABLE_KINDS = frozenset(
    {
        "dataset_input",
        "indicators_features",
        "feature_engineering",
        "regime_filter",
        "ta",
        "strategy_signal",
        "ml",
        "dl",
        "model_prediction",
        "ensemble",
        "gate_veto",
        "sizing",
        "exits",
        "execution_policy",
    }
)


def check_pipeline_cycle(
    nodes: Sequence[PipelineNode | dict[str, Any]],
    edges: Sequence[PipelineEdge | dict[str, Any]],
) -> bool:
    """Return True if the pipeline DAG contains a directed cycle."""
    node_ids: set[str] = set()
    for n in nodes:
        node_id = n.node_id if isinstance(n, PipelineNode) else n.get("node_id")
        if node_id:
            node_ids.add(str(node_id))
    adj: dict[str, list[str]] = {nid: [] for nid in node_ids}
    indegree: dict[str, int] = {nid: 0 for nid in node_ids}
    for e in edges:
        s = e.source_node if isinstance(e, PipelineEdge) else e.get("source_node")
        t = e.target_node if isinstance(e, PipelineEdge) else e.get("target_node")
        if s and t and s in adj and t in indegree:
            adj[s].append(t)
            indegree[t] += 1
    ready = [nid for nid, deg in indegree.items() if deg == 0]
    visited = 0
    while ready:
        curr = ready.pop()
        visited += 1
        for nxt in adj[curr]:
            indegree[nxt] -= 1
            if indegree[nxt] == 0:
                ready.append(nxt)
    return visited < len(node_ids)


def check_known_components(
    nodes: Sequence[PipelineNode | dict[str, Any]],
    component_refs: Sequence[ArtifactRef | dict[str, Any]] = (),
) -> bool:
    """Return True if all components in the pipeline are known/approved."""
    for n in nodes:
        kind = n.kind if isinstance(n, PipelineNode) else n.get("kind")
        if kind not in KNOWN_EXECUTABLE_KINDS:
            return False
    for r in component_refs:
        kind = r.kind if isinstance(r, ArtifactRef) else r.get("kind")
        if kind in ("unknown_executable", "unapproved", "arbitrary_code"):
            return False
    return True


def form_to_graph(manifest: PipelineManifest) -> dict[str, Any]:
    """Convert PipelineManifest to visual graph format."""
    nodes = [
        {
            "node_id": n.node_id,
            "kind": n.kind,
            "output_port": n.output_port,
            "x": 100 * (i + 1),
            "y": 100,
        }
        for i, n in enumerate(manifest.nodes)
    ]
    edges = [
        {
            "source_node": e.source_node,
            "source_port": e.source_port,
            "target_node": e.target_node,
            "target_port": e.target_port,
        }
        for e in manifest.edges
    ]
    return {
        "pipeline_id": manifest.pipeline_id,
        "version": manifest.version,
        "nodes": nodes,
        "edges": edges,
        "component_refs": [
            r.model_dump() if hasattr(r, "model_dump") else r for r in manifest.component_refs
        ],
        "dataset_timeframe_constraints": manifest.dataset_timeframe_constraints,
        "ensemble_parameters": manifest.ensemble_parameters,
        "sizing_policy_ref": (
            manifest.sizing_policy_ref.model_dump()
            if hasattr(manifest.sizing_policy_ref, "model_dump")
            else manifest.sizing_policy_ref
        ),
        "exit_policy_ref": (
            manifest.exit_policy_ref.model_dump()
            if hasattr(manifest.exit_policy_ref, "model_dump")
            else manifest.exit_policy_ref
        ),
        "risk_policy_ref": (
            manifest.risk_policy_ref.model_dump()
            if hasattr(manifest.risk_policy_ref, "model_dump")
            else manifest.risk_policy_ref
        ),
        "cost_policy_ref": (
            manifest.cost_policy_ref.model_dump()
            if hasattr(manifest.cost_policy_ref, "model_dump")
            else manifest.cost_policy_ref
        ),
        "execution_policy_ref": (
            manifest.execution_policy_ref.model_dump()
            if hasattr(manifest.execution_policy_ref, "model_dump")
            else manifest.execution_policy_ref
        ),
        "schema_version": manifest.schema_version,
    }


def graph_to_form(graph: dict[str, Any]) -> PipelineManifest:
    """Convert visual graph format back to PipelineManifest."""
    nodes = tuple(
        PipelineNode(
            node_id=n["node_id"],
            kind=n["kind"],
            output_port=n["output_port"],
        )
        for n in graph["nodes"]
    )
    edges = tuple(
        PipelineEdge(
            source_node=e["source_node"],
            source_port=e["source_port"],
            target_node=e["target_node"],
            target_port=e["target_port"],
        )
        for e in graph["edges"]
    )
    manifest = PipelineManifest(
        pipeline_id=graph["pipeline_id"],
        version=graph["version"],
        nodes=nodes,
        edges=edges,
        component_refs=tuple(
            ArtifactRef.model_validate(r) if isinstance(r, dict) else r
            for r in graph.get("component_refs", ())
        ),
        dataset_timeframe_constraints=graph.get("dataset_timeframe_constraints", {}),
        ensemble_parameters=graph.get("ensemble_parameters", {}),
        sizing_policy_ref=(
            ArtifactRef.model_validate(graph["sizing_policy_ref"])
            if isinstance(graph["sizing_policy_ref"], dict)
            else graph["sizing_policy_ref"]
        ),
        exit_policy_ref=(
            ArtifactRef.model_validate(graph["exit_policy_ref"])
            if isinstance(graph["exit_policy_ref"], dict)
            else graph["exit_policy_ref"]
        ),
        risk_policy_ref=(
            ArtifactRef.model_validate(graph["risk_policy_ref"])
            if isinstance(graph["risk_policy_ref"], dict)
            else graph["risk_policy_ref"]
        ),
        cost_policy_ref=(
            ArtifactRef.model_validate(graph["cost_policy_ref"])
            if isinstance(graph["cost_policy_ref"], dict)
            else graph["cost_policy_ref"]
        ),
        execution_policy_ref=(
            ArtifactRef.model_validate(graph["execution_policy_ref"])
            if isinstance(graph["execution_policy_ref"], dict)
            else graph["execution_policy_ref"]
        ),
        schema_version=graph.get("schema_version", "v1"),
    )
    return canonicalize(manifest)


class PipelineDraftRepository:
    def __init__(self, db_path: Path | str | None = None, *, service: Any = None) -> None:
        self.db_path = db_path
        self.adapter = DurablePipelineDraftAdapter(service) if service is not None else None
        self._drafts: dict[str, dict[str, Any]] = {}

    def create_draft(self, manifest: PipelineManifest | dict[str, Any]) -> dict[str, Any]:
        if self.adapter is not None:
            return self.adapter.create_draft(manifest)
        if isinstance(manifest, dict):
            manifest_obj = PipelineManifest.model_validate(manifest)
        else:
            manifest_obj = manifest
        manifest_obj = canonicalize(manifest_obj)
        digest = manifest_digest(manifest_obj)
        draft_id = uuid.uuid4().hex
        record = {
            "draft_id": draft_id,
            "revision": 1,
            "digest": digest,
            "manifest": manifest_obj.model_dump(),
            "created_at_utc": datetime.now(UTC),
            "updated_at_utc": datetime.now(UTC),
        }
        self._drafts[draft_id] = record
        return record

    def get_draft(self, draft_id: str) -> dict[str, Any] | None:
        if self.adapter is not None:
            return self.adapter.get_draft(draft_id)
        return self._drafts.get(draft_id)

    def update_draft(
        self, draft_id: str, expected_revision: int, manifest: PipelineManifest | dict[str, Any]
    ) -> dict[str, Any]:
        if self.adapter is not None:
            return self.adapter.update_draft(draft_id, expected_revision, manifest)
        current = self._drafts.get(draft_id)
        if current is None:
            raise KeyError(f"DRAFT_NOT_FOUND:{draft_id}")
        if current["revision"] != expected_revision:
            raise ValueError("STALE_DRAFT_REVISION")
        if isinstance(manifest, dict):
            manifest_obj = PipelineManifest.model_validate(manifest)
        else:
            manifest_obj = manifest
        manifest_obj = canonicalize(manifest_obj)
        digest = manifest_digest(manifest_obj)
        new_rev = expected_revision + 1
        record = {
            "draft_id": draft_id,
            "revision": new_rev,
            "digest": digest,
            "manifest": manifest_obj.model_dump(),
            "created_at_utc": current["created_at_utc"],
            "updated_at_utc": datetime.now(UTC),
        }
        self._drafts[draft_id] = record
        return record


class ExperimentRepository:
    def __init__(self, db_path: Path | str | None = None) -> None:
        self.db_path = db_path
        self._experiments: dict[str, dict[str, Any]] = {}

    def create_experiment(self, data: dict[str, Any]) -> dict[str, Any]:
        exp_id = data.get("experiment_id") or f"exp-{uuid.uuid4().hex[:8]}"
        record = {
            "experiment_id": exp_id,
            "pipeline_id": data.get("pipeline_id", "default-pipeline"),
            "dataset_id": data.get("dataset_id", "default-dataset"),
            "status": data.get("status", "DRAFT"),
            "purpose": data.get("purpose", "BACKTEST"),
            "created_at_utc": datetime.now(UTC),
            "updated_at_utc": datetime.now(UTC),
            "metrics": data.get("metrics", {}),
            "metadata": data.get("metadata", {}),
        }
        self._experiments[exp_id] = record
        return record

    def get_experiment(self, exp_id: str) -> dict[str, Any] | None:
        return self._experiments.get(exp_id)

    def clone_experiment(self, exp_id: str) -> dict[str, Any]:
        orig = self._experiments.get(exp_id)
        if orig is None:
            raise KeyError(f"EXPERIMENT_NOT_FOUND:{exp_id}")
        new_id = f"{exp_id}-clone-{uuid.uuid4().hex[:6]}"
        cloned = {
            **orig,
            "experiment_id": new_id,
            "status": "DRAFT",
            "created_at_utc": datetime.now(UTC),
            "updated_at_utc": datetime.now(UTC),
            "metrics": {},
        }
        self._experiments[new_id] = cloned
        return cloned

    def run_experiment(self, exp_id: str) -> dict[str, Any]:
        orig = self._experiments.get(exp_id)
        if orig is None:
            raise KeyError(f"EXPERIMENT_NOT_FOUND:{exp_id}")
        orig["status"] = "RUNNING"
        orig["updated_at_utc"] = datetime.now(UTC)
        return orig


def compare_evidence(
    experiment_id: str,
    initial_equity: str,
    load_report: Any,
) -> dict[str, Any]:
    """Per-experiment gross performance plus realized-equity curve, or why not.

    Thin adapter over compute_gross_metrics and realized_equity_curve
    (single implementation of each rule). Gross only, Sharpe stays
    UNAVAILABLE with the gross and 30-day reason. The compare contract is
    stricter than either callee: an unknown window or a timestamp-less
    trade makes both sections UNAVAILABLE, never raised, never zero-filled.
    """
    try:
        report = load_report(experiment_id)
        window = {"start": report["window_start"], "end": report["window_end"]}
        trades = list(report["closed_trades"])
    except Exception:
        return {
            "performance": {
                "status": "UNAVAILABLE",
                "reason": "EXPERIMENT_REPORT_UNREADABLE",
            },
            "equity_curve": {
                "status": "UNAVAILABLE",
                "reason": "EXPERIMENT_REPORT_UNREADABLE",
                "points": [],
            },
        }
    if not _comparable_window(window) or not _all_timestamped(trades):
        return {
            "performance": {
                "status": "UNAVAILABLE",
                "reason": "EXPERIMENT_REPORT_UNREADABLE",
            },
            "equity_curve": {
                "status": "UNAVAILABLE",
                "reason": "EXPERIMENT_REPORT_UNREADABLE",
                "points": [],
            },
        }
    metrics = compute_gross_metrics(trades, initial_equity, fees=None, window=window)
    curve = realized_equity_curve(trades, initial_equity, window)
    return {
        "performance": {"status": "AVAILABLE", **metrics},
        "equity_curve": curve,
    }


def _comparable_window(window: Mapping[str, Any]) -> bool:
    """UTC start/end range present and ordered, else the compare has no axis."""

    def _day(value: Any) -> datetime | None:
        try:
            parsed = datetime.fromisoformat(str(value))
        except ValueError:
            return None
        if parsed.tzinfo is None:
            return None
        return parsed

    start, end = _day(window.get("start")), _day(window.get("end"))
    return start is not None and end is not None and end >= start


def _all_timestamped(trades: Sequence[Any]) -> bool:
    """Every closed trade carries a parseable tz-aware close time."""
    for trade in trades:
        try:
            parsed = datetime.fromisoformat(str(trade.get("closed_at")))
        except (ValueError, TypeError, AttributeError):
            return False
        if parsed.tzinfo is None:
            return False
    return True


def create_research_app(
    repository: ResearchReadRepository,
    draft_repo: PipelineDraftRepository | None = None,
    experiment_repo: ExperimentRepository | None = None,
    experiment_adapter: DurableExperimentAdapter | None = None,
    candidate_adapter: DurableCandidateAdapter | None = None,
    agent_adapter: DurableAgentAdapter | None = None,
    tournament_adapter: DurableTournamentAdapter | None = None,
    shadow_adapter: DurablePortfolioShadowAdapter | None = None,
    promotion_adapter: DurablePromotionAdapter | None = None,
    plan_compiler: Any = None,
    factor_reader: Any = None,
    fee_resolver: Any = None,
    catalog_reader: Any = None,
    scout_reader: Any = None,
) -> FastAPI:
    """Build FastAPI application exposing read models and workbench endpoints for research."""
    app = FastAPI(title="Indodax Research Workbench API", version="1.0.0")
    if draft_repo is None:
        draft_repo = PipelineDraftRepository()

    if candidate_adapter is not None:
        repository.candidate_adapter = candidate_adapter
    if agent_adapter is not None:
        repository.agent_adapter = agent_adapter
    if tournament_adapter is not None:
        repository.tournament_adapter = tournament_adapter
    if shadow_adapter is not None:
        repository.shadow_adapter = shadow_adapter
    if promotion_adapter is not None:
        repository.promotion_adapter = promotion_adapter

    @app.get("/research/coverage/{dataset_id}")
    def get_dataset_coverage(dataset_id: str) -> dict[str, Any]:
        coverage = repository.get_coverage(dataset_id)
        if coverage is None:
            raise HTTPException(status_code=404, detail="DATASET_COVERAGE_NOT_FOUND")
        return {"status": "AVAILABLE", "data": coverage}



    @app.post("/research/pipelines/plans")
    async def compile_runtime_plan(request: Request) -> dict[str, Any]:
        """Compile a published pipeline and a dataset into the plan an experiment runs."""
        if plan_compiler is None:
            raise HTTPException(status_code=503, detail="PLAN_COMPILER_UNAVAILABLE")
        try:
            payload = await request.json()
            pipeline_ref = ArtifactRef.model_validate(payload["pipeline_ref"])
            dataset_ref = ArtifactRef.model_validate(payload["dataset_ref"])
            seed = int(payload.get("seed", 42))
        except Exception as err:
            raise HTTPException(status_code=400, detail="INVALID_PLAN_REQUEST") from err
        try:
            plan = plan_compiler.compile(pipeline_ref, dataset_ref, seed)
        except ValueError as err:
            raise HTTPException(status_code=400, detail=str(err)) from err
        return {
            "status": "AVAILABLE",
            "data": {
                "plan_ref": {
                    "kind": "plan",
                    "id": plan.plan.plan_id,
                    "version": plan.plan.version,
                    "sha256": plan.plan_digest,
                    "schema_version": "v1",
                },
                "universe": list(plan.plan.universe),
                "timeframe": plan.plan.timeframe,
                "ordered_feature_names": list(plan.plan.ordered_feature_names),
                "feature_schema_hash": plan.plan.feature_schema_hash,
            },
        }

    # Pipeline Draft Endpoints (RW8-02)
    async def workbench_payload(request: Request):
        try:
            payload = await request.json()
            if not isinstance(payload, dict):
                raise ValueError("INVALID_MANIFEST")
        except ValueError as error:
            raise HTTPException(400, "PIPELINE_MANIFEST_INVALID") from error
        return payload

    workbench_body = Depends(workbench_payload)

    def durable_adapter():
        if draft_repo.adapter is None:
            raise HTTPException(503, "RESEARCH_SOURCE_UNAVAILABLE")
        return draft_repo.adapter

    def revision(payload):
        value = payload.get("expected_revision")
        if set(payload) != {"expected_revision"} or type(value) is not int or value < 1:
            raise HTTPException(400, "EXPECTED_REVISION_REQUIRED")
        return value

    @app.post("/research/pipelines/validate")
    def validate_pipeline(payload: dict[str, Any] = workbench_body):
        return {"status": "AVAILABLE", "data": durable_adapter().validate(payload)}

    @app.get("/research/pipelines/drafts/{draft_id}/yaml")
    def export_pipeline_yaml(draft_id: str):
        return {"status": "AVAILABLE", "data":
                durable_adapter().draft_operation(draft_id, "yaml")}

    @app.post("/research/pipelines/drafts/{draft_id}/clone")
    def clone_pipeline(draft_id: str, payload: dict[str, Any] = workbench_body):
        adapter = durable_adapter()
        return {"status": "AVAILABLE", "data":
                adapter.draft_operation(draft_id, "clone", revision(payload))}

    @app.post("/research/pipelines/drafts/{draft_id}/publish")
    def publish_pipeline(draft_id: str, payload: dict[str, Any] = workbench_body):
        adapter = durable_adapter()
        return {"status": "AVAILABLE", "data":
                adapter.draft_operation(draft_id, "publish", revision(payload))}

    def draft_manifest(payload: dict[str, Any]) -> dict[str, Any]:
        try:
            raw = payload.get("manifest", payload)
            if "yaml" in payload:
                raw = import_yaml(payload["yaml"]).model_dump()
            if not isinstance(raw, dict):
                raise ValueError("INVALID_MANIFEST")
            if check_pipeline_cycle(raw.get("nodes", ()), raw.get("edges", ())):
                raise HTTPException(status_code=400, detail="PIPELINE_CYCLE_DETECTED")
            if not check_known_components(raw.get("nodes", ()), raw.get("component_refs", ())):
                raise HTTPException(status_code=400, detail="UNKNOWN_COMPONENT")
            return raw
        except HTTPException:
            raise
        except Exception as error:
            raise HTTPException(status_code=400, detail="PIPELINE_MANIFEST_INVALID") from error

    @app.post("/research/pipelines/drafts")
    def create_pipeline_draft(payload: dict[str, Any]) -> dict[str, Any]:
        raw_manifest = draft_manifest(payload)
        try:
            draft = draft_repo.create_draft(raw_manifest)
        except HTTPException:
            raise
        except Exception as e:
            raise HTTPException(status_code=400, detail="PIPELINE_MANIFEST_INVALID") from e
        return {"status": "AVAILABLE", "data": draft}

    @app.get("/research/pipelines/drafts/{draft_id}")
    def get_pipeline_draft(draft_id: str) -> dict[str, Any]:
        draft = draft_repo.get_draft(draft_id)
        if draft is None:
            raise HTTPException(status_code=404, detail=f"DRAFT_NOT_FOUND:{draft_id}")
        return {"status": "AVAILABLE", "data": draft}

    @app.patch("/research/pipelines/drafts/{draft_id}")
    def patch_pipeline_draft(
        draft_id: str,
        payload: dict[str, Any],
        expected_revision: int | None = Query(default=None),
    ) -> dict[str, Any]:
        exp_rev = (
            expected_revision
            if expected_revision is not None
            else payload.get("expected_revision")
        )
        if exp_rev is None:
            raise HTTPException(status_code=400, detail="EXPECTED_REVISION_REQUIRED")

        raw_manifest = draft_manifest(payload)
        try:
            draft = draft_repo.update_draft(draft_id, exp_rev, raw_manifest)
        except KeyError as err:
            raise HTTPException(status_code=404, detail=f"DRAFT_NOT_FOUND:{draft_id}") from err
        except ValueError as e:
            if "STALE_DRAFT_REVISION" in str(e):
                raise HTTPException(status_code=409, detail="STALE_DRAFT_REVISION") from e
            raise HTTPException(status_code=400, detail="PIPELINE_MANIFEST_INVALID") from e
        return {"status": "AVAILABLE", "data": draft}

    def _require_experiments():
        if experiment_adapter is not None:
            return "adapter"
        if experiment_repo is not None:
            return "repo"
        raise HTTPException(status_code=503, detail="RESEARCH_SOURCE_UNAVAILABLE")

    # Experiment Endpoints (APP-12 / RW8-02)
    @app.get("/research/experiments")
    def list_experiments(
        limit: int = Query(default=50, ge=1, le=500),
        cursor: str | None = Query(default=None),
    ) -> dict[str, Any]:
        backend = _require_experiments()
        if backend == "adapter":
            items, next_cursor, total = experiment_adapter.list(limit=limit, cursor=cursor)
        else:
            items = list(experiment_repo._experiments.values())
            next_cursor = None
            total = len(items)
        return {
            "status": "AVAILABLE",
            "data": {
                "collection": "experiments",
                "items": items,
                "next_cursor": next_cursor,
                "total_count": total,
            },
        }

    @app.post("/research/experiments")
    def create_experiment(payload: dict[str, Any]) -> dict[str, Any]:
        backend = _require_experiments()
        if backend == "adapter":
            exp = experiment_adapter.create(payload)
            return {"status": "AVAILABLE", "data": exp}

        pipeline_manifest = payload.get("pipeline_manifest")
        draft_id = payload.get("pipeline_draft_id")
        if draft_id is not None:
            d = draft_repo.get_draft(draft_id)
            if d is None:
                raise HTTPException(status_code=404, detail="DRAFT_NOT_FOUND")
            if not pipeline_manifest:
                pipeline_manifest = d.get("manifest")

        if pipeline_manifest:
            nodes = pipeline_manifest.get("nodes", ())
            edges = pipeline_manifest.get("edges", ())
            if check_pipeline_cycle(nodes, edges):
                raise HTTPException(status_code=400, detail="INVALID_CYCLE_DETECTED")
            component_refs = pipeline_manifest.get("component_refs", ())
            if not check_known_components(nodes, component_refs):
                raise HTTPException(status_code=400, detail="UNKNOWN_COMPONENT")

        exp = experiment_repo.create_experiment(payload)
        return {"status": "AVAILABLE", "data": exp}

    @app.post("/research/experiments/compare")
    def compare_experiments(payload: dict[str, Any]) -> dict[str, Any]:
        backend = _require_experiments()
        if backend == "adapter":
            experiment_ids = payload.get("experiment_ids", [])
            comp = experiment_adapter.compare(experiment_ids)
            return {"status": "AVAILABLE", "data": comp}
        raise HTTPException(status_code=503, detail="RESEARCH_SOURCE_UNAVAILABLE")

    @app.get("/research/experiments/{experiment_id}")
    def get_experiment(experiment_id: str) -> dict[str, Any]:
        backend = _require_experiments()
        if backend == "adapter":
            exp = experiment_adapter.get(experiment_id)
        else:
            exp = experiment_repo.get_experiment(experiment_id)
        if exp is None:
            raise HTTPException(status_code=404, detail=f"EXPERIMENT_NOT_FOUND:{experiment_id}")
        return {"status": "AVAILABLE", "data": exp}

    @app.post("/research/experiments/{experiment_id}/validate")
    def validate_experiment(experiment_id: str) -> dict[str, Any]:
        backend = _require_experiments()
        if backend == "adapter":
            val = experiment_adapter.validate(experiment_id)
            return {"status": "AVAILABLE", "data": val}
        exp = experiment_repo.get_experiment(experiment_id)
        if exp is None:
            raise HTTPException(status_code=404, detail=f"EXPERIMENT_NOT_FOUND:{experiment_id}")
        exp["status"] = "VALIDATED"
        exp["validation"] = {"valid": True, "reasons": []}
        return {"status": "AVAILABLE", "data": exp}

    @app.post("/research/experiments/{experiment_id}/clone")
    def clone_experiment(
        experiment_id: str, payload: dict[str, Any] | None = None
    ) -> dict[str, Any]:
        backend = _require_experiments()
        if backend == "adapter":
            changes = payload or {}
            cloned = experiment_adapter.clone(experiment_id, changes)
            return {"status": "AVAILABLE", "data": cloned}
        try:
            cloned = experiment_repo.clone_experiment(experiment_id)
        except KeyError as err:
            raise HTTPException(
                status_code=404, detail=f"EXPERIMENT_NOT_FOUND:{experiment_id}"
            ) from err
        return {"status": "AVAILABLE", "data": cloned}

    @app.post("/research/experiments/{experiment_id}/run")
    def run_experiment(
        experiment_id: str, background: bool = Query(default=False)
    ) -> dict[str, Any]:
        backend = _require_experiments()
        if backend == "adapter":
            if background and hasattr(experiment_adapter, "run_in_background"):
                try:
                    return {
                        "status": "AVAILABLE",
                        "data": experiment_adapter.run_in_background(experiment_id),
                    }
                except KeyError as err:
                    raise HTTPException(
                        status_code=404, detail=f"EXPERIMENT_NOT_FOUND:{experiment_id}"
                    ) from err
            updated = experiment_adapter.run(experiment_id)
            return {"status": "AVAILABLE", "data": updated}
        try:
            updated = experiment_repo.run_experiment(experiment_id)
        except KeyError as err:
            raise HTTPException(
                status_code=404, detail=f"EXPERIMENT_NOT_FOUND:{experiment_id}"
            ) from err
        return {"status": "AVAILABLE", "data": updated}

    @app.post("/research/experiments/{experiment_id}/recover")
    def recover_experiment(experiment_id: str) -> dict[str, Any]:
        backend = _require_experiments()
        if backend != "adapter" or not hasattr(experiment_adapter, "recover"):
            raise HTTPException(status_code=501, detail="RECOVER_NOT_SUPPORTED")
        try:
            return {"status": "AVAILABLE", "data": experiment_adapter.recover(experiment_id)}
        except KeyError as err:
            raise HTTPException(
                status_code=404, detail=f"EXPERIMENT_NOT_FOUND:{experiment_id}"
            ) from err

    @app.post("/research/experiments/{experiment_id}/cancel")
    def cancel_experiment(
        experiment_id: str, payload: dict[str, Any] | None = None
    ) -> dict[str, Any]:
        backend = _require_experiments()
        if backend == "adapter":
            reason = payload.get("reason", "OPERATOR_CANCEL") if payload else "OPERATOR_CANCEL"
            cancelled = experiment_adapter.cancel(experiment_id, reason=reason)
            return {"status": "AVAILABLE", "data": cancelled}
        exp = experiment_repo.get_experiment(experiment_id)
        if exp is None:
            raise HTTPException(status_code=404, detail=f"EXPERIMENT_NOT_FOUND:{experiment_id}")
        exp["status"] = "CANCELLED"
        return {"status": "AVAILABLE", "data": exp}

    @app.get("/research/experiments/{experiment_id}/results")
    def get_experiment_results(experiment_id: str) -> dict[str, Any]:
        backend = _require_experiments()
        if backend == "adapter":
            res = experiment_adapter.results(experiment_id)
            return {"status": "AVAILABLE", "data": res}
        raise HTTPException(status_code=503, detail="RESEARCH_SOURCE_UNAVAILABLE")

    @app.get("/research/experiments/{experiment_id}/download")
    def download_experiment_artifact(experiment_id: str) -> Any:
        from fastapi.responses import JSONResponse

        backend = _require_experiments()
        if backend == "adapter":
            doc = experiment_adapter.download(experiment_id)
            return JSONResponse(content=doc)
        raise HTTPException(status_code=503, detail="RESEARCH_SOURCE_UNAVAILABLE")

    def _require_candidate_adapter() -> DurableCandidateAdapter:
        if candidate_adapter is not None:
            return candidate_adapter
        if repository.candidate_adapter is not None:
            return repository.candidate_adapter
        raise HTTPException(status_code=503, detail="RESEARCH_SOURCE_UNAVAILABLE")

    def _require_agent_adapter() -> DurableAgentAdapter:
        if agent_adapter is not None:
            return agent_adapter
        if repository.agent_adapter is not None:
            return repository.agent_adapter
        raise HTTPException(status_code=503, detail="RESEARCH_SOURCE_UNAVAILABLE")

    def _require_tournament_adapter() -> DurableTournamentAdapter:
        if tournament_adapter is not None:
            return tournament_adapter
        if repository.tournament_adapter is not None:
            return repository.tournament_adapter
        raise HTTPException(status_code=503, detail="RESEARCH_SOURCE_UNAVAILABLE")

    def _require_shadow_adapter() -> DurablePortfolioShadowAdapter:
        if shadow_adapter is not None:
            return shadow_adapter
        if repository.shadow_adapter is not None:
            return repository.shadow_adapter
        raise HTTPException(status_code=503, detail="RESEARCH_SOURCE_UNAVAILABLE")

    def _require_promotion_adapter() -> DurablePromotionAdapter:
        if promotion_adapter is not None:
            return promotion_adapter
        if repository.promotion_adapter is not None:
            return repository.promotion_adapter
        raise HTTPException(status_code=503, detail="RESEARCH_SOURCE_UNAVAILABLE")

    # Candidates dedicated endpoints
    @app.post("/research/candidates/package")
    def package_candidate(payload: dict[str, Any]) -> dict[str, Any]:
        adapter = _require_candidate_adapter()
        exp_id = payload.get("experiment_id")
        rev_ref = payload.get("review_ref")
        exp_ev = payload.get("experiment_evidence")
        if experiment_adapter is not None and hasattr(experiment_adapter, "candidate_evidence"):
            # The server's own experiment record is the evidence; a client may not supply paths
            # or digests, only echo them.
            if not exp_id or not rev_ref:
                raise HTTPException(status_code=400, detail="EXPERIMENT_AND_REVIEW_REQUIRED")
            server_ev = experiment_adapter.candidate_evidence(exp_id)
            if isinstance(exp_ev, dict) and any(
                key in exp_ev and exp_ev[key] != getattr(server_ev, key)
                for key in ("result_digest", "artifact_path", "status")
            ):
                raise HTTPException(status_code=400, detail="EXPERIMENT_EVIDENCE_MISMATCH")
            exp_ev = server_ev
        elif not exp_id or not rev_ref or not exp_ev:
            raise HTTPException(status_code=400, detail="EXPERIMENT_EVIDENCE_REQUIRED")
        cand = adapter.package(exp_id, rev_ref, exp_ev)
        return {"status": "AVAILABLE", "data": cand}

    @app.post("/research/candidates/{candidate_id}/transition")
    def transition_candidate(candidate_id: str, payload: dict[str, Any]) -> dict[str, Any]:
        adapter = _require_candidate_adapter()
        event = payload.get("event")
        note = payload.get("note", "")
        evidence_refs = payload.get("evidence_refs", ())
        if not event:
            raise HTTPException(status_code=400, detail="EVENT_REQUIRED")
        rec = adapter.transition(candidate_id, event, evidence_refs=evidence_refs, note=note)
        return {"status": "AVAILABLE", "data": rec}

    # Agents dedicated endpoints
    if agent_adapter is not None or repository.agent_adapter is not None:
        # Only a lifecycle-enabled app may create agents; the read API keeps 405 (RW8-01-AC4).
        @app.post("/research/agents")
        def register_agent(payload: dict[str, Any]) -> dict[str, Any]:
            agents = _require_agent_adapter()
            candidates = _require_candidate_adapter()
            return {
                "status": "AVAILABLE",
                "data": agents.register_from_candidate(payload, candidates.registry),
            }

    @app.post("/research/agents/{agent_id}/start")
    def start_agent(agent_id: str) -> dict[str, Any]:
        adapter = _require_agent_adapter()
        res = adapter.start(agent_id)
        return {"status": "AVAILABLE", "data": res}

    @app.post("/research/agents/{agent_id}/pause")
    def pause_agent(agent_id: str) -> dict[str, Any]:
        adapter = _require_agent_adapter()
        res = adapter.pause(agent_id)
        return {"status": "AVAILABLE", "data": res}

    @app.post("/research/agents/{agent_id}/recover")
    def recover_agent(agent_id: str) -> dict[str, Any]:
        adapter = _require_agent_adapter()
        res = adapter.recover(agent_id)
        return {"status": "AVAILABLE", "data": res}

    @app.post("/research/agents/{agent_id}/retire")
    def retire_agent(agent_id: str) -> dict[str, Any]:
        adapter = _require_agent_adapter()
        res = adapter.retire(agent_id)
        return {"status": "AVAILABLE", "data": res}

    # Tournament dedicated endpoints
    @app.post("/research/tournament/cohorts")
    def create_cohort(payload: dict[str, Any]) -> dict[str, Any]:
        adapter = _require_tournament_adapter()
        cohort = adapter.create_cohort(payload)
        return {"status": "AVAILABLE", "data": cohort}

    @app.get("/research/tournament/{cohort_id}/leaderboard")
    def get_leaderboard(cohort_id: str) -> dict[str, Any]:
        adapter = _require_tournament_adapter()
        lb = adapter.leaderboard(cohort_id)
        return {"status": "AVAILABLE", "data": lb}

    @app.post("/research/tournament/agents/{agent_id}/qualify")
    def qualify_agent(agent_id: str, payload: dict[str, Any] | None = None) -> dict[str, Any]:
        adapter = _require_tournament_adapter()
        pref = payload.get("policy_ref") if payload else None
        decision = adapter.qualify(agent_id, policy_ref=pref)
        return {"status": "AVAILABLE", "data": decision}

    # Portfolio Shadow dedicated endpoints
    @app.post("/research/portfolio-shadow")
    def create_portfolio_shadow(payload: dict[str, Any]) -> dict[str, Any]:
        adapter = _require_shadow_adapter()
        run = adapter.create(payload)
        return {"status": "AVAILABLE", "data": run}

    @app.post("/research/portfolio-shadow/{run_id}/reconcile")
    def reconcile_portfolio_shadow(run_id: str) -> dict[str, Any]:
        adapter = _require_shadow_adapter()
        report = adapter.reconcile(run_id)
        return {"status": "AVAILABLE", "data": report}

    # Promotions dedicated endpoints
    @app.get("/research/promotions")
    def list_promotions(
        limit: int = Query(default=50, ge=1, le=500),
        cursor: str | None = Query(default=None),
    ) -> dict[str, Any]:
        adapter = _require_promotion_adapter()
        items, next_cursor, total = adapter.list(limit=limit, cursor=cursor)
        return {
            "status": "AVAILABLE",
            "data": {
                "collection": "promotions",
                "items": items,
                "next_cursor": next_cursor,
                "total_count": total,
            },
        }

    @app.get("/research/promotions/{request_id}")
    def get_promotion(request_id: str) -> dict[str, Any]:
        adapter = _require_promotion_adapter()
        req = adapter.get(request_id)
        if req is None:
            raise HTTPException(status_code=404, detail=f"REQUEST_NOT_FOUND:{request_id}")
        return {"status": "AVAILABLE", "data": req}

    @app.post("/research/promotions")
    def submit_promotion(payload: dict[str, Any]) -> dict[str, Any]:
        adapter = _require_promotion_adapter()
        req = adapter.submit(payload)
        return {"status": "AVAILABLE", "data": req}

    @app.post("/research/promotions/{request_id}/export")
    def export_promotion(
        request_id: str, payload: dict[str, Any] | None = None
    ) -> dict[str, Any]:
        adapter = _require_promotion_adapter()
        author = payload.get("author", "research_operator") if payload else "research_operator"
        doc = adapter.export(request_id, author=author)
        return {"status": "AVAILABLE", "data": doc}

    # Backtests: read-only projection of experiments that finished with a stored result.
    def _finished_experiments() -> list[dict[str, Any]]:
        if experiment_adapter is None:
            raise HTTPException(status_code=503, detail="RESEARCH_SOURCE_UNAVAILABLE")
        finished: list[dict[str, Any]] = []
        cursor: str | None = None
        seen: set[str] = set()
        while True:
            items, cursor, _total = experiment_adapter.list(limit=500, cursor=cursor)
            finished.extend(
                {**item, "name": (item.get("manifest") or {}).get("name")}
                for item in items
                if item.get("status") == "SUCCESS" and item.get("result") is not None
            )
            if not items or cursor is None or cursor in seen:
                break
            seen.add(cursor)
        return sorted(finished, key=lambda item: item["id"])

    finished_reports: dict[tuple[str, str], dict[str, Any]] = {}

    def _trade_report(item: dict[str, Any]) -> dict[str, Any]:
        """A finished run's trades never change: read them once per result digest, not per page."""
        digest = (item.get("result") or {}).get("result_digest")
        if item.get("status") != "SUCCESS" or not digest:
            return experiment_adapter.trade_report(item["id"])  # type: ignore[union-attr]
        key = (item["id"], str(digest))
        if key not in finished_reports:
            finished_reports[key] = experiment_adapter.trade_report(item["id"])  # type: ignore[union-attr]
        return finished_reports[key]

    finished_metrics: dict[tuple[str, ...], dict[str, Any]] = {}

    def _with_metrics(item: dict[str, Any]) -> dict[str, Any]:
        """Attach gross metrics computed from the experiment's closed trades (or why not)."""
        capital = (item.get("manifest") or {}).get("capital")
        try:
            fees = fee_resolver() if callable(fee_resolver) else None
            digest = (item.get("result") or {}).get("result_digest")
            # Same trades, capital and fees give the same metrics; Sharpe over thousands of
            # trades per run per listing was most of the Backtests page's time.
            key = (
                (item["id"], str(digest), json.dumps([capital, fees], sort_keys=True, default=str))
                if item.get("status") == "SUCCESS" and digest
                else None
            )
            if key is not None and key in finished_metrics:
                return {**item, **copy.deepcopy(finished_metrics[key])}
            report = _trade_report(item)
            window = (
                {"start": report.get("window_start"), "end": report.get("window_end")}
                if report.get("window_start") and report.get("window_end")
                else None
            )
            metrics = compute_gross_metrics(report["closed_trades"], capital, fees, window)
            if key is not None:
                finished_metrics[key] = copy.deepcopy({"performance": metrics, "window": window})
        except Exception as exc:
            reason = exc.detail if isinstance(exc, HTTPException) else type(exc).__name__
            metrics = {"basis": "GROSS", "status": "UNAVAILABLE", "reason": str(reason)}
            window = None
        return {**item, "performance": metrics, "window": window}

    finished_details: dict[tuple[str, ...], dict[str, Any]] = {}

    @app.get("/research/backtests/{experiment_id}/report")
    def get_backtest_report(experiment_id: str) -> dict[str, Any]:
        """Price path, every closed trade and the gate's calls of one finished backtest."""
        match = next((row for row in _finished_experiments() if row["id"] == experiment_id), None)
        if match is None:
            raise HTTPException(status_code=404, detail=f"ITEM_NOT_FOUND:backtests/{experiment_id}")
        fees = fee_resolver() if callable(fee_resolver) else None
        digest = str((match.get("result") or {}).get("result_digest"))
        # A finished result never changes: build once per digest (and fee schedule), not per view.
        key = (experiment_id, digest, json.dumps(fees, sort_keys=True, default=str))
        if key not in finished_details:
            report = _trade_report(match)
            artifact = experiment_adapter.download(experiment_id)  # type: ignore[union-attr]
            try:
                candles = experiment_adapter.dataset_candles(experiment_id)  # type: ignore[union-attr]
                candles_reason = None
            except Exception as exc:
                candles, candles_reason = None, str(exc) or type(exc).__name__
            finished_details[key] = build_backtest_detail(
                report,
                artifact,
                candles,
                candles_reason,
                (match.get("manifest") or {}).get("capital", "0"),
                fees,
            )
        return {"status": "AVAILABLE", "data": finished_details[key]}

    @app.get("/research/catalog")
    def get_catalog() -> dict[str, Any]:
        """Strategies and trained artifacts that exist, versus what the registries hold."""
        if catalog_reader is None:
            return {"status": "UNAVAILABLE", "reason": "CATALOG_NOT_CONFIGURED"}
        return {"status": "AVAILABLE", "data": catalog_reader()}

    @app.get("/research/factors")
    def get_factors() -> dict[str, Any]:
        """Registered feature sets (technical factors) with their point-in-time rules."""
        if factor_reader is None:
            return {"status": "UNAVAILABLE", "reason": "FACTOR_REGISTRY_NOT_CONFIGURED"}
        return factor_reader()

    @app.get("/research/scout")
    def get_scout() -> dict[str, Any]:
        """The scout's newest altcoin watchlist (Research only, never a signal)."""
        if scout_reader is None:
            return {"status": "UNAVAILABLE", "reason": "SCOUT_NOT_CONFIGURED"}
        return scout_reader()

    @app.get("/research/arenas")
    def get_arenas() -> dict[str, Any]:
        """Per-pair tournament boards for both arenas; each reports its own availability."""
        experiment_arena: dict[str, Any]
        can_rank = callable(getattr(experiment_adapter, "trade_report", None))
        if experiment_adapter is None or not can_rank:
            experiment_arena = {"status": "UNAVAILABLE", "reason": "EXPERIMENT_SOURCE_UNAVAILABLE"}
        else:
            finished = _finished_experiments()
            by_id = {item["id"]: item for item in finished}
            experiment_arena = build_experiment_arena(
                finished,
                lambda experiment_id: _trade_report(by_id[experiment_id]),
                fee_resolver() if callable(fee_resolver) else None,
            )
        tournament = tournament_adapter or repository.tournament_adapter
        if tournament is None:
            shadow_arena: dict[str, Any] = {
                "status": "UNAVAILABLE",
                "reason": "TOURNAMENT_SOURCE_UNAVAILABLE",
            }
        else:
            cohorts: list[dict[str, Any]] = []
            cursor: str | None = None
            while True:
                items, cursor, _total = tournament.list_cohorts(limit=500, cursor=cursor)
                cohorts.extend(items)
                if not items or cursor is None:
                    break
            shadow_arena = build_shadow_arena(cohorts, tournament.leaderboard)
        return {
            "status": "AVAILABLE",
            "data": {"experiment": experiment_arena, "shadow": shadow_arena},
        }

    @app.get("/research/{collection}")
    def get_collection(
        collection: str,
        limit: int = Query(default=50, ge=1, le=500),
        cursor: str | None = Query(default=None),
    ) -> dict[str, Any]:
        if collection not in VALID_COLLECTIONS:
            raise HTTPException(status_code=404, detail=f"UNKNOWN_COLLECTION:{collection}")

        if collection == "backtests":
            rows = _finished_experiments()
            total = len(rows)
            if cursor:
                rows = [row for row in rows if row["id"] > cursor]
            page = [_with_metrics(row) for row in rows[:limit]]
            return {
                "status": "AVAILABLE",
                "data": {
                    "collection": collection,
                    "items": page,
                    "next_cursor": page[-1]["id"] if len(rows) > limit else None,
                    "total_count": total,
                },
            }

        if collection == "experiments":
            backend = _require_experiments()
            if backend == "adapter":
                items, next_cursor, total = experiment_adapter.list(limit=limit, cursor=cursor)
            else:
                items = list(experiment_repo._experiments.values())
                next_cursor = None
                total = len(items)
            return {
                "status": "AVAILABLE",
                "data": {
                    "collection": collection,
                    "items": items,
                    "next_cursor": next_cursor,
                    "total_count": total,
                },
            }

        items, next_cursor, total = repository.list_collection(
            collection, limit=limit, cursor=cursor
        )
        return {
            "status": "AVAILABLE",
            "data": {
                "collection": collection,
                "items": items,
                "next_cursor": next_cursor,
                "total_count": total,
            },
        }

    @app.get("/research/{collection}/{item_id}")
    def get_item_detail(collection: str, item_id: str) -> dict[str, Any]:
        if collection not in VALID_COLLECTIONS:
            raise HTTPException(status_code=404, detail=f"UNKNOWN_COLLECTION:{collection}")

        if collection == "backtests":
            match = next((row for row in _finished_experiments() if row["id"] == item_id), None)
            if match is None:
                raise HTTPException(
                    status_code=404, detail=f"ITEM_NOT_FOUND:{collection}/{item_id}"
                )
            return {"status": "AVAILABLE", "data": _with_metrics(match)}

        if collection == "experiments":
            backend = _require_experiments()
            if backend == "adapter":
                item = experiment_adapter.get(item_id)
            else:
                item = experiment_repo.get_experiment(item_id)
            if item is None:
                raise HTTPException(
                    status_code=404, detail=f"ITEM_NOT_FOUND:{collection}/{item_id}"
                )
            return {"status": "AVAILABLE", "data": item}

        item = repository.get_item(collection, item_id)
        if item is None:
            raise HTTPException(status_code=404, detail=f"ITEM_NOT_FOUND:{collection}/{item_id}")

        return {"status": "AVAILABLE", "data": item}

    return app


__all__ = [
    "DurableAgentAdapter",
    "DurableCandidateAdapter",
    "DurableExperimentAdapter",
    "DurablePipelineDraftAdapter",
    "DurablePortfolioShadowAdapter",
    "DurablePromotionAdapter",
    "DurableTournamentAdapter",
    "ExperimentRepository",
    "LeaderboardStore",
    "PaperAgentStore",
    "PipelineDraftRepository",
    "ResearchAgent",
    "ResearchItem",
    "ResearchReadRepository",
    "TournamentRankItem",
    "check_known_components",
    "check_pipeline_cycle",
    "create_research_app",
    "form_to_graph",
    "graph_to_form",
]
