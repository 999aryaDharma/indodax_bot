"""A pipeline composed in the Workbench must be compilable and runnable end to end.

Draft -> publish -> compile plan -> create experiment -> validate -> run, over the real Research
API, on a seeded temp root (never the operator's research state).
"""

from __future__ import annotations

import copy
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from scripts.dev_research_server import create_local_research_app
from scripts.seed_local_research import seed_research_workspace


@pytest.fixture()
def client(tmp_path: Path):
    root = tmp_path / "research"
    seed_research_workspace(root)
    app = create_local_research_app(root, enable_experiments=True, enable_lifecycle=True)
    with TestClient(app) as test_client:
        yield test_client


def items(client: TestClient, collection: str) -> list[dict]:
    return client.get(f"/research/{collection}").json()["data"]["items"]


def composed_manifest(client: TestClient, pipeline_id: str, strategy_id: str = "BTC-C07") -> dict:
    base = next(
        p
        for p in items(client, "pipelines")
        if p["manifest"]["pipeline_id"] == "pipe_c07_mean_reversion"
    )
    manifest = copy.deepcopy(base["manifest"])
    manifest["pipeline_id"] = pipeline_id
    strategy = next(
        s for s in items(client, "strategies") if s["manifest"]["strategy_id"] == strategy_id
    )
    manifest["component_refs"] = [strategy["artifact_ref"]]
    for node in manifest["nodes"]:
        if node["kind"] == "ta":
            node["node_id"] = strategy_id
    for edge in manifest["edges"]:
        for key in ("source_node", "target_node"):
            if edge[key] in {"BTC-C07"}:
                edge[key] = strategy_id
    return manifest


def publish(client: TestClient, manifest: dict) -> dict:
    created = client.post("/research/pipelines/drafts", json={"manifest": manifest})
    assert created.status_code == 200, created.text
    draft = created.json()["data"]
    published = client.post(
        f"/research/pipelines/drafts/{draft['draft_id']}/publish",
        json={"expected_revision": draft["revision"]},
    )
    assert published.status_code == 200, published.text
    return published.json()["data"]["artifact_ref"]


def test_a_composed_pipeline_compiles_validates_and_runs(client: TestClient) -> None:
    pipeline_ref = publish(client, composed_manifest(client, "pipe_composed_e2e"))
    dataset = items(client, "datasets")[0]

    plan = client.post(
        "/research/pipelines/plans",
        json={"pipeline_ref": pipeline_ref, "dataset_ref": dataset["artifact_ref"], "seed": 7},
    )
    assert plan.status_code == 200, plan.text
    assert plan.json()["data"]["ordered_feature_names"][0] == "close"
    assert plan.json()["data"]["universe"] == ["btc_idr"]

    created = client.post(
        "/research/experiments",
        json={
            "manifest": {
                "name": "composed e2e",
                "dataset_ref": dataset["artifact_ref"],
                "pipeline_ref": pipeline_ref,
                "policy_version": "1.0.0",
                "seed": 7,
                "pairs": ["btc_idr"],
                "capital": "10000000",
            }
        },
    )
    assert created.status_code == 200, created.text
    experiment_id = created.json()["data"]["experiment_id"]
    validated = client.post(f"/research/experiments/{experiment_id}/validate")
    assert validated.json()["data"]["validation"]["valid"] is True
    ran = client.post(f"/research/experiments/{experiment_id}/run")
    assert ran.status_code == 200
    assert ran.json()["data"]["status"] == "SUCCESS"


def test_a_model_component_is_refused_with_a_reason_not_a_late_failure(client: TestClient) -> None:
    manifest = composed_manifest(client, "pipe_with_model")
    manifest["component_refs"].append(
        {
            "kind": "model_artifact",
            "id": "M02",
            "version": "1",
            "sha256": "a" * 64,
            "schema_version": "v1",
        }
    )
    base = client.post("/research/pipelines/validate", json={"manifest": manifest})
    if base.status_code != 200 or not base.json()["data"]["valid"]:
        pytest.skip("the pipeline validator already rejects an unregistered model reference")
    pipeline_ref = publish(client, manifest)
    dataset = items(client, "datasets")[0]
    plan = client.post(
        "/research/pipelines/plans",
        json={"pipeline_ref": pipeline_ref, "dataset_ref": dataset["artifact_ref"], "seed": 1},
    )
    assert plan.status_code == 400
    assert plan.json()["detail"].startswith("COMPONENT_NOT_EXECUTABLE")


def test_a_dataset_the_pipeline_does_not_allow_is_refused(client: TestClient) -> None:
    manifest = composed_manifest(client, "pipe_wrong_pair")
    manifest["dataset_timeframe_constraints"] = {"eth_idr": ["1h"]}
    pipeline_ref = publish(client, manifest)
    dataset = items(client, "datasets")[0]
    plan = client.post(
        "/research/pipelines/plans",
        json={"pipeline_ref": pipeline_ref, "dataset_ref": dataset["artifact_ref"], "seed": 1},
    )
    assert plan.status_code == 400
    assert plan.json()["detail"].startswith("DATASET_NOT_ALLOWED_BY_PIPELINE")


