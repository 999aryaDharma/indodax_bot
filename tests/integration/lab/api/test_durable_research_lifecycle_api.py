"""Integration tests for durable Research lifecycle adapters (APP-13).

Covers:
- Fail-closed 503 when lifecycle domain services are unconfigured.
- Candidate packaging, retrieval, listing, and lifecycle transitions.
- Forward-shadow agent lifecycle (start, pause, recover, retire) over per-namespace stores.
- Tournament cohort creation, Top 10 leaderboard, and rank != qualification gate.
- Portfolio Shadow shared-capital runs, overlapping pair rejection, and reconciliation.
- Promotion request intake, candidate-bound ExportArtifact, zero deployment authority.
"""

from __future__ import annotations

import json
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from indodax_lab.contracts.identity import ArtifactRef, manifest_digest
from indodax_lab.contracts.workbench import (
    AgentManifest,
    PipelineManifest,
    RuntimePlan,
    VerifiedRuntimePlan,
)
from indodax_lab.evaluation.candidates import (
    CandidateRegistry,
    ExperimentEvidence,
)
from indodax_lab.evaluation.promotion_requests import (
    PromotionService,
)
from indodax_lab.paper.agents import AgentFactory
from indodax_lab.paper.portfolio_shadow import (
    AllocationPolicy,
    PortfolioShadowManifest,
    PortfolioShadowService,
)
from indodax_lab.paper.tournament_service import (
    CohortManifest,
    TournamentService,
)
from indodax_lab.web.research_api import (
    ResearchReadRepository,
    create_research_app,
)
from indodax_lab.web.research_services import (
    DurableAgentAdapter,
    DurableCandidateAdapter,
    DurablePortfolioShadowAdapter,
    DurablePromotionAdapter,
    DurableTournamentAdapter,
)


def _policy_ref(kind: str, name: str) -> ArtifactRef:
    return ArtifactRef(kind=kind, id=name, version="1.0.0", sha256="0" * 64)


def _sample_pipeline_manifest() -> PipelineManifest:
    return PipelineManifest(
        pipeline_id="pipe-lifecycle-01",
        version="v1",
        dataset_timeframe_constraints={"BTC/IDR": ("1h",)},
        sizing_policy_ref=_policy_ref("sizing_policy", "sz1"),
        exit_policy_ref=_policy_ref("exit_policy", "ex1"),
        risk_policy_ref=_policy_ref("risk_policy", "rk1"),
        cost_policy_ref=_policy_ref("cost_policy", "cs1"),
        execution_policy_ref=_policy_ref("execution_policy", "eq1"),
        nodes=(),
        edges=(),
        component_refs=(),
    )


def _make_runtime_plan(plan_id: str, pipeline_manifest: PipelineManifest) -> RuntimePlan:
    return RuntimePlan(
        plan_id=plan_id,
        version="v1",
        universe=("BTC/IDR",),
        timeframe="1h",
        dataset_refs=(ArtifactRef(kind="dataset", id="ds-btc-1h", version="v1", sha256="1" * 64),),
        pipeline_ref=ArtifactRef(
            kind="pipeline",
            id=pipeline_manifest.pipeline_id,
            version="v1",
            sha256=manifest_digest(pipeline_manifest),
        ),
        feature_schema_hash="2" * 64,
        ordered_feature_names=("f1", "f2"),
        sizing_policy_ref=_policy_ref("sizing_policy", "sz1"),
        exit_policy_ref=_policy_ref("exit_policy", "ex1"),
        risk_policy_ref=_policy_ref("risk_policy", "rk1"),
        cost_policy_ref=_policy_ref("cost_policy", "cs1"),
        execution_policy_ref=_policy_ref("execution_policy", "eq1"),
        git_sha="3" * 40,
        environment_digest="4" * 64,
        seed=42,
    )


