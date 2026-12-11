"""Verify that seed_local_research seeds complete, valid, readable research data."""

from __future__ import annotations

from pathlib import Path
from fastapi.testclient import TestClient

from scripts.dev_research_server import create_local_research_app
from scripts.seed_local_research import seed_research_workspace


def test_seed_research_workspace(tmp_path: Path) -> None:
    state_root = tmp_path / "research"
    results = seed_research_workspace(state_root)

    assert "strategies" in results
    assert len(results["strategies"]) >= 3
    assert results["experiment_completed"]
    assert results["experiment_ready"]
    assert results["candidate"]
    assert results["agent"]
    assert results["cohort"]
    assert results["promotion_request"]

    # Verify that Research API serves all collections from this seeded root
    # The demo path loads the seed's sample evidence; the deployed console never does (I2).
    app = create_local_research_app(
        state_root, enable_experiments=True, enable_lifecycle=True, seeded_evidence=True
    )
    with TestClient(app) as client:
        # Strategies
        strats_resp = client.get("/research/strategies")
        assert strats_resp.status_code == 200
        assert strats_resp.json()["data"]["total_count"] >= 3

        # Datasets
        datasets_resp = client.get("/research/datasets")
        assert datasets_resp.status_code == 200
        assert datasets_resp.json()["data"]["total_count"] >= 1

        # Pipelines
        pipes_resp = client.get("/research/pipelines")
        assert pipes_resp.status_code == 200
        assert pipes_resp.json()["data"]["total_count"] >= 2

        # Experiments
        exps_resp = client.get("/research/experiments")
        assert exps_resp.status_code == 200
        exp_items = exps_resp.json()["data"]["items"]
        assert len(exp_items) >= 2
        statuses = {item["status"] for item in exp_items}
        assert "SUCCESS" in statuses
        assert "VALIDATED" in statuses

        # Can run the VALIDATED experiment directly!
        ready_exp_id = results["experiment_ready"]
        run_resp = client.post(f"/research/experiments/{ready_exp_id}/run")
        assert run_resp.status_code == 200
        assert run_resp.json()["data"]["status"] == "SUCCESS"

        # Candidates
        cands_resp = client.get("/research/candidates")
        assert cands_resp.status_code == 200
        assert len(cands_resp.json()["data"]["items"]) >= 1

        # Agents
        agents_resp = client.get("/research/agents")
        assert agents_resp.status_code == 200
        assert len(agents_resp.json()["data"]["items"]) >= 1

        # Tournaments
        cohorts_resp = client.get("/research/tournament")
        assert cohorts_resp.status_code == 200
        assert len(cohorts_resp.json()["data"]["items"]) >= 1

        lb_resp = client.get("/research/tournament/cohort-alpha/leaderboard")
        assert lb_resp.status_code == 200
        lb = lb_resp.json()["data"]
        # The seeded agent has a real record but no forward data: UNAVAILABLE, never its seeded
        # numbers. The benchmark has no agent record; its recorded drawdown exceeds the limit.
        assert lb["entries"] == []
        reasons = {row["agent_id"]: row["reason"] for row in lb["excluded_entries"]}
        assert "AGENT_FORWARD_EVIDENCE_UNAVAILABLE" in reasons["agent-c07-shadow-01"]
        assert "agent-benchmark-02" in reasons

        # Portfolio Shadow
        shadow_resp = client.get("/research/portfolio-shadow")
        assert shadow_resp.status_code == 200
        assert len(shadow_resp.json()["data"]["items"]) >= 1

        # Promotions
        promo_resp = client.get("/research/promotions")
        assert promo_resp.status_code == 200
        assert len(promo_resp.json()["data"]["items"]) >= 1
