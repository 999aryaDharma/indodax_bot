"""APP-01: real durable owners, temporary Research state only."""

import hashlib
from datetime import UTC, datetime

import pytest
from fastapi.testclient import TestClient

from indodax_lab.contracts.identity import manifest_digest
from indodax_lab.data.dataset_registry import DatasetRegistry, DatasetRequest
from indodax_lab.models.registry import ModelRegistry
from indodax_lab.pipelines.registry import PipelineService
from indodax_lab.strategies.store import StrategyService, StrategyStore
from indodax_lab.web.research_api import (
    ExperimentRepository,
    PipelineDraftRepository,
    ResearchReadRepository,
    create_research_app,
)
from tests.unit.lab.pipelines.test_pipeline_validation import _ta_only


def workspace(tmp_path):
    strategies = StrategyService(StrategyStore(tmp_path / "strategies.sqlite"))
    models = ModelRegistry(tmp_path / "models")
    pipelines = PipelineService(tmp_path / "pipelines.sqlite", strategies, models)
    draft = strategies.create_draft(strategies.builtin_manifest("C07"))
    ref = strategies.publish(draft.id, draft.revision)
    return pipelines, _ta_only(ref)


def test_pipeline_draft_survives_reopen(tmp_path):
    service, manifest = workspace(tmp_path)
    repo = PipelineDraftRepository(service=service)
    first = repo.create_draft(manifest)
    updated_manifest = manifest.model_copy(update={"version": "2.0.0"})
    updated = repo.update_draft(first["draft_id"], 1, updated_manifest)
    assert updated["revision"] == 2
    owner_ref, owner_manifest = service.store.get_draft(first["draft_id"])
    assert updated["digest"] == owner_ref.digest
    assert updated["manifest"] == owner_manifest.model_dump(mode="json")
    client = TestClient(create_research_app(ResearchReadRepository(pipeline_service=service),
                                          draft_repo=repo))
    row = client.get("/research/pipelines").json()["data"]["items"][0]
    assert row["draft_id"] == first["draft_id"]
    assert row["revision"] == 2
    assert row["status"] == "DRAFT"
    assert row["digest"] == updated["digest"]
    assert client.get(f'/research/pipelines/{row["id"]}').json()["data"] == row
    service.store.close()
    reopened = PipelineService(tmp_path / "pipelines.sqlite", service.strategies, service.models)
    assert PipelineDraftRepository(service=reopened).get_draft(first["draft_id"]) == updated
    reopened_client = TestClient(create_research_app(
        ResearchReadRepository(pipeline_service=reopened),
        draft_repo=PipelineDraftRepository(service=reopened),
    ))
    assert reopened_client.get("/research/pipelines").json()["data"]["items"] == [row]
    reopened.store.close()
    service.strategies.store.close()


@pytest.mark.parametrize("payload", [{"yaml": "private-secret: ["},
                                      {"manifest": []}, {"manifest": {"nodes": ["bad"]}}])
def test_invalid_pipeline_payload_is_redacted(payload):
    client = TestClient(create_research_app(ResearchReadRepository()))
    response = client.post("/research/pipelines/drafts", json=payload)
    assert response.status_code == 400
    assert "private-secret" not in response.text


def test_pipeline_invalid_refs_and_stale_revision_are_atomic(tmp_path):
    service, manifest = workspace(tmp_path)
    repo = PipelineDraftRepository(service=service)
    original = repo.create_draft(manifest)
    client = TestClient(create_research_app(ResearchReadRepository(), draft_repo=repo))
    for ref in (
        manifest.component_refs[0].model_copy(update={"id": "unknown"}),
        manifest.component_refs[0].model_copy(update={"sha256": "f" * 64}),
    ):
        invalid = manifest.model_copy(update={"component_refs": (ref,)})
        with pytest.raises(ValueError):
            repo.update_draft(original["draft_id"], 1, invalid)
        response = client.patch(f'/research/pipelines/drafts/{original["draft_id"]}',
            json={"expected_revision": 1, "manifest": invalid.model_dump(mode="json")})
        assert response.status_code == 400
        assert repo.get_draft(original["draft_id"]) == original
    with pytest.raises(ValueError, match="STALE_DRAFT_REVISION"):
        repo.update_draft(original["draft_id"], 0, manifest)
    assert repo.get_draft(original["draft_id"]) == original
    response = client.patch(f'/research/pipelines/drafts/{original["draft_id"]}',
        json={"expected_revision": 0, "manifest": manifest.model_dump(mode="json")})
    assert response.status_code == 409
    assert response.json()["detail"] == "STALE_DRAFT_REVISION"
    assert client.get("/research/pipelines/drafts/missing").status_code == 404
    service.store.close()
    service.strategies.store.close()


@pytest.mark.parametrize("extra", [{}, {"pipeline_manifest": {"nodes": []}}])
def test_missing_pipeline_draft_refuses_experiment_creation(extra):
    experiments = ExperimentRepository()
    client = TestClient(create_research_app(ResearchReadRepository(), experiment_repo=experiments))
    response = client.post("/research/experiments", json={
        "experiment_id": "must-not-exist", "pipeline_draft_id": "missing", **extra,
    })
    assert response.status_code == 404
    assert experiments.get_experiment("must-not-exist") is None


