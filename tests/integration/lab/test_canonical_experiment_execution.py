"""Integration tests for APP-11: Canonical experiment execution and causal regime runtime.

Verifies:
1. read_dataset_events: chronology, exact available_at preservation (never bar close).
2. verify_runtime_plan_bytes: cryptographic byte validation (mismatch/missing fail-closed).
3. ExperimentService: end-to-end execution of canonical plans producing non-empty child results.
"""

from __future__ import annotations

import hashlib
import json
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from pathlib import Path

import pytest

from indodax_lab.backtest.feature_replay import C07_FEATURE_COLUMNS
from indodax_lab.contracts.identity import ArtifactRef, canonical_bytes, manifest_digest
from indodax_lab.contracts.workbench import (
    PipelineEdge,
    PipelineManifest,
    PipelineNode,
    RuntimePlan,
    verify_runtime_plan_bytes,
)
from indodax_lab.data.dataset_candles import read_dataset_events
from indodax_lab.data.dataset_registry import DatasetQualityError, DatasetRequest
from indodax_lab.data.indodax_candles import HttpResponse
from indodax_lab.data.selectable_collection import SelectableCollector
from indodax_lab.evaluation.experiment_service import (
    ExperimentManifest,
    ExperimentService,
    ExperimentStatus,
)
from indodax_lab.runtime.candidate import (
    CandidateRuntime,
    CanonicalMarketEvent,
)
from indodax_lab.runtime.regime import (
    CausalRegimeObservation,
    RegimeState,
)
from indodax_lab.strategies.c07 import load_c07_specification
from indodax_lab.strategies.registry import StrategyRegistry

START = datetime(2026, 1, 1, tzinfo=UTC)
END = START + timedelta(hours=2)
NOW = START + timedelta(days=50)


class MockTransport:
    def __init__(self, timestamps, opens, highs, lows, closes, volumes):
        self.timestamps = timestamps
        self.opens = opens
        self.highs = highs
        self.lows = lows
        self.closes = closes
        self.volumes = volumes
        self.calls = 0

    def get(self, url, *, params, timeout):
        self.calls += 1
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
    opens = []
    highs = []
    lows = []
    closes = []
    volumes = []
    for i in range(count):
        # Dip at end to trigger C02/C07
        # IDR-scale prices: the strategy's 0.1 unit must clear the IDR 10,000 minimum notional.
        if i == count - 1:
            c_val = 800000.0
            h_val = 810000.0
            l_val = 790000.0
            o_val = 805000.0
        else:
            base = 1000000.0 + (i % 2) * 5000.0
            c_val = base
            h_val = base + 10000.0
            l_val = base - 10000.0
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
    return collector, request, result.dataset_ref


def _dummy_ref(kind: str, ident: str, content: bytes) -> tuple[ArtifactRef, bytes]:
    digest = hashlib.sha256(content).hexdigest()
    return ArtifactRef(kind=kind, id=ident, version="1.0.0", sha256=digest), content


def test_read_dataset_events_preserves_chronology_and_exact_available_at(tmp_path: Path) -> None:
    collector, _, dataset_ref = _collect_test_dataset(tmp_path, count=2)
    events = read_dataset_events(collector.registry, dataset_ref, "btc_idr")

    assert len(events) == 2
    for seq, evt in enumerate(events, start=1):
        assert isinstance(evt, CanonicalMarketEvent)
        assert evt.sequence == seq
        assert evt.pair == "btc_idr"
        # Invariant: available_at must be preserved from CandleRecord.available_at (NOW)
        assert evt.available_at == NOW
        # Invariant: event_time >= available_at
        assert evt.event_time >= evt.available_at
        # Invariant: observation.close_time <= event_time
        assert evt.observation.close_time <= evt.event_time
        # Must NOT be overwritten with bar close
        assert evt.available_at != evt.observation.close_time


def test_read_dataset_events_fails_closed_on_corrupt_partition(tmp_path: Path) -> None:
    collector, _, dataset_ref = _collect_test_dataset(tmp_path, count=2)
    manifest = collector.registry.get(dataset_ref)
    part_ref = manifest.partition_refs[0]
    part_path = collector.registry._root / "partitions" / f"{part_ref.sha256}.bin"
    assert part_path.exists()

    # Corrupt partition content
    part_path.write_bytes(b"tampered content")

    with pytest.raises(DatasetQualityError):
        read_dataset_events(collector.registry, dataset_ref, "btc_idr")


