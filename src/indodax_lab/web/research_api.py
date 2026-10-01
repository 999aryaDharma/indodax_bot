"""Research Workbench read models and API router (RW8-01)."""

from __future__ import annotations

import uuid
from collections.abc import Sequence
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path
from typing import Any, Generic, TypeVar

from fastapi import Depends, FastAPI, HTTPException, Query, Request
from pydantic import BaseModel, ConfigDict, Field

from indodax_lab.contracts.identity import ArtifactRef, manifest_digest
from indodax_lab.contracts.workbench import PipelineEdge, PipelineManifest, PipelineNode
from indodax_lab.pipelines.validation import canonicalize, import_yaml
from indodax_lab.web.research_services import DurablePipelineDraftAdapter, ResearchCatalog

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
        db_root: Path | None = None,
        *,
        dataset_registry: Any = None,
        strategy_service: Any = None,
        model_registry: Any = None,
        pipeline_service: Any = None,
        service_backed: bool = False,
    ) -> None:
        self.agent_store = agent_store
        self.shadow_store = shadow_store
        self.leaderboard_store = leaderboard_store
        self.agent_factory = agent_factory
        self.shadow_service = shadow_service
        self.tournament_service = tournament_service
        self.db_root = db_root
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

        # Dedicated logic for tournament
        if collection == "tournament":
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

        # Dedicated logic for agents
        if collection == "agents":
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

        if collection == "agents":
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


def create_research_app(
    repository: ResearchReadRepository,
    draft_repo: PipelineDraftRepository | None = None,
    experiment_repo: ExperimentRepository | None = None,
) -> FastAPI:
    """Build FastAPI application exposing read models and workbench endpoints for research."""
    app = FastAPI(title="Indodax Research Workbench API", version="1.0.0")
    if draft_repo is None:
        draft_repo = PipelineDraftRepository()
    if experiment_repo is None:
        experiment_repo = ExperimentRepository()

    @app.get("/research/coverage/{dataset_id}")
    def get_dataset_coverage(dataset_id: str) -> dict[str, Any]:
        coverage = repository.get_coverage(dataset_id)
        if coverage is None:
            raise HTTPException(status_code=404, detail="DATASET_COVERAGE_NOT_FOUND")
        return {"status": "AVAILABLE", "data": coverage}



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

    # Experiment Endpoints (RW8-02)
    @app.post("/research/experiments")
    def create_experiment(payload: dict[str, Any]) -> dict[str, Any]:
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

    @app.get("/research/experiments/{experiment_id}")
    def get_experiment(experiment_id: str) -> dict[str, Any]:
        exp = experiment_repo.get_experiment(experiment_id)
        if exp is None:
            raise HTTPException(status_code=404, detail=f"EXPERIMENT_NOT_FOUND:{experiment_id}")
        return {"status": "AVAILABLE", "data": exp}

    @app.post("/research/experiments/{experiment_id}/clone")
    def clone_experiment(experiment_id: str) -> dict[str, Any]:
        try:
            cloned = experiment_repo.clone_experiment(experiment_id)
        except KeyError as err:
            raise HTTPException(
                status_code=404, detail=f"EXPERIMENT_NOT_FOUND:{experiment_id}"
            ) from err
        return {"status": "AVAILABLE", "data": cloned}

    @app.post("/research/experiments/{experiment_id}/run")
    def run_experiment(experiment_id: str) -> dict[str, Any]:
        try:
            updated = experiment_repo.run_experiment(experiment_id)
        except KeyError as err:
            raise HTTPException(
                status_code=404, detail=f"EXPERIMENT_NOT_FOUND:{experiment_id}"
            ) from err
        return {"status": "AVAILABLE", "data": updated}

    @app.get("/research/{collection}")
    def get_collection(
        collection: str,
        limit: int = Query(default=50, ge=1, le=500),
        cursor: str | None = Query(default=None),
    ) -> dict[str, Any]:
        if collection not in VALID_COLLECTIONS:
            raise HTTPException(status_code=404, detail=f"UNKNOWN_COLLECTION:{collection}")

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

        item = repository.get_item(collection, item_id)
        if item is None and collection == "experiments":
            item = experiment_repo.get_experiment(item_id)
        if item is None:
            raise HTTPException(status_code=404, detail=f"ITEM_NOT_FOUND:{collection}/{item_id}")

        return {"status": "AVAILABLE", "data": item}

    return app


__all__ = [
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