def _setup_lifecycle_services(tmp_path: Path):
    root = tmp_path / "lifecycle"
    root.mkdir(parents=True, exist_ok=True)

    pipeline_manifest = _sample_pipeline_manifest()
    pipeline_bytes = pipeline_manifest.model_dump_json().encode()

    def resolver(ref: ArtifactRef) -> bytes:
        if ref.kind == "pipeline":
            return pipeline_bytes
        return b"{}"

    candidate_registry = CandidateRegistry(
        root / "candidates",
        artifact_resolver=resolver,
        clock=lambda: datetime.now(UTC),
    )

    agent_factory = AgentFactory(
        root / "agents",
        candidate_resolver=lambda ref: candidate_registry.verify(ref),
        clock=lambda: datetime.now(UTC),
    )

    tournament_service = TournamentService(
        root / "tournaments",
        agent_factory=agent_factory,
        clock=lambda: datetime.now(UTC),
    )

    shadow_service = PortfolioShadowService(
        root=root / "portfolio_shadow",
        agent_factory=agent_factory,
        clock=lambda: datetime.now(UTC),
    )

    qual_payload = {
        "qualified": True,
        "elapsed_days": 95,
        "closed_forward_trades": 120,
        "incident_refs": [],
    }

    def promo_resolver(ref: ArtifactRef):
        if ref.kind in ("qualification", "qualification-decision"):
            return qual_payload
        return resolver(ref)

    promotion_service = PromotionService(
        root / "promotions",
        clock=lambda: datetime.now(UTC),
        artifact_resolver=promo_resolver,
        candidate_registry=candidate_registry,
    )

    candidate_adapter = DurableCandidateAdapter(candidate_registry)
    agent_adapter = DurableAgentAdapter(agent_factory)
    tournament_adapter = DurableTournamentAdapter(tournament_service)
    shadow_adapter = DurablePortfolioShadowAdapter(shadow_service)
    promotion_adapter = DurablePromotionAdapter(promotion_service)

    repo = ResearchReadRepository(
        agent_factory=agent_factory,
        tournament_service=tournament_service,
        shadow_service=shadow_service,
        service_backed=True,
    )

    app = create_research_app(
        repo,
        candidate_adapter=candidate_adapter,
        agent_adapter=agent_adapter,
        tournament_adapter=tournament_adapter,
        shadow_adapter=shadow_adapter,
        promotion_adapter=promotion_adapter,
    )

    return {
        "root": root,
        "app": app,
        "candidate_registry": candidate_registry,
        "agent_factory": agent_factory,
        "tournament_service": tournament_service,
        "shadow_service": shadow_service,
        "promotion_service": promotion_service,
        "candidate_adapter": candidate_adapter,
        "agent_adapter": agent_adapter,
        "tournament_adapter": tournament_adapter,
        "shadow_adapter": shadow_adapter,
        "promotion_adapter": promotion_adapter,
        "pipeline_manifest": pipeline_manifest,
    }


def test_unconfigured_lifecycle_services_return_503():
    repo = ResearchReadRepository(service_backed=True)
    app = create_research_app(repo)
    client = TestClient(app)

    for collection in ["candidates", "agents", "tournament", "portfolio-shadow", "promotions"]:
        resp = client.get(f"/research/{collection}")
        assert resp.status_code == 503
        assert resp.json()["detail"] == "RESEARCH_SOURCE_UNAVAILABLE"