def test_verify_runtime_plan_bytes_validates_dependencies() -> None:
    pipe_ref, pipe_bytes = _dummy_ref("pipeline", "p1", b'{"pipeline": "content"}')
    ds_ref, ds_bytes = _dummy_ref("dataset", "d1", b'{"dataset": "content"}')
    sz_ref, sz_bytes = _dummy_ref("sizing_policy", "sz1", b'{"sizing": "content"}')
    ex_ref, ex_bytes = _dummy_ref("exit_policy", "ex1", b'{"exit": "content"}')
    rk_ref, rk_bytes = _dummy_ref("risk_policy", "rk1", b'{"risk": "content"}')
    cs_ref, cs_bytes = _dummy_ref("cost_policy", "cs1", b'{"cost": "content"}')
    eq_ref, eq_bytes = _dummy_ref("execution_policy", "eq1", b'{"exec": "content"}')

    store = {
        pipe_ref: pipe_bytes,
        ds_ref: ds_bytes,
        sz_ref: sz_bytes,
        ex_ref: ex_bytes,
        rk_ref: rk_bytes,
        cs_ref: cs_bytes,
        eq_ref: eq_bytes,
    }

    plan = RuntimePlan(
        plan_id="plan_test",
        version="1.0.0",
        universe=("btc_idr",),
        timeframe="1h",
        dataset_refs=(ds_ref,),
        pipeline_ref=pipe_ref,
        feature_schema_hash="0" * 64,
        ordered_feature_names=("f1",),
        sizing_policy_ref=sz_ref,
        exit_policy_ref=ex_ref,
        risk_policy_ref=rk_ref,
        cost_policy_ref=cs_ref,
        execution_policy_ref=eq_ref,
        git_sha="0" * 40,
        environment_digest="env",
        seed=1,
    )

    # 1. Valid lookup -> passes
    verified = verify_runtime_plan_bytes(plan, store)
    assert verified.plan_digest == manifest_digest(plan)

    # 2. Corrupt one dependency byte -> fails closed with DEPENDENCY_BYTE_HASH_MISMATCH
    corrupt_store = dict(store)
    corrupt_store[sz_ref] = b'{"sizing": "tampered"}'
    with pytest.raises(ValueError, match="DEPENDENCY_BYTE_HASH_MISMATCH"):
        verify_runtime_plan_bytes(plan, corrupt_store)

    # 3. Missing dependency byte -> fails closed with DEPENDENCY_BYTE_MISSING
    missing_store = dict(store)
    del missing_store[rk_ref]
    with pytest.raises(ValueError, match="DEPENDENCY_BYTE_MISSING"):
        verify_runtime_plan_bytes(plan, missing_store)


def test_experiment_service_canonical_run_with_verified_dataset(tmp_path: Path) -> None:
    # 1. Collect dataset with 60 bars
    collector, _, dataset_ref = _collect_test_dataset(tmp_path, count=60)
    dataset_manifest = collector.registry.get(dataset_ref)
    dataset_bytes = canonical_bytes(dataset_manifest, exclude_audit=True)

    # 2. Setup strategy and pipeline for C02
    from indodax_lab.strategies.registry import StrategyRegistry

    strat_spec = StrategyRegistry().load_specification_from_yaml("configs/strategies/C02_v1.yaml")
    reg_strat = StrategyRegistry().register_builtin(strat_spec)
    strat_bytes = canonical_bytes(strat_spec.model_dump(), exclude_audit=True)
    strat_ref = ArtifactRef(
        kind="strategy_manifest",
        id=strat_spec.strategy_id,
        version=strat_spec.version,
        sha256=hashlib.sha256(strat_bytes).hexdigest(),
    )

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
        pipeline_id="pipe_c02_test",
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
        plan_id="plan_c02_canonical",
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

    verified_plan = verify_runtime_plan_bytes(plan, artifact_store)

    # 3. Create ExperimentService
    clock_time = NOW + timedelta(days=1)
    service = ExperimentService(
        run_root=tmp_path / "experiments",
        queue_path=tmp_path / "exp_queue.sqlite",
        clock=lambda: clock_time,
        dataset_resolver=lambda ref: collector.registry.get(ref),
        pipeline_resolver=lambda ref: verified_plan,
        candidate_factory=lambda p, pair: CandidateRuntime.load_plan(
            p,
            pipeline=pipe,
            strategy_resolver=lambda r: reg_strat,
        ),
        policy_versions={"1.0.0"},
        dataset_registry=collector.registry,
        artifact_lookup=artifact_store,
    )

    manifest = ExperimentManifest(
        name="exp_canonical_1",
        dataset_ref=dataset_ref,
        pipeline_ref=pipe_ref,
        policy_version="1.0.0",
        seed=42,
        pairs=("btc_idr",),
        capital=Decimal("10000000"),
    )

    rec = service.create(manifest)
    service.validate(rec.experiment_id)

    # 4. Run canonical backtest
    job = service.run_backtest(rec.experiment_id)
    assert job is not None
    assert job.status.value == "SUCCESS"

    completed = service.get(rec.experiment_id)
    assert completed.status == ExperimentStatus.SUCCESS
    assert completed.result is not None
    assert completed.result.status == "SUCCESS"
    assert len(completed.result.children) == 1
    child = completed.result.children[0]
    assert child.status == "SUCCESS"
    assert child.pair == "btc_idr"
    # Child must have produced orders (non-empty trial execution)
    assert len(child.order_ids) > 0