def test_an_unpublished_pipeline_cannot_be_compiled(client: TestClient) -> None:
    dataset = items(client, "datasets")[0]
    ghost = {
        "kind": "pipeline_manifest",
        "id": "nope",
        "version": "1.0.0",
        "sha256": "b" * 64,
        "schema_version": "v1",
    }
    plan = client.post(
        "/research/pipelines/plans",
        json={"pipeline_ref": ghost, "dataset_ref": dataset["artifact_ref"], "seed": 1},
    )
    assert plan.status_code == 400
    assert plan.json()["detail"].startswith("PIPELINE_NOT_PUBLISHED")


def test_a_malformed_request_is_a_400(client: TestClient) -> None:
    assert client.post("/research/pipelines/plans", json={"pipeline_ref": {}}).status_code == 400


def test_a_background_run_returns_at_once_and_finishes_on_its_own(client: TestClient) -> None:
    import time

    pipeline_ref = publish(client, composed_manifest(client, "pipe_background"))
    dataset = items(client, "datasets")[0]
    client.post(
        "/research/pipelines/plans",
        json={"pipeline_ref": pipeline_ref, "dataset_ref": dataset["artifact_ref"], "seed": 7},
    )
    created = client.post(
        "/research/experiments",
        json={
            "manifest": {
                "name": "bg",
                "dataset_ref": dataset["artifact_ref"],
                "pipeline_ref": pipeline_ref,
                "policy_version": "1.0.0",
                "seed": 7,
                "pairs": ["btc_idr"],
                "capital": "10000000",
            }
        },
    )
    experiment_id = created.json()["data"]["experiment_id"]
    client.post(f"/research/experiments/{experiment_id}/validate")
    started = client.post(f"/research/experiments/{experiment_id}/run?background=true")
    assert started.status_code == 200
    deadline = time.time() + 120
    status = started.json()["data"]["status"]
    while status not in {"SUCCESS", "FAILED"} and time.time() < deadline:
        time.sleep(0.5)
        status = client.get(f"/research/experiments/{experiment_id}").json()["data"]["status"]
    assert status == "SUCCESS"


def test_a_background_run_of_an_unvalidated_experiment_is_refused(client: TestClient) -> None:
    dataset = items(client, "datasets")[0]
    pipeline_ref = publish(client, composed_manifest(client, "pipe_bg_refused"))
    created = client.post(
        "/research/experiments",
        json={
            "manifest": {
                "name": "bg2",
                "dataset_ref": dataset["artifact_ref"],
                "pipeline_ref": pipeline_ref,
                "policy_version": "1.0.0",
                "seed": 1,
                "pairs": ["btc_idr"],
                "capital": "10000000",
            }
        },
    )
    experiment_id = created.json()["data"]["experiment_id"]
    refused = client.post(f"/research/experiments/{experiment_id}/run?background=true")
    assert refused.status_code == 400
    assert refused.json()["detail"].startswith("RUN_NOT_VALIDATED")


