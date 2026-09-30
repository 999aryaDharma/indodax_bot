"""Research Workbench read models and API router (RW8-01)."""

from __future__ import annotations

from collections.abc import Sequence
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path
from typing import Any, Generic, TypeVar

from fastapi import FastAPI, HTTPException, Query
from pydantic import BaseModel, ConfigDict, Field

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
    ) -> None:
        self.agent_store = agent_store
        self.shadow_store = shadow_store
        self.leaderboard_store = leaderboard_store
        self.agent_factory = agent_factory
        self.shadow_service = shadow_service
        self.tournament_service = tournament_service
        self.db_root = db_root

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
        return self._coverages.get(dataset_id)

    def list_collection(
        self,
        collection: str,
        limit: int = 50,
        cursor: str | None = None,
    ) -> tuple[list[dict[str, Any]], str | None, int]:
        if collection not in VALID_COLLECTIONS:
            raise KeyError(f"UNKNOWN_COLLECTION:{collection}")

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


def create_research_app(repository: ResearchReadRepository) -> FastAPI:
    """Build FastAPI application exposing read models for research workbench."""
    app = FastAPI(title="Indodax Research Workbench API", version="1.0.0")

    @app.get("/research/coverage/{dataset_id}")
    def get_dataset_coverage(dataset_id: str) -> dict[str, Any]:
        coverage = repository.get_coverage(dataset_id)
        if coverage is None:
            raise HTTPException(status_code=404, detail="DATASET_COVERAGE_NOT_FOUND")
        return {"status": "AVAILABLE", "data": coverage}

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
        if item is None:
            raise HTTPException(status_code=404, detail=f"ITEM_NOT_FOUND:{collection}/{item_id}")

        return {"status": "AVAILABLE", "data": item}

    return app


__all__ = [
    "LeaderboardStore",
    "PaperAgentStore",
    "ResearchAgent",
    "ResearchItem",
    "ResearchReadRepository",
    "TournamentRankItem",
    "create_research_app",
]