def test_candidate_lifecycle_durable(tmp_path: Path):
    ctx = _setup_lifecycle_services(tmp_path)
    client = TestClient(ctx["app"])
    root = ctx["root"]
    pipeline = ctx["pipeline_manifest"]

    # Create dummy experiment evidence file
    evidence_file = root / "exp_result.json"
    evidence_file.write_text(json.dumps({"result": "ok"}), encoding="utf-8")

    plan = _make_runtime_plan("plan-01", pipeline)
    vplan = VerifiedRuntimePlan(
        plan=plan,
        plan_digest=manifest_digest(plan),
        verified_at_utc=datetime.now(UTC),
    )

    evidence = ExperimentEvidence(
        experiment_id="exp-life-1",
        status="SUCCESS",
        plan=vplan,
        result_digest="a" * 64,
        artifact_path=str(evidence_file),
    )

    # 1. Package candidate via API
    resp = client.post(
        "/research/candidates/package",
        json={
            "experiment_id": "exp-life-1",
            "review_ref": "review-operator-01",
            "experiment_evidence": evidence.model_dump(mode="json"),
        },
    )
    assert resp.status_code == 200
    cand_data = resp.json()["data"]
    assert cand_data["candidate_id"] == "cand_exp-life-1"
    assert cand_data["status"] == "BACKTEST_VERIFIED"

    # 2. List candidates
    resp = client.get("/research/candidates")
    assert resp.status_code == 200
    items = resp.json()["data"]["items"]
    assert len(items) == 1
    assert items[0]["candidate_id"] == "cand_exp-life-1"

    # 3. Get candidate detail
    resp = client.get(f"/research/candidates/{items[0]['id']}")
    assert resp.status_code == 200
    assert resp.json()["data"]["candidate_id"] == "cand_exp-life-1"

    # 4. Lifecycle transition (SHADOW_REGISTER)
    resp = client.post(
        f"/research/candidates/{cand_data['candidate_id']}/transition",
        json={"event": "SHADOW_REGISTER", "note": "admitted to shadow"},
    )
    assert resp.status_code == 200
    assert resp.json()["data"]["lifecycle"] == "SHADOW_REGISTER"

    # 5. Transition to RETIRE
    resp = client.post(
        f"/research/candidates/{cand_data['candidate_id']}/transition",
        json={"event": "RETIRE", "note": "retired by test"},
    )
    assert resp.status_code == 200
    assert resp.json()["data"]["lifecycle"] == "RETIRE"


def test_agent_lifecycle_durable(tmp_path: Path):
    ctx = _setup_lifecycle_services(tmp_path)
    client = TestClient(ctx["app"])
    root = ctx["root"]
    registry: CandidateRegistry = ctx["candidate_registry"]
    factory: AgentFactory = ctx["agent_factory"]
    pipeline = ctx["pipeline_manifest"]

    evidence_file = root / "exp_result.json"
    evidence_file.write_text(json.dumps({"result": "ok"}), encoding="utf-8")

    plan = _make_runtime_plan("plan-02", pipeline)
    vplan = VerifiedRuntimePlan(
        plan=plan,
        plan_digest=manifest_digest(plan),
        verified_at_utc=datetime.now(UTC),
    )
    evidence = ExperimentEvidence(
        experiment_id="exp-agent-1",
        status="SUCCESS",
        plan=vplan,
        result_digest="b" * 64,
        artifact_path=str(evidence_file),
    )
    cand_manifest = registry.package("exp-agent-1", "review-01", experiment=evidence)
    cand_ref = ArtifactRef(
        kind="candidate",
        id=cand_manifest.candidate_id,
        version=cand_manifest.version,
        sha256=manifest_digest(cand_manifest),
    )

    # Register agent
    policy_ref = ArtifactRef(kind="policy", id="pol-01", version="v1", sha256="0" * 64)
    agent_manifest = AgentManifest(
        agent_id="agent-01",
        version="v1",
        candidate_ref=cand_ref,
        cohort_id="cohort-01",
        namespace_id="ns-agent-01",
        initial_virtual_cash=Decimal("10000000"),
        runtime_policy_refs=(policy_ref,),
        canonical_feed_identity="indodax:public:BTC/IDR:1h",
    )
    factory.register(agent_manifest)

    # 1. List agents
    resp = client.get("/research/agents")
    assert resp.status_code == 200
    items = resp.json()["data"]["items"]
    assert len(items) == 1
    assert items[0]["agent_id"] == "agent-01"
    assert items[0]["status"] == "REGISTERED"

    # 2. Get agent detail
    resp = client.get("/research/agents/agent-01")
    assert resp.status_code == 200
    assert resp.json()["data"]["agent_id"] == "agent-01"

    # 3. Start agent
    resp = client.post("/research/agents/agent-01/start")
    assert resp.status_code == 200
    assert resp.json()["data"]["status"] == "RUNNING"

    # 4. Pause agent
    resp = client.post("/research/agents/agent-01/pause")
    assert resp.status_code == 200
    assert resp.json()["data"]["status"] == "PAUSED"

    # 5. Recover agent
    resp = client.post("/research/agents/agent-01/recover")
    assert resp.status_code == 200
    assert resp.json()["data"]["status"] in ("PAUSED", "RECOVERED")

    # 6. Retire agent
    resp = client.post("/research/agents/agent-01/retire")
    assert resp.status_code == 200
    assert resp.json()["data"]["status"] == "RETIRED"