def test_dataset_detail_coverage_and_source_failure(tmp_path):
    start, end = datetime(2024, 1, 1, tzinfo=UTC), datetime(2024, 1, 2, tzinfo=UTC)
    content = b"synthetic isolated partition"
    registry = DatasetRegistry(tmp_path, fetch_provider=lambda request: [{
        "row_count": 24, "sha256": hashlib.sha256(content).hexdigest(), "bytes": content,
        "start_ts": request.start.isoformat(), "end_ts": request.end.isoformat(),
    }])
    manifest = registry.create(DatasetRequest(
        venue="indodax", pair="btcidr", timeframe="1h", start=start, end=end,
        source_id="synthetic", source_version="v1", version="v1",
    ))
    second = registry.extend(manifest.to_artifact_ref(), DatasetRequest(
        venue="indodax", pair="btcidr", timeframe="1h", start=start,
        end=datetime(2024, 1, 3, tzinfo=UTC), source_id="synthetic",
        source_version="v1", version="v2",
    ))
    reader = DatasetRegistry(tmp_path)  # No provider, no fetch during reads.
    client = TestClient(create_research_app(ResearchReadRepository(dataset_registry=reader)))
    rows = client.get("/research/datasets").json()["data"]["items"]
    row = next(item for item in rows if item["version"] == "v1")
    assert row["artifact_ref"]["sha256"] == manifest_digest(manifest)
    detail = client.get(f'/research/datasets/{row["id"]}').json()["data"]
    assert detail["manifest"]["quality_report_ref"] == manifest.quality_report_ref.model_dump()
    coverage = client.get(f'/research/coverage/{row["id"]}').json()["data"]
    assert coverage["per_pair"]["btcidr"]["bar_count"] == 24
    assert coverage["untracked_error_rate"] is None
    second_row = next(item for item in rows if item["version"] == "v2")
    assert second_row["artifact_ref"] == second.to_artifact_ref().model_dump()
    second_coverage = client.get(f'/research/coverage/{second_row["id"]}').json()["data"]
    assert second_coverage["per_pair"]["btcidr"]["bar_count"] == 48
    assert coverage["requested_end"] != second_coverage["requested_end"]
    bad_id = row["id"][:-1] + ("0" if row["id"][-1] != "0" else "1")
    assert client.get(f'/research/datasets/{bad_id}').status_code == 404
    assert client.get(f'/research/coverage/{bad_id}').status_code == 404
    absent = TestClient(create_research_app(ResearchReadRepository(dataset_registry=None,
        service_backed=True)))
    assert absent.get("/research/datasets").status_code == 503
    assert absent.get("/research/coverage/missing").status_code == 503
    reader.list_datasets = lambda: (_ for _ in ()).throw(RuntimeError("private-secret"))
    response = client.get("/research/datasets")
    assert response.status_code == 503
    assert "private-secret" not in response.text


@pytest.mark.parametrize("content", ["{broken secret",
    '{"catalog_version": "invalid", "entries": []}',
    '{"catalog_version": "dataset-catalog-v1"}', '[]',
    '{"catalog_version": "dataset-catalog-v1", "entries": {}}'])
def test_corrupt_dataset_catalog_is_unavailable(tmp_path, content):
    (tmp_path / "dataset_catalog.json").write_text(content, encoding="utf-8")
    registry = DatasetRegistry(tmp_path)
    client = TestClient(create_research_app(ResearchReadRepository(dataset_registry=registry)))
    response = client.get("/research/datasets")
    assert response.status_code == 503
    assert "secret" not in response.text
    assert client.get("/research/coverage/unknown").status_code == 503


@pytest.mark.parametrize("operation", ["create", "update"])
def test_pipeline_storage_failure_is_unavailable(tmp_path, monkeypatch, operation):
    service, manifest = workspace(tmp_path)
    repo = PipelineDraftRepository(service=service)
    original = repo.create_draft(manifest)
    client = TestClient(create_research_app(ResearchReadRepository(), draft_repo=repo),
                        raise_server_exceptions=False)

    def fail(*args, **kwargs):
        raise OSError("private-storage-secret")

    monkeypatch.setattr(service.store, f"{operation}_draft", fail)
    payload = {"manifest": manifest.model_dump(mode="json"), "expected_revision": 1}
    if operation == "create":
        response = client.post("/research/pipelines/drafts", json=payload)
    else:
        response = client.patch(f'/research/pipelines/drafts/{original["draft_id"]}',
                                json=payload)
    assert response.status_code == 503
    assert response.json()["detail"] == "RESEARCH_SOURCE_UNAVAILABLE"
    assert "private-storage-secret" not in response.text
    assert repo.get_draft(original["draft_id"]) == original
    service.store.close()
    service.strategies.store.close()


def test_configured_empty_dataset_source_is_available(tmp_path):
    client = TestClient(create_research_app(
        ResearchReadRepository(dataset_registry=DatasetRegistry(tmp_path))
    ))
    assert client.get("/research/datasets").json() == {
        "status": "AVAILABLE", "data": {"collection": "datasets", "items": [],
        "next_cursor": None, "total_count": 0},
    }
