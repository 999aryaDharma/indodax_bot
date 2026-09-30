"""Integration tests for Research read models and dashboard navigation (RW8-01)."""

from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from indodax_lab.paper.portfolio_shadow import PortfolioShadowService
from indodax_lab.web.research_api import (
    LeaderboardStore,
    PaperAgentStore,
    ResearchAgent,
    ResearchReadRepository,
    TournamentRankItem,
    create_research_app,
)


@pytest.fixture
def repo(tmp_path: Path) -> ResearchReadRepository:
    agent_store = PaperAgentStore(tmp_path / "agents.db")
    shadow_service = PortfolioShadowService(root=tmp_path / "shadow")
    leaderboard_store = LeaderboardStore(tmp_path / "leaderboard.db")

    repository = ResearchReadRepository(
        agent_store=agent_store,
        shadow_service=shadow_service,
        leaderboard_store=leaderboard_store,
        db_root=tmp_path,
    )

    # Seed an agent with isolated namespace and candidate digest
    agent_store.create_agent(
        ResearchAgent(
            agent_id="agent-alpha-01",
            candidate_id="cand-001",
            candidate_digest="sha256-cand001digest1234567890",
            namespace="research.agent-alpha-01",
            strategy_id="strat-ema-cross",
            pair="btc_idr",
            status="ACTIVE",
            created_at_utc=datetime.now(UTC),
            updated_at_utc=datetime.now(UTC),
        )
    )

    # Seed tournament rankings with an uncomputed/unknown metric (None)
    leaderboard_store.record_rankings(
        cohort_id="cohort-q3-2026",
        items=[
            TournamentRankItem(
                rank=1,
                candidate_id="cand-001",
                agent_id="agent-alpha-01",
                score=Decimal("85.5"),
                sharpe_ratio=None,  # Unknown / uncomputed metric
                max_drawdown=Decimal("0.045"),
                win_rate=None,  # Unknown / uncomputed metric
                is_qualified=True,
            )
        ],
        as_of=datetime.now(UTC),
    )

    return repository


@pytest.fixture
def client(repo: ResearchReadRepository) -> TestClient:
    app = create_research_app(repo)
    return TestClient(app)


def test_rw8_01_0(client: TestClient, repo: ResearchReadRepository):
    """RW8-01-AC0: View values reconcile with authoritative store."""
    # Test agent read reconciles with agent store
    resp = client.get("/research/agents/agent-alpha-01")
    assert resp.status_code == 200
    data = resp.json()["data"]
    assert data["agent_id"] == "agent-alpha-01"
    assert data["candidate_id"] == "cand-001"
    assert data["strategy_id"] == "strat-ema-cross"
    assert data["status"] == "ACTIVE"

    # Test tournament leaderboard reconciles with leaderboard store
    tb_resp = client.get("/research/tournament")
    assert tb_resp.status_code == 200
    items = tb_resp.json()["data"]["items"]
    assert len(items) == 1
    assert items[0]["candidate_id"] == "cand-001"
    assert items[0]["score"] == "85.5"


def test_rw8_01_1(client: TestClient):
    """RW8-01-AC1: Unknown metric never displayed as zero."""
    resp = client.get("/research/tournament")
    assert resp.status_code == 200
    items = resp.json()["data"]["items"]
    first = items[0]

    # Invariants: uncomputed/unknown metrics must be null/None, NEVER '0' or 0
    assert first["sharpe_ratio"] is None
    assert first["win_rate"] is None
    assert first["sharpe_ratio"] != 0
    assert first["sharpe_ratio"] != "0"
    assert first["win_rate"] != 0
    assert first["win_rate"] != "0"


def test_rw8_01_2(client: TestClient):
    """RW8-01-AC2: Agent detail shows isolated namespace and candidate digest."""
    resp = client.get("/research/agents/agent-alpha-01")
    assert resp.status_code == 200
    data = resp.json()["data"]

    assert data["namespace"] == "research.agent-alpha-01"
    assert "production" not in data["namespace"]
    assert data["candidate_digest"] == "sha256-cand001digest1234567890"