def test_experiment_service_canonical_run_c07_with_regimes(tmp_path: Path) -> None:
    # 1. Collect dataset with 60 bars (ranging then dip)
    collector, _, dataset_ref = _collect_test_dataset(tmp_path, count=60)
    dataset_manifest = collector.registry.get(dataset_ref)
    dataset_bytes = canonical_bytes(dataset_manifest, exclude_audit=True)

    # 2. Setup C07 strategy and pipeline
    strat_spec = load_c07_specification()
    reg_strat = StrategyRegistry().register_builtin(strat_spec)
    strat_bytes = canonical_bytes(strat_spec.model_dump(), exclude_audit=True)
    strat_ref = ArtifactRef(
        kind="strategy_manifest",
        id=strat_spec.strategy_id,
        version=strat_spec.version,
        sha256=hashlib.sha256(strat_bytes).hexdigest(),
    )

    sz_ref, sz_bytes = _dummy_ref("sizing_policy", "sz1", b'{"sizing": 1}')
    ex_ref, ex_bytes = _dummy_ref("exit_policy", "ex1", b'{"exit": 1}')
    rk_ref, rk_bytes = _dummy_ref("risk_policy", "rk1", b'{"risk": 1}')
    cs_ref, cs_bytes = _dummy_ref("cost_policy", "cs1", b'{"cost": 1}')
    eq_ref, eq_bytes = _dummy_ref("execution_policy", "eq1", b'{"exec": 1}')

    pipe_nodes = (
        PipelineNode(node_id="ds_1", kind="dataset_input", output_port="MarketObservation"),
        PipelineNode(node_id="C07", kind="ta", output_port="DecisionProposal"),
        PipelineNode(node_id="gate", kind="gate_veto", output_port="SignalIntent"),
        PipelineNode(node_id="sizing", kind="sizing", output_port="SignalIntent"),
        PipelineNode(node_id="exits", kind="exits", output_port="SignalIntent"),
    )
    pipe_edges = (
        PipelineEdge(
            source_node="ds_1",
            source_port="MarketObservation",
            target_node="C07",
            target_port="MarketObservation",
        ),
        PipelineEdge(
            source_node="C07",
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
        pipeline_id="pipe_c07_test",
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
        plan_id="plan_c07_canonical",
        version="1.0.0",
        universe=("btc_idr",),
        timeframe="1h",
        dataset_refs=(dataset_ref,),
        pipeline_ref=pipe_ref,
        feature_schema_hash="0" * 64,
        ordered_feature_names=C07_FEATURE_COLUMNS,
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

    verified_plan = verify_runtime_plan_bytes(plan, artifact_store)

    # 3. Create CausalRegimeObservation spanning the whole test range
    regimes = [
        CausalRegimeObservation(
            observation_id=f"reg_{i}",
            pair="btc_idr",
            regime=RegimeState.SIDEWAYS,
            source="model.m03",
            policy_or_model_id="M03:1.0.0",
            as_of=START + timedelta(hours=i),
            available_at=START + timedelta(hours=i),
            freshness="FRESH",
        )
        for i in range(65)
    ]

    clock_time = NOW + timedelta(days=1)
    service = ExperimentService(
        run_root=tmp_path / "experiments_c07",
        queue_path=tmp_path / "exp_c07_queue.sqlite",
        clock=lambda: clock_time,
        dataset_resolver=lambda ref: collector.registry.get(ref),
        pipeline_resolver=lambda ref: verified_plan,
        candidate_factory=lambda p, pair: CandidateRuntime.load_plan(
            p,
            pipeline=pipe,
            strategy_resolver=lambda r: reg_strat,
            regimes=regimes,
        ),
        policy_versions={"1.0.0"},
        dataset_registry=collector.registry,
        artifact_lookup=artifact_store,
    )

    manifest = ExperimentManifest(
        name="exp_c07_canonical",
        dataset_ref=dataset_ref,
        pipeline_ref=pipe_ref,
        policy_version="1.0.0",
        seed=42,
        pairs=("btc_idr",),
        capital=Decimal("10000000"),
    )

    rec = service.create(manifest)
    service.validate(rec.experiment_id)

    # 4. Run canonical C07 backtest
    job = service.run_backtest(rec.experiment_id)
    assert job is not None
    assert job.status.value == "SUCCESS"

    completed = service.get(rec.experiment_id)
    assert completed.status == ExperimentStatus.SUCCESS
    assert completed.result is not None
    assert completed.result.status == "SUCCESS"
    assert len(completed.result.children) == 1
    child = completed.result.children[0]
    assert child.status == "SUCCESS"
    assert len(child.order_ids) > 0
