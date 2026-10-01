"""Active editor HTTP contract against isolated durable owners."""

import json

import pytest
from fastapi.testclient import TestClient

from indodax_lab.contracts.identity import ArtifactRef
from indodax_lab.pipelines.registry import PipelineService
from indodax_lab.web.research_api import (
    PipelineDraftRepository,
    ResearchReadRepository,
    create_research_app,
)
from tests.unit.lab.pipelines.test_pipeline_validation import (
    _publish_strategy,
    _ta_only,
    _workspace,
)


@pytest.fixture
def workspace(tmp_path):
    service, strategies, _ = _workspace(tmp_path)
    manifest = _ta_only(_publish_strategy(strategies, "C07"))
    client = TestClient(
        create_research_app(ResearchReadRepository(), PipelineDraftRepository(service=service))
    )
    yield client, service, manifest
    service.store.close()
    strategies.store.close()


def test_validate_yaml_clone_publish(workspace):
    client, service, manifest = workspace
    result = client.post(
        "/research/pipelines/validate", json={"manifest": manifest.model_dump(mode="json")}
    )
    assert result.status_code == 200
    validated = result.json()["data"]
    assert validated["valid"] is True
    assert service.store.list_drafts() == ()
    saved = client.post(
        "/research/pipelines/drafts", json={"manifest": manifest.model_dump(mode="json")}
    ).json()["data"]
    path = "/research/pipelines/drafts/" + saved["draft_id"]
    exported = client.get(path + "/yaml").json()["data"]
    assert exported["digest"] == validated["digest"] == saved["digest"]
    assert (
        client.post("/research/pipelines/validate", json={"yaml": exported["yaml"]}).json()["data"]
        == validated
    )
    clone = client.post(path + "/clone", json={"expected_revision": 1}).json()["data"]
    assert clone["draft_id"] != saved["draft_id"]
    assert clone["digest"] == saved["digest"]
    published = client.post(path + "/publish", json={"expected_revision": 1})
    assert published.status_code == 200
    assert published.json()["data"]["artifact_ref"]["sha256"] == saved["digest"]
    assert client.get(path).json()["data"] == saved


def test_stale_same_digest_clone_and_errors(workspace):
    client, service, manifest = workspace
    saved = service.create(manifest)
    service.update(saved.id, 1, manifest)
    path = "/research/pipelines/drafts/" + saved.id
    for action in ("clone", "publish"):
        assert client.post(path + "/" + action, json={"expected_revision": 1}).status_code == 409
        for revision in (True, 0, -1, "2", 1.5, None):
            assert (
                client.post(path + "/" + action, json={"expected_revision": revision}).status_code
                == 400
            )
        assert (
            client.post(
                "/research/pipelines/drafts/missing/" + action, json={"expected_revision": 1}
            ).status_code
            == 404
        )
    assert client.get("/research/pipelines/drafts/missing/yaml").status_code == 404
    invalid = manifest.model_dump(mode="json")
    invalid["nodes"][0]["output_port"] = "SignalIntent"
    report = client.post("/research/pipelines/validate", json={"manifest": invalid}).json()["data"]
    assert report["valid"] is False
    assert any(issue["node_id"] == "ds_1" for issue in report["errors"])
    for text in (
        "!!python/object/apply:os.system [secret]",
        "x: " + "a" * 70000,
        "x: " + "[" * 40 + "]" * 40,
    ):
        response = client.post("/research/pipelines/validate", json={"yaml": text})
        assert response.status_code == 400
        assert response.json() == {"detail": "PIPELINE_MANIFEST_INVALID"}


def test_absent_owner():
    client = TestClient(create_research_app(ResearchReadRepository()))
    assert client.post("/research/pipelines/validate", json={"manifest": {}}).status_code == 503
    for action in ("clone", "publish"):
        assert (
            client.post(
                "/research/pipelines/drafts/missing/" + action, json={"expected_revision": 1}
            ).status_code
            == 503
        )
    assert client.get("/research/pipelines/drafts/missing/yaml").status_code == 503


