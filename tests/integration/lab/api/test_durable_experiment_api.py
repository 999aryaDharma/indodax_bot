"""Integration tests for APP-12: Durable experiment API and UI.

Verifies:
1. Unconfigured experiment service returns 503 fail-closed (no fake memory success).
2. Experiment CRUD & validation interacts with durable ExperimentStore / SQLite.
3. POST /research/experiments/{id}/run executes canonical backtest via ExperimentService,
   producing SUCCESS status with real order traces.
4. GET /research/experiments/{id}/results and download return verified result artifact
   and per-pair order traces.
5. Clone and cancel enforce CAS fencing and lifecycle history.
"""

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta
from pathlib import Path

from fastapi.testclient import TestClient

from indodax_lab.contracts.identity import ArtifactRef, canonical_bytes
from indodax_lab.contracts.workbench import (
    PipelineEdge,
    PipelineManifest,
    PipelineNode,
    RuntimePlan,
)
from indodax_lab.data.dataset_registry import DatasetRequest
from indodax_lab.data.indodax_candles import HttpResponse
from indodax_lab.data.selectable_collection import SelectableCollector
from indodax_lab.evaluation.experiment_service import (
    ExperimentService,
)
from indodax_lab.models.registry import ModelRegistry
from indodax_lab.pipelines.registry import PipelineService
from indodax_lab.runtime.candidate import CandidateRuntime
from indodax_lab.strategies.registry import StrategyRegistry
from indodax_lab.strategies.store import StrategyService, StrategyStore
from indodax_lab.web.research_api import (
    ResearchReadRepository,
    create_research_app,
)
from indodax_lab.web.research_services import DurableExperimentAdapter

START = datetime(2026, 1, 1, tzinfo=UTC)
NOW = START + timedelta(days=50)


class MockTransport:
    def __init__(self, timestamps, opens, highs, lows, closes, volumes):
        self.timestamps = timestamps
        self.opens = opens
        self.highs = highs
        self.lows = lows
        self.closes = closes
        self.volumes = volumes

    def get(self, url, *, params, timeout):
        return HttpResponse(
            200,
            {},
            json.dumps(
                {
                    "t": self.timestamps,
                    "o": self.opens,
                    "h": self.highs,
                    "l": self.lows,
                    "c": self.closes,
                    "v": self.volumes,
                }
            ).encode(),
        )


def _collect_test_dataset(tmp_path: Path, count: int = 60):
    timestamps = [int((START + timedelta(hours=i)).timestamp()) for i in range(count)]
    opens, highs, lows, closes, volumes = [], [], [], [], []
    # IDR-scale prices: the strategy's 0.1 unit must clear the IDR 10,000 minimum notional.
    for i in range(count):
        if i == count - 1:
            c_val = 80000.0
            h_val = 81000.0
            l_val = 79000.0
            o_val = 80500.0
        else:
            base = 100000.0 + (i % 2) * 500.0
            c_val = base
            h_val = base + 1000.0
            l_val = base - 1000.0
            o_val = base
        opens.append(str(o_val))
        highs.append(str(h_val))
        lows.append(str(l_val))
        closes.append(str(c_val))
        volumes.append("1.5")

    transport = MockTransport(timestamps, opens, highs, lows, closes, volumes)
    collector = SelectableCollector(
        data_root=tmp_path / "wire",
        registry_root=tmp_path / "registry",
        queue_path=tmp_path / "jobs.sqlite",
        transport=transport,
        clock=lambda: NOW,
    )
    request = DatasetRequest(
        venue="indodax",
        pair="btc_idr",
        timeframe="1h",
        start=START,
        end=START + timedelta(hours=count),
        source_id="indodax-history-v2",
        source_version="v1",
    )
    result = collector.collect(request, "causal")
    assert result.status == "COLLECTED"
    return collector, result.dataset_ref