def test_tournament_cohort_and_qualification(tmp_path: Path):
    ctx = _setup_lifecycle_services(tmp_path)
    client = TestClient(ctx["app"])
    tournament: TournamentService = ctx["tournament_service"]

    # 1. Create cohort
    cohort_manifest = CohortManifest(
        cohort_id="cohort-alpha",
        version="v1",
        agent_ids=("agent-a", "agent-b"),
        initial_virtual_cash=Decimal("10000000"),
        max_drawdown_limit=Decimal("0.15"),
    )
    resp = client.post(
        "/research/tournament/cohorts",
        json=cohort_manifest.model_dump(mode="json"),
    )
    assert resp.status_code == 200
    assert resp.json()["data"]["cohort_id"] == "cohort-alpha"

    # Record evidence: fails 90d/100trade gate
    tournament.record_agent_evidence(
        "agent-a",
        candidate_digest="1" * 64,
        forward_days=5,
        closed_trades_count=10,
        net_return=Decimal("0.25"),
        max_drawdown=Decimal("0.05"),
    )
    # agent-b exceeds max drawdown (0.20 > 0.15 limit -> excluded)
    tournament.record_agent_evidence(
        "agent-b",
        candidate_digest="2" * 64,
        forward_days=100,
        closed_trades_count=150,
        net_return=Decimal("0.30"),
        max_drawdown=Decimal("0.20"),
    )

    # 2. Get leaderboard
    resp = client.get("/research/tournament/cohort-alpha/leaderboard")
    assert resp.status_code == 200
    lb = resp.json()["data"]
    # agent-b must be excluded due to drawdown limit
    assert len(lb["entries"]) == 1
    assert lb["entries"][0]["agent_id"] == "agent-a"
    assert lb["entries"][0]["rank"] == 1
    # Note: rank 1 is NOT qualified!
    assert lb["entries"][0]["qualified"] is False
    assert len(lb["excluded_entries"]) == 1
    assert lb["excluded_entries"][0]["agent_id"] == "agent-b"
    assert "EXCEEDS_MAX_DRAWDOWN_LIMIT" in lb["excluded_entries"][0]["reason"]

    # 3. Qualification check fails closed
    resp = client.post("/research/tournament/agents/agent-a/qualify")
    assert resp.status_code == 200
    qual = resp.json()["data"]
    assert qual["qualified"] is False
    assert len(qual["rejection_reasons"]) > 0
    assert any("INSUFFICIENT" in r for r in qual["rejection_reasons"])