def test_publication_reopen_conflict_and_failure(workspace, monkeypatch):
    client, service, manifest = workspace
    saved = service.create(manifest)
    path = "/research/pipelines/drafts/" + saved.id
    ref = ArtifactRef.model_validate(
        client.post(path + "/publish", json={"expected_revision": 1}).json()["data"]["artifact_ref"]
    )
    conflict = service.create(
        manifest.model_copy(update={"dataset_timeframe_constraints": {"btc_idr": ("4h",)}})
    )
    response = client.post(
        "/research/pipelines/drafts/" + conflict.id + "/publish", json={"expected_revision": 1}
    )
    assert response.status_code == 409
    assert response.json()["detail"] == "IMMUTABLE_VERSION_CONFLICT"
    reopened = PipelineService(service.store.db_path, service.strategies, service.models)
    assert reopened.store.get_published(ref) == service.store.get_draft(saved.id)[1]
    assert reopened.store.get_draft(conflict.id)[0] == conflict
    reopened.store.close()

    def fail(*args):
        raise RuntimeError("private secret host path")

    monkeypatch.setattr(service, "clone", fail)
    monkeypatch.setattr(service, "validate", fail)
    assert client.post(path + "/clone", json={"expected_revision": 1}).json() == {
        "detail": "RESEARCH_SOURCE_UNAVAILABLE"
    }
    assert (
        client.post(
            "/research/pipelines/validate", json={"manifest": manifest.model_dump(mode="json")}
        ).status_code
        == 503
    )
    assert service.store.get_draft(saved.id)[0] == saved


def test_clone_race_and_transaction_rollback(workspace, monkeypatch):
    client, service, manifest = workspace
    saved = service.create(manifest)
    original_clone = service.clone
    second = PipelineService(service.store.db_path, service.strategies, service.models)

    def concurrent_update(ref):
        second.update(ref.id, ref.revision, manifest)
        return original_clone(ref)

    monkeypatch.setattr(service, "clone", concurrent_update)
    response = client.post(
        "/research/pipelines/drafts/" + saved.id + "/clone", json={"expected_revision": 1}
    )
    assert response.status_code == 409
    assert len(service.store.list_drafts()) == 1
    second.store.close()
    monkeypatch.setattr(service, "clone", original_clone)
    service.store._conn.execute(
        "CREATE TRIGGER reject_clone BEFORE INSERT ON pipeline_drafts "
        "BEGIN SELECT RAISE(ABORT, 'private failure'); END"
    )
    service.store._conn.commit()
    response = client.post(
        "/research/pipelines/drafts/" + saved.id + "/clone", json={"expected_revision": 2}
    )
    assert response.status_code == 503
    assert "private" not in response.text
    assert len(service.store.list_drafts()) == 1
    assert service.store.get_draft(saved.id)[0].revision == 2


@pytest.mark.parametrize("number", ["NaN", "Infinity", "-Infinity", "1e309"])
def test_nonfinite_manifest_returns_sanitized_400_without_saving(workspace, number):
    client, service, manifest = workspace
    payload = manifest.model_dump(mode="json")
    payload["ensemble_parameters"] = {"private": "NUMBER"}
    body = json.dumps({"manifest": payload}).replace('"NUMBER"', number)
    response = client.post(
        "/research/pipelines/validate", content=body, headers={"content-type": "application/json"}
    )
    assert response.status_code == 400
    assert response.json() == {"detail": "PIPELINE_MANIFEST_INVALID"}
    assert service.store.list_drafts() == ()


@pytest.mark.parametrize(
    "body", [None, "null", '"private-secret"', '["private-secret"]', "{private-secret", ""]
)
@pytest.mark.parametrize("operation", ["validate", "clone", "publish"])
def test_malformed_new_route_bodies_sanitized_without_mutation(workspace, body, operation):
    client, service, _ = workspace
    path = (
        "/research/pipelines/validate"
        if operation == "validate"
        else "/research/pipelines/drafts/missing/" + operation
    )
    response = client.post(path, content=body, headers={"content-type": "application/json"})
    assert response.status_code == 400
    assert response.json() == {"detail": "PIPELINE_MANIFEST_INVALID"}
    assert "private-secret" not in response.text
    assert service.store.list_drafts() == ()


def test_legacy_body_validation_contract_unchanged(workspace):
    client, _, _ = workspace
    assert client.post("/research/pipelines/drafts", json="private-secret").status_code == 422