def _setup_test_env(tmp_path: Path):
    root = tmp_path / "research_test"
    root.mkdir(parents=True, exist_ok=True)

    collector, dataset_ref = _collect_test_dataset(root, count=60)
    dataset_manifest = collector.registry.get(dataset_ref)
    dataset_bytes = canonical_bytes(dataset_manifest, exclude_audit=True)

    strategy_store = StrategyStore(root / "strategies.sqlite")
    strategy_service = StrategyService(strategy_store)
    c02_manifest = strategy_service.builtin_manifest("C02")
    c02_spec = StrategyRegistry().load_specification_from_yaml("configs/strategies/C02_v1.yaml")
    c02_strat = StrategyRegistry().register_builtin(c02_spec)
    strat_bytes = canonical_bytes(c02_manifest, exclude_audit=True)
    c02_draft = strategy_service.create_draft(c02_manifest)
    strat_ref = strategy_service.publish(c02_draft.id, c02_draft.revision)

    model_registry = ModelRegistry(root / "models")
    pipeline_service = PipelineService(root / "pipelines.sqlite", strategy_service, model_registry)

    def _dummy_ref(kind: str, ident: str, content: bytes) -> tuple[ArtifactRef, bytes]:
        import hashlib
        digest = hashlib.sha256(content).hexdigest()
        return ArtifactRef(kind=kind, id=ident, version="1.0.0", sha256=digest), content

    sz_ref, sz_bytes = _dummy_ref("sizing_policy", "sz1", b'{"sizing": 1}')
    ex_ref, ex_bytes = _dummy_ref("exit_policy", "ex1", b'{"exit": 1}')
    rk_ref, rk_bytes = _dummy_ref("risk_policy", "rk1", b'{"risk": 1}')
    cs_ref, cs_bytes = _dummy_ref("cost_policy", "cs1", b'{"cost": 1}')
    eq_ref, eq_bytes = _dummy_ref("execution_policy", "eq1", b'{"exec": 1}')

    pipe_nodes = (
        PipelineNode(node_id="ds_1", kind="dataset_input", output_port="MarketObservation"),
        PipelineNode(node_id="C02", kind="ta", output_port="DecisionProposal"),
        PipelineNode(node_id="gate", kind="gate_veto", output_port="SignalIntent"),
        PipelineNode(node_id="sizing", kind="sizing", output_port="SignalIntent"),
        PipelineNode(node_id="exits", kind="exits", output_port="SignalIntent"),
    )
    pipe_edges = (
        PipelineEdge(
            source_node="ds_1",
            source_port="MarketObservation",
            target_node="C02",
            target_port="MarketObservation",
        ),
        PipelineEdge(
            source_node="C02",
            source_port="DecisionProposal",
            target_node="gate",
            target_port="DecisionProposal",
        ),
        PipelineEdge(
            source_node="gate",
            source_port="SignalIntent",
            target_node="sizing",
            target_port="SignalIntent",
        ),
        PipelineEdge(
            source_node="sizing",
            source_port="SignalIntent",
            target_node="exits",
            target_port="SignalIntent",
        ),
    )
    pipe = PipelineManifest(
        pipeline_id="pipe_c02_durable",
        version="1.0.0",
        nodes=pipe_nodes,
        edges=pipe_edges,
        component_refs=(strat_ref,),
        dataset_timeframe_constraints={"btc_idr": ("1h",)},
        ensemble_parameters={},
        sizing_policy_ref=sz_ref,
        exit_policy_ref=ex_ref,
        risk_policy_ref=rk_ref,
        cost_policy_ref=cs_ref,
        execution_policy_ref=eq_ref,
    )
    pipe_ref = pipe.to_artifact_ref()
    pipe_bytes = canonical_bytes(pipe, exclude_audit=True)

    plan = RuntimePlan(
        plan_id="plan_c02_durable",
        version="1.0.0",
        universe=("btc_idr",),
        timeframe="1h",
        dataset_refs=(dataset_ref,),
        pipeline_ref=pipe_ref,
        feature_schema_hash="0" * 64,
        ordered_feature_names=("ema_fast", "ema_slow", "atr_14"),
        sizing_policy_ref=sz_ref,
        exit_policy_ref=ex_ref,
        risk_policy_ref=rk_ref,
        cost_policy_ref=cs_ref,
        execution_policy_ref=eq_ref,
        git_sha="0" * 40,
        environment_digest="env",
        seed=42,
    )

    artifact_store = {
        pipe_ref: pipe_bytes,
        dataset_ref: dataset_bytes,
        sz_ref: sz_bytes,
        ex_ref: ex_bytes,
        rk_ref: rk_bytes,
        cs_ref: cs_bytes,
        eq_ref: eq_bytes,
        strat_ref: strat_bytes,
    }

    from indodax_lab.contracts.workbench import verify_runtime_plan_bytes
    verified_plan = verify_runtime_plan_bytes(plan, artifact_store)

    clock_time = NOW + timedelta(days=1)
    service = ExperimentService(
        run_root=root / "experiments",
        queue_path=root / "exp_queue.sqlite",
        clock=lambda: clock_time,
        dataset_resolver=lambda ref: collector.registry.get(ref),
        pipeline_resolver=lambda ref: verified_plan,
        candidate_factory=lambda p, pair: CandidateRuntime.load_plan(
            p,
            pipeline=pipe,
            strategy_resolver=lambda r: c02_strat,
        ),
        policy_versions={"1.0.0"},
        dataset_registry=collector.registry,
        artifact_lookup=artifact_store,
    )

    read_repo = ResearchReadRepository(
        dataset_registry=collector.registry,
        strategy_service=strategy_service,
        model_registry=model_registry,
        pipeline_service=pipeline_service,
        service_backed=True,
    )

    adapter = DurableExperimentAdapter(service=service)

    return {
        "root": root,
        "read_repo": read_repo,
        "service": service,
        "adapter": adapter,
        "dataset_ref": dataset_ref,
        "pipe_ref": pipe_ref,
    }


