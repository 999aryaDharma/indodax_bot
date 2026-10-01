"""APP-04 temporary local startup contracts, no venue or Production state."""

import pytest
from fastapi.testclient import TestClient

from indodax_lab.strategies.store import StrategyService, StrategyStore
from scripts.dev_research_server import create_local_research_app
from tests.unit.lab.pipelines.test_pipeline_validation import _ta_only


def test_startup_failure_closes_all_created_durable_stores(tmp_path, monkeypatch):
    from indodax_lab.pipelines.registry import PipelineDraftStore
    from scripts import dev_research_server

    closed = []
    for name, owner in [("strategies", StrategyStore), ("pipelines", PipelineDraftStore)]:
        original = owner.close

        def close(store, original=original, name=name):
            closed.append(name)
            original(store)

        monkeypatch.setattr(owner, "close", close)

    def unavailable(*args, **kwargs):
        raise RuntimeError("TEST ONLY startup failure")

    monkeypatch.setattr(dev_research_server, "create_research_app", unavailable)
    with pytest.raises(RuntimeError, match="TEST ONLY"):
        create_local_research_app(tmp_path / "research")
    assert sorted(closed) == ["pipelines", "strategies"]


def test_local_research_uses_durable_owners_and_reopens_drafts(tmp_path):
    root = tmp_path / "research"
    strategies = StrategyService(StrategyStore(root / "strategies.sqlite"))
    draft = strategies.create_draft(strategies.builtin_manifest("C07"))
    ref = strategies.publish(draft.id, draft.revision)
    manifest = _ta_only(ref)
    strategies.store.close()
    with TestClient(create_local_research_app(root)) as client:
        rows = client.get("/research/strategies").json()["data"]["items"]
        assert rows[0]["artifact_ref"] == ref.model_dump()
        response = client.post(
            "/research/pipelines/drafts", json={"manifest": manifest.model_dump(mode="json")}
        )
        assert response.status_code == 200
        record = response.json()["data"]
    with TestClient(create_local_research_app(root)) as reopened:
        assert (
            reopened.get(f"/research/pipelines/drafts/{record['draft_id']}").json()["data"]
            == record
        )
        assert reopened.get("/research/pipelines").json()["data"]["items"][0]["revision"] == 1
    assert (root / "pipelines.sqlite").is_file()
    assert not any(
        "production" in str(path.relative_to(tmp_path)).lower() for path in tmp_path.rglob("*")
    )


def test_unconfigured_research_workflows_never_fabricate_empty_or_running(tmp_path):
    with TestClient(create_local_research_app(tmp_path / "research")) as client:
        for collection in [
            "experiments",
            "backtests",
            "candidates",
            "tournament",
            "agents",
            "portfolio-shadow",
        ]:
            response = client.get(f"/research/{collection}")
            assert response.status_code == 503
            assert response.json()["detail"] == "RESEARCH_SOURCE_UNAVAILABLE"
        assert (
            client.post("/research/experiments", json={"experiment_id": "not-real"}).status_code
            == 503
        )
        assert client.post("/research/experiments/not-real/run").status_code == 503
        assert client.get("/api/v1/production/overview").status_code == 404
        assert client.get("/research/datasets").status_code == 200
