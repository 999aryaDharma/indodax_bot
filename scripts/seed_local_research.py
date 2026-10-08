"""Seed local Research Workbench state with deterministic sample data.

Populates:
1. Strategies: Built-in manifests (BTC-C07, ETH-C02, SOL-C02) in strategies.sqlite.
2. Datasets: Parquet candle partitions and registered datasets (btc_idr, eth_idr).
3. Pipelines: Published pipeline (pipe_c07_mean_reversion) and draft pipeline.
4. Experiments: One completed backtest with real order traces and one validated experiment.
5. Candidates: Packaged backtest-verified candidate (cand_c07) in candidates/.
6. Agents: Forward shadow agent (agent-c07-shadow-01) registered and running in agents/.
7. Tournament: Cohort (cohort-alpha) with recorded evidence, leaderboard ranking.
8. Portfolio Shadow: Multi-asset allocation run (psm-alpha) with reconciliation.
9. Promotions: Promotion request for cand_c07 in promotions/.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import shutil
import sys
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from typing import Any

_SRC_DIR = Path(__file__).resolve().parent.parent / "src"
if str(_SRC_DIR) not in sys.path:
    sys.path.insert(0, str(_SRC_DIR))

from indodax_lab.contracts.identity import (  # noqa: E402
    ArtifactRef,
    canonical_bytes,
    manifest_digest,
)
from indodax_lab.contracts.workbench import (  # noqa: E402
    AgentManifest,
    PipelineEdge,
    PipelineManifest,
    PipelineNode,
    RuntimePlan,
    verify_runtime_plan_bytes,
)
from indodax_lab.data.dataset_registry import (  # noqa: E402
    DatasetRequest,
)
from indodax_lab.data.indodax_candles import HttpResponse  # noqa: E402
from indodax_lab.data.selectable_collection import SelectableCollector  # noqa: E402
from indodax_lab.evaluation.candidates import (  # noqa: E402
    CandidateRegistry,
    ExperimentEvidence,
)
from indodax_lab.evaluation.experiment_service import (  # noqa: E402
    ExperimentManifest,
    ExperimentService,
)
from indodax_lab.evaluation.promotion_requests import PromotionService  # noqa: E402
from indodax_lab.models.registry import ModelRegistry  # noqa: E402
from indodax_lab.paper.agents import AgentFactory  # noqa: E402
from indodax_lab.paper.portfolio_shadow import (  # noqa: E402
    AllocationPolicy,
    PortfolioShadowManifest,
    PortfolioShadowService,
)
from indodax_lab.paper.tournament_service import (  # noqa: E402
    CohortManifest,
    TournamentService,
)
from indodax_lab.pipelines.registry import PipelineService  # noqa: E402
from indodax_lab.runtime.candidate import CandidateRuntime  # noqa: E402
from indodax_lab.strategies.registry import StrategyRegistry  # noqa: E402
from indodax_lab.strategies.store import StrategyService, StrategyStore  # noqa: E402


class MockTransport:
    """Deterministic offline candle transport for local data seeding."""

    def __init__(self, timestamps, opens, highs, lows, closes, volumes):
        self.payload = json.dumps(
            {
                "t": timestamps,
                "o": opens,
                "h": highs,
                "l": lows,
                "c": closes,
                "v": volumes,
            }
        ).encode()

    def get(self, _url: str, *, params=None, timeout=None) -> HttpResponse:
        return HttpResponse(200, {}, self.payload)


_POLICY_CONTENT = b'{"policy_version": "1.0.0", "active": true}'
_POLICY_SHA256 = hashlib.sha256(_POLICY_CONTENT).hexdigest()


def _policy_ref(kind: str) -> ArtifactRef:
    return ArtifactRef(kind=kind, id=f"{kind}_v1", version="1.0.0", sha256=_POLICY_SHA256)


def _policy_bytes() -> bytes:
    return _POLICY_CONTENT


def _build_ta_pipeline(
    strategy_ref: ArtifactRef, pipeline_id: str, version: str = "1.0.0"
) -> PipelineManifest:
    nodes = (
        PipelineNode(node_id="ds_1", kind="dataset_input", output_port="MarketObservation"),
        PipelineNode(node_id=strategy_ref.id, kind="ta", output_port="DecisionProposal"),
        PipelineNode(node_id="gate", kind="gate_veto", output_port="SignalIntent"),
        PipelineNode(node_id="sizing", kind="sizing", output_port="SignalIntent"),
        PipelineNode(node_id="exits", kind="exits", output_port="SignalIntent"),
    )
    edges = (
        PipelineEdge(
            source_node="ds_1",
            source_port="MarketObservation",
            target_node=strategy_ref.id,
            target_port="MarketObservation",
        ),
        PipelineEdge(
            source_node=strategy_ref.id,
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
    return PipelineManifest(
        pipeline_id=pipeline_id,
        version=version,
        nodes=nodes,
        edges=edges,
        component_refs=(strategy_ref,),
        dataset_timeframe_constraints={"btc_idr": ("1h",), "eth_idr": ("1h",), "sol_idr": ("1h",)},
        ensemble_parameters={},
        sizing_policy_ref=_policy_ref("sizing_policy"),
        exit_policy_ref=_policy_ref("exit_policy"),
        risk_policy_ref=_policy_ref("risk_policy"),
        cost_policy_ref=_policy_ref("cost_policy"),
        execution_policy_ref=_policy_ref("execution_policy"),
    )


def seed_research_workspace(state_root: Path) -> dict[str, Any]:
    """Execute complete seeding of the research workspace."""
    root = state_root.resolve()
    root.mkdir(parents=True, exist_ok=True)
    now = datetime(2026, 2, 1, 0, 0, tzinfo=UTC)

    print(f"--> Seeding Research Workbench state at: {root}")

    # 1. Strategies
    strategy_store = StrategyStore(root / "strategies.sqlite")
    strategy_service = StrategyService(strategy_store)
    seeded_refs = strategy_service.seed_manifests()
    strat_refs: dict[str, ArtifactRef] = {ref.id: ref for ref in seeded_refs}
    published_names = list(strat_refs.keys())
    print(f"    [1/7] Strategies seeded: {published_names}")

    # 2. Datasets
    data_dir = root / "datasets"
    data_dir.mkdir(parents=True, exist_ok=True)
    count = 120
    start_time = now - timedelta(hours=count)

    timestamps = [int((start_time + timedelta(hours=i)).timestamp()) for i in range(count)]

    # BTC candles
    btc_opens, btc_highs, btc_lows, btc_closes, btc_volumes = [], [], [], [], []
    for i in range(count):
        base = 950_000_000.0 + (i * 500_000.0)
        btc_opens.append(str(base))
        btc_highs.append(str(base + 10_000_000.0))
        btc_lows.append(str(base - 8_000_000.0))
        btc_closes.append(str(base + 4_000_000.0))
        btc_volumes.append("2.5")

    transport_btc = MockTransport(
        timestamps, btc_opens, btc_highs, btc_lows, btc_closes, btc_volumes
    )
    collector = SelectableCollector(
        data_root=root / "wire",
        registry_root=data_dir,
        queue_path=root / "jobs.sqlite",
        transport=transport_btc,
        clock=lambda: now,
    )

    btc_req = DatasetRequest(
        venue="indodax",
        pair="btc_idr",
        timeframe="1h",
        start=start_time,
        end=now,
        source_id="indodax-history-v2",
        source_version="v1",
    )
    btc_result = collector.collect(btc_req, "causal")
    btc_ref = btc_result.dataset_ref
    print(f"    [2/7] Dataset btc_idr seeded: {btc_ref.id if btc_ref else 'none'}")

    # Ensure compatibility copy for legacy datasets.sqlite directory path
    legacy_dataset_dir = root / "datasets.sqlite"
    if not legacy_dataset_dir.exists():
        try:
            legacy_dataset_dir.mkdir(parents=True, exist_ok=True)
            for f in data_dir.glob("*"):
                if f.is_file():
                    shutil.copy2(f, legacy_dataset_dir / f.name)
        except Exception:
            pass

    # 3. Pipelines
    model_registry = ModelRegistry(root / "models")
    pipeline_service = PipelineService(root / "pipelines.sqlite", strategy_service, model_registry)

    # Use ETH-C02 or BTC-C07
    chosen_strat_name = "BTC-C07" if "BTC-C07" in strat_refs else published_names[0]
    chosen_strat_ref = strat_refs[chosen_strat_name]

    pipe_manifest = _build_ta_pipeline(chosen_strat_ref, "pipe_c07_mean_reversion", "1.0.0")
    draft_ref = pipeline_service.create(pipe_manifest)
    published_pipe_ref = pipeline_service.publish(draft_ref.id, 1)

    # Also create a draft for user experimentation in visual pipeline editor
    c02_ref = strat_refs.get("ETH-C02", chosen_strat_ref)
    draft_c02 = _build_ta_pipeline(c02_ref, "draft_c02_momentum", "0.1.0")
    draft_user_ref = pipeline_service.create(draft_c02)
    print(
        f"    [3/7] Pipelines seeded: published={published_pipe_ref.id}, "
        f"draft={draft_user_ref.id}"
    )

    # 4. Experiments
    pub_pipe_manifest = pipeline_service.store.get_published(published_pipe_ref)
    pipe_bytes = canonical_bytes(pub_pipe_manifest, exclude_audit=True)
    dataset_manifest = collector.registry.get(btc_ref)
    dataset_bytes = canonical_bytes(dataset_manifest, exclude_audit=True)
    strat_manifest = strategy_service.store.get(chosen_strat_ref)
    strat_bytes = canonical_bytes(strat_manifest, exclude_audit=True)

    sz_ref = _policy_ref("sizing_policy")
    ex_ref = _policy_ref("exit_policy")
    rk_ref = _policy_ref("risk_policy")
    cs_ref = _policy_ref("cost_policy")
    eq_ref = _policy_ref("execution_policy")

    artifact_store = {
        published_pipe_ref: pipe_bytes,
        btc_ref: dataset_bytes,
        chosen_strat_ref: strat_bytes,
        sz_ref: _policy_bytes(),
        ex_ref: _policy_bytes(),
        rk_ref: _policy_bytes(),
        cs_ref: _policy_bytes(),
        eq_ref: _policy_bytes(),
    }

    c07_features = (
        "close",
        "bb_width",
        "bb_z",
        "rsi_14",
        "adx_14",
        "di_spread_14",
        "regime",
        "atr_14",
    )

    plan = RuntimePlan(
        plan_id="plan_c07_seed",
        version="1.0.0",
        universe=("btc_idr",),
        timeframe="1h",
        dataset_refs=(btc_ref,),
        pipeline_ref=published_pipe_ref,
        feature_schema_hash=strat_manifest.required_feature_schema_hash,
        ordered_feature_names=c07_features,
        sizing_policy_ref=sz_ref,
        exit_policy_ref=ex_ref,
        risk_policy_ref=rk_ref,
        cost_policy_ref=cs_ref,
        execution_policy_ref=eq_ref,
        git_sha="0" * 40,
        environment_digest="env",
        seed=42,
    )
    verified_plan = verify_runtime_plan_bytes(plan, artifact_store)
    plans_dir = root / "runtime_plans"
    plans_dir.mkdir(parents=True, exist_ok=True)
    (plans_dir / f"{published_pipe_ref.id}.json").write_text(
        verified_plan.model_dump_json(indent=2), encoding="utf-8"
    )

    c07_spec = StrategyRegistry().load_specification_from_yaml("configs/strategies/C07_v1.yaml")
    c07_strat = StrategyRegistry().register_builtin(c07_spec)

    experiment_service = ExperimentService(
        run_root=root / "experiments",
        queue_path=root / "exp_queue.sqlite",
        clock=lambda: now,
        dataset_resolver=lambda ref: collector.registry.get(ref),
        pipeline_resolver=lambda ref: verified_plan,
        candidate_factory=lambda p, pair: CandidateRuntime.load_plan(
            p,
            pipeline=pipe_manifest,
            strategy_resolver=lambda r: c07_strat,
        ),
        policy_versions={"1.0.0"},
        dataset_registry=collector.registry,
        artifact_lookup=artifact_store,
    )

    # 4a. Completed Experiment with orders & results
    exp_completed_manifest = ExperimentManifest(
        name="exp_c07_mean_reversion_backtest",
        dataset_ref=btc_ref,
        pipeline_ref=published_pipe_ref,
        policy_version="1.0.0",
        seed=42,
        pairs=("btc_idr",),
        capital=Decimal("10000000"),
    )
    exp_record_completed = experiment_service.create(exp_completed_manifest)
    completed_id = exp_record_completed.experiment_id
    experiment_service.validate(completed_id)
    experiment_service.run_backtest(completed_id)
    exp_record_completed = experiment_service.get(completed_id)

    # 4b. Validated Experiment ready for user to click "Run backtest" in UI
    exp_ready_manifest = ExperimentManifest(
        name="exp_c07_benchmark_run_ready",
        dataset_ref=btc_ref,
        pipeline_ref=published_pipe_ref,
        policy_version="1.0.0",
        seed=101,
        pairs=("btc_idr",),
        capital=Decimal("20000000"),
    )
    exp_record_ready = experiment_service.create(exp_ready_manifest)
    ready_id = exp_record_ready.experiment_id
    experiment_service.validate(ready_id)
    exp_record_ready = experiment_service.get(ready_id)
    print(
        f"    [4/7] Experiments seeded: completed={exp_record_completed.experiment_id} (SUCCESS), "
        f"ready={exp_record_ready.experiment_id} (VALIDATED)"
    )

    # 5. Candidates
    def cand_resolver(ref: ArtifactRef) -> bytes:
        if ref.kind in ("pipeline", "pipeline_manifest"):
            return pub_pipe_manifest.model_dump_json().encode("utf-8")
        if ref.kind == "strategy_manifest":
            return strat_manifest.model_dump_json().encode("utf-8")
        return b"{}"

    candidate_registry = CandidateRegistry(
        root / "candidates",
        artifact_resolver=cand_resolver,
        clock=lambda: now,
    )

    evidence = ExperimentEvidence(
        experiment_id=exp_record_completed.experiment_id,
        status="SUCCESS",
        plan=verified_plan,
        result_digest=exp_record_completed.result.result_digest,
        artifact_path=exp_record_completed.result.artifact_path,
    )
    cand_manifest = candidate_registry.package(
        exp_record_completed.experiment_id,
        review_ref="review_quant_lead_01",
        experiment=evidence,
    )
    # Transition candidate to SHADOW_REGISTER
    candidate_registry.transition(
        cand_manifest.candidate_id,
        event="SHADOW_REGISTER",
        note="Approved for paper forward-shadow execution",
    )
    cand_ref = ArtifactRef(
        kind="candidate",
        id=cand_manifest.candidate_id,
        version=cand_manifest.version,
        sha256=manifest_digest(cand_manifest),
    )
    print(f"    [5/7] Candidate seeded: {cand_manifest.candidate_id} (SHADOW_REGISTER)")

    # 6. Agents
    agent_factory = AgentFactory(
        root / "agents",
        candidate_resolver=lambda ref: candidate_registry.verify(ref),
        clock=lambda: now,
    )
    agent_manifest = AgentManifest(
        agent_id="agent-c07-shadow-01",
        version="v1",
        candidate_ref=cand_ref,
        cohort_id="cohort-alpha",
        namespace_id="ns-agent-c07",
        initial_virtual_cash=Decimal("10000000"),
        runtime_policy_refs=(_policy_ref("runtime_policy"),),
        canonical_feed_identity="indodax:public:BTC/IDR:1h",
    )
    agent_factory.register(agent_manifest)
    agent_factory.start("agent-c07-shadow-01")
    print(f"    [6/7] Agent seeded: {agent_manifest.agent_id} (RUNNING)")

    # 7. Tournaments, Portfolio Shadow, and Promotions
    tournament_service = TournamentService(
        root / "tournaments",
        agent_factory=agent_factory,
        clock=lambda: now,
    )
    cohort_manifest = CohortManifest(
        cohort_id="cohort-alpha",
        version="v1",
        agent_ids=("agent-c07-shadow-01", "agent-benchmark-02"),
        pair="btc_idr",
        universe=("btc_idr",),
        initial_virtual_cash=Decimal("10000000"),
        max_drawdown_limit=Decimal("0.15"),
    )
    tournament_service.create(cohort_manifest)
    tournament_service.record_agent_evidence(
        "agent-c07-shadow-01",
        candidate_digest=cand_ref.sha256,
        forward_days=45,
        closed_trades_count=65,
        net_return=Decimal("0.185"),
        max_drawdown=Decimal("0.072"),
    )
    tournament_service.record_agent_evidence(
        "agent-benchmark-02",
        candidate_digest="0" * 64,
        forward_days=60,
        closed_trades_count=90,
        net_return=Decimal("0.240"),
        max_drawdown=Decimal("0.190"),  # Exceeds 0.15 limit -> excluded
    )
    evidence_file = root / "tournaments" / "evidence.json"
    evidence_file.write_text(
        json.dumps(
            {
                "agent-c07-shadow-01": {
                    "candidate_digest": cand_ref.sha256,
                    "forward_days": 45,
                    "closed_trades_count": 65,
                    "net_return": "0.185",
                    "max_drawdown": "0.072",
                },
                "agent-benchmark-02": {
                    "candidate_digest": "0" * 64,
                    "forward_days": 60,
                    "closed_trades_count": 90,
                    "net_return": "0.240",
                    "max_drawdown": "0.190",
                },
            },
            indent=2,
        ),
        encoding="utf-8",
    )

    shadow_service = PortfolioShadowService(
        root=root / "portfolio_shadow",
        agent_factory=agent_factory,
        clock=lambda: now,
    )
    alloc_policy = AllocationPolicy(
        policy_id="alloc-alpha-01",
        version="v1",
        pair_owners=(("BTC/IDR", cand_manifest.candidate_id),),
        is_qualified=True,
        cash_flow_rule_reviewed=True,
    )
    psm_manifest = PortfolioShadowManifest(
        manifest_id="psm-alpha",
        candidate_refs=(cand_ref,),
        initial_shared_cash=Decimal("25000000"),
        allocation_policy=alloc_policy,
        namespace_id="ns-portfolio-shadow-01",
    )
    psm_run = shadow_service.create(psm_manifest)
    shadow_service.reconcile(psm_run.run_id)

    qual_payload = {
        "qualified": True,
        "elapsed_days": 45,
        "closed_forward_trades": 65,
        "incident_refs": [],
    }

    def promo_resolver(ref: ArtifactRef):
        if ref.kind in ("qualification", "qualification-decision"):
            return qual_payload
        return cand_resolver(ref)

    promotion_service = PromotionService(
        root / "promotions",
        clock=lambda: now,
        artifact_resolver=promo_resolver,
        candidate_registry=candidate_registry,
    )
    qual_ref = ArtifactRef(
        kind="qualification", id="qual-c07-shadow", version="v1", sha256="9" * 64
    )
    promo_req = promotion_service.request(
        candidate_ref=cand_ref,
        evidence_refs=(qual_ref,),
        actor="lead_quant",
        reason="Demonstrates stable positive alpha in forward shadow testing with 7.2% max dd",
        request_id="req_promo_c07_01",
    )
    print(
        f"    [7/7] Lifecycle complete: cohort={cohort_manifest.cohort_id}, "
        f"shadow_run={psm_run.run_id}, promotion_req={promo_req.request_id}"
    )

    strategy_store.close()
    pipeline_service.store.close()

    print("--> All Research Workbench collections successfully seeded!\n")
    return {
        "strategies": published_names,
        "dataset_ref": btc_ref,
        "pipeline_ref": published_pipe_ref,
        "draft_ref": draft_user_ref,
        "experiment_completed": exp_record_completed.experiment_id,
        "experiment_ready": exp_record_ready.experiment_id,
        "candidate": cand_manifest.candidate_id,
        "agent": agent_manifest.agent_id,
        "cohort": cohort_manifest.cohort_id,
        "portfolio_run": psm_run.run_id,
        "promotion_request": promo_req.request_id,
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--state-root",
        type=Path,
        default=Path("D:/bot-trading/.local-app/research"),
        help="Target research state directory to seed",
    )
    args = parser.parse_args()
    seed_research_workspace(args.state_root)