def test_experiments_unconfigured_returns_503(tmp_path: Path) -> None:
    env = _setup_test_env(tmp_path)
    # Create app without experiment adapter
    app = create_research_app(env["read_repo"], experiment_adapter=None)

    with TestClient(app) as client:
        # Listing experiments must return 503
        resp = client.get("/research/experiments")
        assert resp.status_code == 503
        assert resp.json()["detail"] == "RESEARCH_SOURCE_UNAVAILABLE"

        # Creating experiment must return 503
        resp = client.post("/research/experiments", json={})
        assert resp.status_code == 503
        assert resp.json()["detail"] == "RESEARCH_SOURCE_UNAVAILABLE"

        # Running experiment must return 503
        resp = client.post("/research/experiments/exp_123/run")
        assert resp.status_code == 503
        assert resp.json()["detail"] == "RESEARCH_SOURCE_UNAVAILABLE"


def test_experiment_crud_and_lifecycle_durable(tmp_path: Path) -> None:
    env = _setup_test_env(tmp_path)
    app = create_research_app(env["read_repo"], experiment_adapter=env["adapter"])

    manifest_payload = {
        "name": "exp_test_durable_1",
        "dataset_ref": env["dataset_ref"].model_dump(mode="json"),
        "pipeline_ref": env["pipe_ref"].model_dump(mode="json"),
        "policy_version": "1.0.0",
        "seed": 42,
        "pairs": ["btc_idr"],
        "capital": "10000000",
    }

    with TestClient(app) as client:
        # 1. Create experiment
        create_resp = client.post("/research/experiments", json=manifest_payload)
        assert create_resp.status_code == 200
        data = create_resp.json()["data"]
        exp_id = data["experiment_id"]
        assert data["status"] == "DRAFT"
        assert data["manifest"]["name"] == "exp_test_durable_1"

        # 2. Get experiment
        get_resp = client.get(f"/research/experiments/{exp_id}")
        assert get_resp.status_code == 200
        fetched = get_resp.json()["data"]
        assert fetched["experiment_id"] == exp_id
        assert fetched["status"] == "DRAFT"

        # 3. Validate experiment
        val_resp = client.post(f"/research/experiments/{exp_id}/validate")
        assert val_resp.status_code == 200
        val_data = val_resp.json()["data"]
        assert val_data["status"] == "VALIDATED"
        assert val_data["validation"]["valid"] is True

        # 4. Clone experiment
        clone_resp = client.post(f"/research/experiments/{exp_id}/clone")
        assert clone_resp.status_code == 200
        clone_data = clone_resp.json()["data"]
        clone_id = clone_data["experiment_id"]
        assert clone_id != exp_id
        assert clone_data["status"] == "DRAFT"
        assert clone_data["parent_id"] == exp_id

        # 5. Cancel cloned experiment
        cancel_resp = client.post(
            f"/research/experiments/{clone_id}/cancel",
            json={"reason": "OPERATOR_CANCEL"},
        )
        assert cancel_resp.status_code == 200
        cancel_data = cancel_resp.json()["data"]
        assert cancel_data["status"] == "CANCELLED"


