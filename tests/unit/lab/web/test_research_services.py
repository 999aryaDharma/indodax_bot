"""Catalog identities are observations, never runtime or qualification authority."""

from urllib.parse import quote

from fastapi.testclient import TestClient

from indodax_lab.models.registry import ModelRegistry
from indodax_lab.pipelines.registry import PipelineService
from indodax_lab.strategies.store import StrategyService, StrategyStore
from indodax_lab.web.research_api import ResearchReadRepository, create_research_app
from tests.unit.lab.pipelines.test_pipeline_validation import _register_model, _ta_only


def test_service_catalog_identity_and_no_execution(tmp_path, monkeypatch):
    strategies = StrategyService(StrategyStore(tmp_path / "strategies.sqlite"))
    models = ModelRegistry(tmp_path / "models")
    pipelines = PipelineService(tmp_path / "pipelines.sqlite", strategies, models)
    draft = strategies.create_draft(strategies.builtin_manifest("C07"))
    ref = strategies.publish(draft.id, 1)
    draft = pipelines.create(_ta_only(ref))
    pipeline_ref = pipelines.publish(draft.id, 1)
    model_ref = _register_model(models, "model-local")
    models.put_bytes(b"unregistered synthetic bytes", kind="model",
                     artifact_id="orphan-local", version="1.0.0")
    def forbidden(*args, **kwargs):
        raise AssertionError("read attempted model execution/loading")
    monkeypatch.setattr(models, "load_verified", forbidden)
    client = TestClient(create_research_app(ResearchReadRepository(
        strategy_service=strategies, model_registry=models, pipeline_service=pipelines,
    )))
    strategy = client.get("/research/strategies").json()["data"]["items"][0]
    assert strategy["artifact_ref"] == ref.model_dump()
    assert strategy["verified"] is True
    assert strategy["runtime_eligible"] is None
    assert "is_qualified" not in strategy
    pipeline = client.get("/research/pipelines").json()["data"]["items"][0]
    assert pipeline["artifact_ref"] == pipeline_ref.model_dump()
    assert pipeline["status"] == "PUBLISHED"
    model_rows = client.get("/research/models").json()["data"]["items"]
    registered = next(row for row in model_rows if row["registered"])
    assert registered["artifact_ref"] == model_ref.model_dump()
    assert registered["verified"] is True
    orphan = next(row for row in model_rows if not row["registered"])
    assert orphan["artifact_ref"] is None
    assert orphan["verified"] is False
    assert orphan["runtime_eligible"] is False
    strategies.store.close()
    pipelines.store.close()


def test_research_adapter_legacy_contract_and_pagination(tmp_path):
    legacy = ResearchReadRepository()
    legacy.add_candidate("legacy", "a" * 64)
    assert legacy.get_item("candidates", "legacy")["id"] == "legacy"
    strategies = StrategyService(StrategyStore(tmp_path / "strategies.sqlite"))
    refs = []
    for version in ("1.0.0", "2.0.0+研究@editor?x=1"):
        manifest = strategies.builtin_manifest("C07").model_copy(update={"version": version})
        draft = strategies.create_draft(manifest)
        refs.append(strategies.publish(draft.id, 1))
    client = TestClient(create_research_app(ResearchReadRepository(strategy_service=strategies)))
    page = client.get("/research/strategies", params={"limit": 1}).json()["data"]
    assert page["total_count"] == 2
    assert page["items"][0]["artifact_ref"] == refs[0].model_dump()
    second = client.get("/research/strategies", params={"limit": 1,
        "cursor": page["next_cursor"]}).json()["data"]
    assert second["items"][0]["artifact_ref"] == refs[1].model_dump()
    assert second["next_cursor"] is None
    lookup = quote(second["items"][0]["id"], safe="")
    detail = client.get(f'/research/strategies/{lookup}').json()["data"]
    assert detail == second["items"][0]
    assert client.get("/research/strategies", params={"limit": 501}).status_code == 422
    strategies.store.close()


def test_startup_sweeps_again_once_a_killed_runs_lease_has_lapsed(monkeypatch) -> None:
    """A deploy left a run RUNNING with no worker: its lease was still live at the first sweep."""
    import threading as _threading
    from types import SimpleNamespace

    from indodax_lab.web import research_services
    from indodax_lab.web.research_services import DurableExperimentAdapter

    sweeps, slept, done = [], [], _threading.Event()
    monkeypatch.setattr(research_services.time, "sleep", slept.append)
    service = SimpleNamespace(
        recover_stale=lambda: sweeps.append(1) or (len(sweeps) == 2 and done.set()) or []
    )
    DurableExperimentAdapter(service).recover_all_in_background()  # type: ignore[arg-type]
    assert done.wait(5)
    assert slept == [0, research_services.STARTUP_RESWEEP_SECONDS] and len(sweeps) == 2
    assert research_services.STARTUP_RESWEEP_SECONDS > 60  # past the default job lease