def test_rw8_01_3(client: TestClient, repo: ResearchReadRepository):
    """RW8-01-AC3: Pagination stable under new records (cursor pagination)."""
    # Seed 10 candidate records with ordered IDs
    for idx in range(10):
        repo.add_candidate(
            candidate_id=f"cand-{idx:03d}",
            digest=f"digest-{idx:03d}",
            name=f"Candidate {idx}",
        )

    # Page 1: limit 4
    page1 = client.get("/research/candidates?limit=4")
    assert page1.status_code == 200
    p1_data = page1.json()["data"]
    assert len(p1_data["items"]) == 4
    assert [x["candidate_id"] for x in p1_data["items"]] == [
        "cand-000",
        "cand-001",
        "cand-002",
        "cand-003",
    ]
    cursor1 = p1_data["next_cursor"]
    assert cursor1 is not None

    # Insert a new record before and after cursor
    repo.add_candidate(candidate_id="cand-000-new", digest="d", name="Interrupted 0")
    repo.add_candidate(candidate_id="cand-999", digest="d", name="Later 999")

    # Page 2 using cursor1: continue precisely from cand-004 onwards without duplication
    page2 = client.get(f"/research/candidates?limit=4&cursor={cursor1}")
    assert page2.status_code == 200
    p2_data = page2.json()["data"]
    assert len(p2_data["items"]) == 4
    assert [x["candidate_id"] for x in p2_data["items"]] == [
        "cand-004",
        "cand-005",
        "cand-006",
        "cand-007",
    ]


def test_rw8_01_4(client: TestClient):
    """RW8-01-AC4: Read API cannot mutate or return private credentials."""
    # 1. Read API methods: Only GET/HEAD allowed
    post_resp = client.post("/research/agents", json={"agent_id": "hack"})
    assert post_resp.status_code == 405

    delete_resp = client.delete("/research/agents/agent-alpha-01")
    assert delete_resp.status_code == 405

    # 2. Check no credential leaks in any responses
    endpoints = [
        "/research/agents",
        "/research/agents/agent-alpha-01",
        "/research/candidates",
        "/research/tournament",
        "/research/portfolio-shadow",
    ]
    for ep in endpoints:
        resp = client.get(ep)
        assert resp.status_code == 200
        text_lower = resp.text.lower()
        for forbidden in ("api_key", "secret_key", "private_key", "password", "auth_token"):
            assert (
                forbidden not in text_lower
            ), f"Forbidden credential token {forbidden} found in {ep}"


def test_rw8_01_program_5(client: TestClient, repo: ResearchReadRepository):
    """RW8-01-AC5: Display coverage and Top 10 exclusions without zero defaults."""
    repo.seed_dataset_coverage(
        dataset_id="ds-btc-eth-2026",
        requested_start=datetime(2026, 1, 1, tzinfo=UTC),
        requested_end=datetime(2026, 6, 1, tzinfo=UTC),
        per_pair={
            "btc_idr": {"requested_bars": 1000, "actual_bars": 995, "missing": 5},
            "eth_idr": {"requested_bars": 1000, "actual_bars": 980, "missing": 20},
        },
        top_exclusions=[
            {"pair": "doge_idr", "reason": "INSUFFICIENT_VOLUME", "excluded_bars": 450},
            {"pair": "sol_idr", "reason": "CLOCK_DESYNC", "excluded_bars": 120},
        ],
    )

    resp = client.get("/research/coverage/ds-btc-eth-2026")
    assert resp.status_code == 200
    data = resp.json()["data"]

    assert data["dataset_id"] == "ds-btc-eth-2026"
    assert "btc_idr" in data["per_pair"]
    btc = data["per_pair"]["btc_idr"]
    assert btc["requested_bars"] == 1000
    assert btc["actual_bars"] == 995
    assert len(data["top_exclusions"]) == 2
    assert data["top_exclusions"][0]["pair"] == "doge_idr"
    # Ensure missing or incomplete rates are not defaulted to zero
    assert data.get("untracked_error_rate") is None