def test_a_run_keeps_its_lease_alive_while_it_replays(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    from indodax_lab.orchestration.queue import SqliteJobQueue

    beats: list[str] = []
    original = SqliteJobQueue.heartbeat

    def counting(self, *args, **kwargs):  # type: ignore[no-untyped-def]
        beats.append(args[0])
        return original(self, *args, **kwargs)

    monkeypatch.setattr(SqliteJobQueue, "heartbeat", counting)
    pipeline_ref = publish(client, composed_manifest(client, "pipe_lease"))
    dataset = items(client, "datasets")[0]
    client.post(
        "/research/pipelines/plans",
        json={"pipeline_ref": pipeline_ref, "dataset_ref": dataset["artifact_ref"], "seed": 7},
    )
    experiment_id = client.post(
        "/research/experiments",
        json={
            "manifest": {
                "name": "lease",
                "dataset_ref": dataset["artifact_ref"],
                "pipeline_ref": pipeline_ref,
                "policy_version": "1.0.0",
                "seed": 7,
                "pairs": ["btc_idr"],
                "capital": "10000000",
            }
        },
    ).json()["data"]["experiment_id"]
    client.post(f"/research/experiments/{experiment_id}/validate")
    ran = client.post(f"/research/experiments/{experiment_id}/run")
    assert ran.json()["data"]["status"] == "SUCCESS"
    # one at publication, plus one every 25 replayed bars (the seeded dataset has 120)
    assert len([job for job in beats if job == f"rw3_{experiment_id}"]) >= 5


def test_recovering_an_experiment_that_is_not_running_is_refused(client: TestClient) -> None:
    dataset = items(client, "datasets")[0]
    pipeline_ref = publish(client, composed_manifest(client, "pipe_recover_refused"))
    created = client.post(
        "/research/experiments",
        json={
            "manifest": {
                "name": "rec",
                "dataset_ref": dataset["artifact_ref"],
                "pipeline_ref": pipeline_ref,
                "policy_version": "1.0.0",
                "seed": 1,
                "pairs": ["btc_idr"],
                "capital": "10000000",
            }
        },
    )
    experiment_id = created.json()["data"]["experiment_id"]
    refused = client.post(f"/research/experiments/{experiment_id}/recover")
    assert refused.status_code == 400
    assert refused.json()["detail"].startswith("RECOVER_NOT_RUNNING")
    assert client.post("/research/experiments/not-real/recover").status_code == 404


def _run_experiment(client: TestClient, pipeline_ref: dict) -> str:
    dataset = items(client, "datasets")[0]
    plan = client.post(
        "/research/pipelines/plans",
        json={"pipeline_ref": pipeline_ref, "dataset_ref": dataset["artifact_ref"], "seed": 7},
    )
    assert plan.status_code == 200, plan.text
    created = client.post(
        "/research/experiments",
        json={
            "manifest": {
                "name": "to shadow",
                "dataset_ref": dataset["artifact_ref"],
                "pipeline_ref": pipeline_ref,
                "policy_version": "1.0.0",
                "seed": 7,
                "pairs": ["btc_idr"],
                "capital": "10000000",
            }
        },
    )
    experiment_id = created.json()["data"]["experiment_id"]
    client.post(f"/research/experiments/{experiment_id}/validate")
    ran = client.post(f"/research/experiments/{experiment_id}/run")
    assert ran.json()["data"]["status"] == "SUCCESS", ran.text
    return experiment_id


def test_an_experiment_becomes_a_candidate_and_a_shadow_agent_over_the_api(
    client: TestClient, tmp_path: Path
) -> None:
    """MVP path: the server packages from its own experiment record, never from client paths."""
    from indodax_lab.paper.research_composition import build_agent_factory

    pipeline_ref = publish(client, composed_manifest(client, "pipe_to_shadow"))
    experiment_id = _run_experiment(client, pipeline_ref)

    packaged = client.post(
        "/research/candidates/package",
        json={"experiment_id": experiment_id, "review_ref": "review-owner-01"},
    )
    assert packaged.status_code == 200, packaged.text
    candidate = packaged.json()["data"]
    assert candidate["completed_experiment_ref"]["id"] == experiment_id
    moved = client.post(
        f"/research/candidates/{candidate['candidate_id']}/transition",
        json={"event": "SHADOW_REGISTER", "note": "forward shadow"},
    )
    assert moved.status_code == 200, moved.text

    registered = client.post(
        "/research/agents",
        json={
            "agent_id": "agent-btc-c07",
            "candidate_id": candidate["candidate_id"],
            "pair": "btc_idr",
            "interval": "1h",
            "initial_virtual_cash": "500000",
            "cohort_id": "cohort-btc",
        },
    )
    assert registered.status_code == 200, registered.text
    agent = registered.json()["data"]
    assert agent["canonical_feed_identity"] == "indodax:public:BTC/IDR:1h"
    assert client.post("/research/agents/agent-btc-c07/start").status_code == 200

    root = Path(client.app.state.research_root)
    factory = build_agent_factory(root)
    runtime = factory._resolve_behavior("agent-btc-c07").runtime
    assert runtime._strategy.specification.strategy_id == "C07"


def test_client_supplied_experiment_evidence_cannot_replace_the_servers(
    client: TestClient,
) -> None:
    pipeline_ref = publish(client, composed_manifest(client, "pipe_forged"))
    experiment_id = _run_experiment(client, pipeline_ref)
    forged = client.post(
        "/research/candidates/package",
        json={
            "experiment_id": experiment_id,
            "review_ref": "review-owner-01",
            "experiment_evidence": {"result_digest": "f" * 64, "artifact_path": "C:/x.json"},
        },
    )
    assert forged.status_code == 400
    assert "EXPERIMENT_EVIDENCE_MISMATCH" in forged.text


def test_an_agent_needs_a_candidate_admitted_to_shadow(client: TestClient) -> None:
    pipeline_ref = publish(client, composed_manifest(client, "pipe_not_admitted"))
    experiment_id = _run_experiment(client, pipeline_ref)
    candidate = client.post(
        "/research/candidates/package",
        json={"experiment_id": experiment_id, "review_ref": "review-owner-01"},
    ).json()["data"]
    refused = client.post(
        "/research/agents",
        json={
            "agent_id": "agent-early",
            "candidate_id": candidate["candidate_id"],
            "pair": "btc_idr",
            "interval": "1h",
            "initial_virtual_cash": "500000",
            "cohort_id": "cohort-btc",
        },
    )
    assert refused.status_code == 400
    assert "CANDIDATE_NOT_ADMITTED_TO_SHADOW" in refused.text