def test_portfolio_shadow_lifecycle(tmp_path: Path):
    ctx = _setup_lifecycle_services(tmp_path)
    client = TestClient(ctx["app"])

    cand1 = ArtifactRef(kind="candidate", id="cand-1", version="v1", sha256="1" * 64)
    cand2 = ArtifactRef(kind="candidate", id="cand-2", version="v1", sha256="2" * 64)

    policy = AllocationPolicy(
        policy_id="alloc-01",
        version="v1",
        pair_owners=(("BTC/IDR", "cand-1"), ("ETH/IDR", "cand-2")),
        is_qualified=True,
        cash_flow_rule_reviewed=True,
    )

    manifest = PortfolioShadowManifest(
        manifest_id="psm-01",
        candidate_refs=(cand1, cand2),
        initial_shared_cash=Decimal("50000000"),
        allocation_policy=policy,
        namespace_id="ns-shadow-01",
    )

    # 1. Create portfolio shadow run
    resp = client.post("/research/portfolio-shadow", json=manifest.model_dump(mode="json"))
    assert resp.status_code == 200
    run_data = resp.json()["data"]
    assert run_data["manifest_id"] == "psm-01"

    # 2. List runs
    resp = client.get("/research/portfolio-shadow")
    assert resp.status_code == 200
    items = resp.json()["data"]["items"]
    assert len(items) == 1
    assert items[0]["manifest_id"] == "psm-01"

    # 3. Get run detail
    resp = client.get(f"/research/portfolio-shadow/{run_data['run_id']}")
    assert resp.status_code == 200
    assert resp.json()["data"]["run_id"] == run_data["run_id"]

    # 4. Reconcile run
    resp = client.post(f"/research/portfolio-shadow/{run_data['run_id']}/reconcile")
    assert resp.status_code == 200
    rec = resp.json()["data"]
    assert rec["run_id"] == run_data["run_id"]
    assert rec["reconciled"] is True

    # 5. Overlapping pair owner must reject
    with pytest.raises(ValueError):
        AllocationPolicy(
            policy_id="alloc-bad",
            version="v1",
            pair_owners=(("BTC/IDR", "cand-1"), ("BTC/IDR", "cand-2")),
            is_qualified=True,
            cash_flow_rule_reviewed=True,
        )


def test_promotion_request_and_export(tmp_path: Path):
    ctx = _setup_lifecycle_services(tmp_path)
    client = TestClient(ctx["app"])
    root = ctx["root"]
    registry: CandidateRegistry = ctx["candidate_registry"]
    pipeline = ctx["pipeline_manifest"]

    evidence_file = root / "exp_result.json"
    evidence_file.write_text(json.dumps({"result": "ok"}), encoding="utf-8")

    plan = _make_runtime_plan("plan-03", pipeline)
    vplan = VerifiedRuntimePlan(
        plan=plan,
        plan_digest=manifest_digest(plan),
        verified_at_utc=datetime.now(UTC),
    )
    evidence = ExperimentEvidence(
        experiment_id="exp-promo-1",
        status="SUCCESS",
        plan=vplan,
        result_digest="c" * 64,
        artifact_path=str(evidence_file),
    )
    cand_manifest = registry.package("exp-promo-1", "review-01", experiment=evidence)
    cand_ref = ArtifactRef(
        kind="candidate",
        id=cand_manifest.candidate_id,
        version=cand_manifest.version,
        sha256=manifest_digest(cand_manifest),
    )

    # 1. Submit promotion request
    qual_ref = ArtifactRef(kind="qualification", id="qual-01", version="v1", sha256="9" * 64)
    req_payload = {
        "candidate_ref": cand_ref.model_dump(),
        "actor": "lead_quant",
        "reason": "Meets risk and execution criteria for review",
        "evidence_refs": [qual_ref.model_dump()],
    }
    resp = client.post("/research/promotions", json=req_payload)
    assert resp.status_code == 200
    req_data = resp.json()["data"]
    assert req_data["candidate_id"] == cand_manifest.candidate_id
    assert req_data["candidate_digest"] == cand_ref.sha256

    # 2. List promotions
    resp = client.get("/research/promotions")
    assert resp.status_code == 200
    items = resp.json()["data"]["items"]
    assert len(items) == 1
    assert items[0]["request_id"] == req_data["request_id"]

    # 3. Get promotion detail
    resp = client.get(f"/research/promotions/{req_data['request_id']}")
    assert resp.status_code == 200
    assert resp.json()["data"]["request_id"] == req_data["request_id"]

    # 4. Export candidate artifact
    resp = client.post(f"/research/promotions/{req_data['request_id']}/export")
    assert resp.status_code == 200
    export_data = resp.json()["data"]
    assert export_data["candidate_ref"]["id"] == cand_manifest.candidate_id
    assert "export_checksum" in export_data
    assert len(export_data["export_checksum"]) == 64
    # Check authority disclaimer invariant
    assert "NO_DEPLOYMENT_AUTHORITY" in export_data["authority_disclaimer"]