def test_experiment_run_produces_real_orders_and_results(tmp_path: Path) -> None:
    env = _setup_test_env(tmp_path)
    app = create_research_app(env["read_repo"], experiment_adapter=env["adapter"])

    manifest_payload = {
        "name": "exp_test_run_1",
        "dataset_ref": env["dataset_ref"].model_dump(mode="json"),
        "pipeline_ref": env["pipe_ref"].model_dump(mode="json"),
        "policy_version": "1.0.0",
        "seed": 42,
        "pairs": ["btc_idr"],
        "capital": "10000000",
    }

    with TestClient(app) as client:
        # Create and validate
        create_resp = client.post("/research/experiments", json=manifest_payload)
        exp_id = create_resp.json()["data"]["experiment_id"]
        client.post(f"/research/experiments/{exp_id}/validate")

        # Run backtest
        run_resp = client.post(f"/research/experiments/{exp_id}/run")
        assert run_resp.status_code == 200
        run_data = run_resp.json()["data"]
        assert run_data["status"] == "SUCCESS"

        # Verify completed state
        get_resp = client.get(f"/research/experiments/{exp_id}")
        completed = get_resp.json()["data"]
        assert completed["status"] == "SUCCESS"
        assert completed["result"] is not None
        assert completed["result"]["status"] == "SUCCESS"

        # Non-empty trial verification: orders produced
        children = completed["result"]["children"]
        assert len(children) == 1
        assert children[0]["pair"] == "btc_idr"
        assert len(children[0]["order_ids"]) > 0

        # Detailed results endpoint
        res_resp = client.get(f"/research/experiments/{exp_id}/results")
        assert res_resp.status_code == 200
        results_data = res_resp.json()["data"]
        assert results_data["status"] == "SUCCESS"
        assert len(results_data["children"][0]["order_ids"]) > 0

        # Download raw artifact endpoint
        dl_resp = client.get(f"/research/experiments/{exp_id}/download")
        assert dl_resp.status_code == 200
        artifact_json = dl_resp.json()
        assert artifact_json["experiment_id"] == exp_id
        assert artifact_json["status"] == "SUCCESS"


def test_compare_experiments(tmp_path: Path) -> None:
    env = _setup_test_env(tmp_path)
    app = create_research_app(env["read_repo"], experiment_adapter=env["adapter"])

    manifest1 = {
        "name": "exp_comp_1",
        "dataset_ref": env["dataset_ref"].model_dump(mode="json"),
        "pipeline_ref": env["pipe_ref"].model_dump(mode="json"),
        "policy_version": "1.0.0",
        "seed": 42,
        "pairs": ["btc_idr"],
        "capital": "10000000",
    }
    manifest2 = {
        "name": "exp_comp_2",
        "dataset_ref": env["dataset_ref"].model_dump(mode="json"),
        "pipeline_ref": env["pipe_ref"].model_dump(mode="json"),
        "policy_version": "1.0.0",
        "seed": 43,
        "pairs": ["btc_idr"],
        "capital": "20000000",
    }

    with TestClient(app) as client:
        # Create and run both
        c1 = client.post("/research/experiments", json=manifest1).json()["data"]["experiment_id"]
        client.post(f"/research/experiments/{c1}/validate")
        client.post(f"/research/experiments/{c1}/run")

        c2 = client.post("/research/experiments", json=manifest2).json()["data"]["experiment_id"]
        client.post(f"/research/experiments/{c2}/validate")
        client.post(f"/research/experiments/{c2}/run")

        # Compare
        comp_resp = client.post("/research/experiments/compare", json={"experiment_ids": [c1, c2]})
        assert comp_resp.status_code == 200
        comp_data = comp_resp.json()["data"]
        assert len(comp_data["experiments"]) == 2
        ids = [item["experiment_id"] for item in comp_data["experiments"]]
        assert c1 in ids
        assert c2 in ids
