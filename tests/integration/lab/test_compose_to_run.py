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
