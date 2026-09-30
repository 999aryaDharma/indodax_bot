"""Integration tests for Workbench form and graph editors (RW8-02).

Guarantees:
- Form→graph→form roundtrip preserves identical semantic digest (AC0).
- Stale edits return 409 conflict and preserve saved draft in storage (AC1).
- Invalid DAG cycle blocks experiment submission (AC2).
- Clone completed/running experiment creates new identity and resets status (AC3).
- Adding unknown executable component is rejected with 400 UNKNOWN_COMPONENT (AC4).
- Form and YAML edits use one revisioned draft validator and preserve semantic identity (AC5).
"""

from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from indodax_lab.contracts.identity import ArtifactRef, manifest_digest
from indodax_lab.contracts.workbench import PipelineEdge, PipelineManifest, PipelineNode
from indodax_lab.paper.portfolio_shadow import PortfolioShadowService
from indodax_lab.pipelines.validation import canonicalize, export_yaml
from indodax_lab.web.research_api import (
    ExperimentRepository,
    LeaderboardStore,
    PaperAgentStore,
    PipelineDraftRepository,
    ResearchReadRepository,
    create_research_app,
    form_to_graph,
    graph_to_form,
)


def _policy_ref(kind: str) -> ArtifactRef:
    return ArtifactRef(kind=kind, id=f"{kind}_v1", version="1.0.0", sha256="0" * 64)


def _sample_manifest(pipeline_id: str = "pipeline-01") -> PipelineManifest:
    nodes = (
        PipelineNode(node_id="ds_1", kind="dataset_input", output_port="MarketObservation"),
        PipelineNode(node_id="strat_c07", kind="ta", output_port="DecisionProposal"),
        PipelineNode(node_id="gate", kind="gate_veto", output_port="SignalIntent"),
        PipelineNode(node_id="sizing", kind="sizing", output_port="SignalIntent"),
        PipelineNode(node_id="exits", kind="exits", output_port="SignalIntent"),
    )
    edges = (
        PipelineEdge(
            source_node="ds_1",
            source_port="MarketObservation",
            target_node="strat_c07",
            target_port="MarketObservation",
        ),
        PipelineEdge(
            source_node="strat_c07",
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
        version="1.0.0",
        nodes=nodes,
        edges=edges,
        component_refs=(
            ArtifactRef(kind="strategy_manifest", id="C07", version="1.0.0", sha256="0" * 64),
        ),
        dataset_timeframe_constraints={"btc_idr": ("1h",)},
        ensemble_parameters={},
        sizing_policy_ref=_policy_ref("sizing_policy"),
        exit_policy_ref=_policy_ref("exit_policy"),
        risk_policy_ref=_policy_ref("risk_policy"),
        cost_policy_ref=_policy_ref("cost_policy"),
        execution_policy_ref=_policy_ref("execution_policy"),
        schema_version="v1",
    )


@pytest.fixture
def repo(tmp_path: Path) -> ResearchReadRepository:
    agent_store = PaperAgentStore(tmp_path / "agents.db")
    shadow_service = PortfolioShadowService(root=tmp_path / "shadow")
    leaderboard_store = LeaderboardStore(tmp_path / "leaderboard.db")
    return ResearchReadRepository(
        agent_store=agent_store,
        shadow_service=shadow_service,
        leaderboard_store=leaderboard_store,
        db_root=tmp_path,
    )


@pytest.fixture
def draft_repo() -> PipelineDraftRepository:
    return PipelineDraftRepository()


@pytest.fixture
def experiment_repo() -> ExperimentRepository:
    return ExperimentRepository()


@pytest.fixture
def client(
    repo: ResearchReadRepository,
    draft_repo: PipelineDraftRepository,
    experiment_repo: ExperimentRepository,
) -> TestClient:
    app = create_research_app(repo, draft_repo=draft_repo, experiment_repo=experiment_repo)
    return TestClient(app)


def test_rw8_02_0():
    """RW8-02-AC0: Form→graph→form roundtrip has identical semantic digest."""
    manifest = _sample_manifest()
    graph = form_to_graph(manifest)
    reconstructed = graph_to_form(graph)

    orig_canonical = canonicalize(manifest)
    reconstructed_canonical = canonicalize(reconstructed)

    assert manifest_digest(orig_canonical) == manifest_digest(reconstructed_canonical)

    # Reversing node presentation order in graph does not change canonical digest
    graph_reversed_nodes = dict(graph)
    graph_reversed_nodes["nodes"] = list(reversed(graph["nodes"]))
    reconstructed_reversed = graph_to_form(graph_reversed_nodes)
    assert manifest_digest(canonicalize(reconstructed_reversed)) == manifest_digest(orig_canonical)


def test_rw8_02_1(client: TestClient, draft_repo: PipelineDraftRepository):
    """RW8-02-AC1: Stale edit returns conflict and preserves saved draft."""
    manifest = _sample_manifest()

    # Create draft
    resp = client.post("/research/pipelines/drafts", json={"manifest": manifest.model_dump()})
    assert resp.status_code == 200
    draft_data = resp.json()["data"]
    draft_id = draft_data["draft_id"]
    assert draft_data["revision"] == 1

    # Update draft successfully with expected_revision=1
    updated_manifest = manifest.model_copy(update={"version": "1.0.1"})
    patch_resp = client.patch(
        f"/research/pipelines/drafts/{draft_id}?expected_revision=1",
        json={"manifest": updated_manifest.model_dump()},
    )
    assert patch_resp.status_code == 200
    assert patch_resp.json()["data"]["revision"] == 2

    # Attempt stale update with expected_revision=1 -> 409 Conflict
    stale_manifest = manifest.model_copy(update={"version": "1.0.2-stale"})
    stale_resp = client.patch(
        f"/research/pipelines/drafts/{draft_id}?expected_revision=1",
        json={"manifest": stale_manifest.model_dump()},
    )
    assert stale_resp.status_code == 409
    assert stale_resp.json()["detail"] == "STALE_DRAFT_REVISION"

    # Verify saved draft in repository is preserved without mutation
    saved_draft = draft_repo.get_draft(draft_id)
    assert saved_draft is not None
    assert saved_draft["revision"] == 2
    assert saved_draft["manifest"]["version"] == "1.0.1"


def test_rw8_02_2(client: TestClient, experiment_repo: ExperimentRepository):
    """RW8-02-AC2: Invalid cycle blocks experiment submission."""
    # Manifest with a cycle: node A -> node B -> node A
    cyclic_nodes = (
        PipelineNode(node_id="node_a", kind="ta", output_port="DecisionProposal"),
        PipelineNode(node_id="node_b", kind="gate_veto", output_port="SignalIntent"),
    )
    cyclic_edges = (
        PipelineEdge(
            source_node="node_a",
            source_port="DecisionProposal",
            target_node="node_b",
            target_port="DecisionProposal",
        ),
        PipelineEdge(
            source_node="node_b",
            source_port="SignalIntent",
            target_node="node_a",
            target_port="SignalIntent",
        ),
    )
    cyclic_manifest = PipelineManifest(
        pipeline_id="cyclic-pipeline",
        version="1.0.0",
        nodes=cyclic_nodes,
        edges=cyclic_edges,
        component_refs=(),
        dataset_timeframe_constraints={"btc_idr": ("1h",)},
        sizing_policy_ref=_policy_ref("sizing_policy"),
        exit_policy_ref=_policy_ref("exit_policy"),
        risk_policy_ref=_policy_ref("risk_policy"),
        cost_policy_ref=_policy_ref("cost_policy"),
        execution_policy_ref=_policy_ref("execution_policy"),
    )

    resp = client.post(
        "/research/experiments",
        json={
            "pipeline_manifest": cyclic_manifest.model_dump(),
            "dataset_id": "btc_idr_1h",
            "purpose": "BACKTEST",
        },
    )
    assert resp.status_code == 400
    assert resp.json()["detail"] == "INVALID_CYCLE_DETECTED"

    # Verify no experiment was created
    assert len(experiment_repo._experiments) == 0


def test_rw8_02_3(client: TestClient):
    """RW8-02-AC3: Clone completed experiment creates new identity."""
    manifest = _sample_manifest()

    # Create and run experiment
    resp = client.post(
        "/research/experiments",
        json={
            "pipeline_manifest": manifest.model_dump(),
            "dataset_id": "btc_idr_1h",
            "purpose": "BACKTEST",
        },
    )
    assert resp.status_code == 200
    exp_id = resp.json()["data"]["experiment_id"]

    run_resp = client.post(f"/research/experiments/{exp_id}/run")
    assert run_resp.status_code == 200
    assert run_resp.json()["data"]["status"] == "RUNNING"

    # Clone experiment
    clone_resp = client.post(f"/research/experiments/{exp_id}/clone")
    assert clone_resp.status_code == 200
    cloned_data = clone_resp.json()["data"]

    assert cloned_data["experiment_id"] != exp_id
    assert cloned_data["status"] == "DRAFT"
    assert cloned_data["pipeline_id"] == resp.json()["data"]["pipeline_id"]
    assert cloned_data["dataset_id"] == resp.json()["data"]["dataset_id"]

    # Verify original experiment is preserved
    orig_resp = client.get(f"/research/experiments/{exp_id}")
    assert orig_resp.status_code == 200
    assert orig_resp.json()["data"]["status"] == "RUNNING"


def test_rw8_02_4(client: TestClient):
    """RW8-02-AC4: Browser cannot add unknown executable component."""
    bad_manifest = {
        "pipeline_id": "bad-pipeline",
        "version": "1.0.0",
        "nodes": [
            {"node_id": "evil_node", "kind": "unapproved_python_eval", "output_port": "Any"}
        ],
        "edges": [],
        "component_refs": [],
        "dataset_timeframe_constraints": {},
        "sizing_policy_ref": _policy_ref("sizing_policy").model_dump(),
        "exit_policy_ref": _policy_ref("exit_policy").model_dump(),
        "risk_policy_ref": _policy_ref("risk_policy").model_dump(),
        "cost_policy_ref": _policy_ref("cost_policy").model_dump(),
        "execution_policy_ref": _policy_ref("execution_policy").model_dump(),
    }

    # Draft creation rejects unknown executable component
    draft_resp = client.post("/research/pipelines/drafts", json={"manifest": bad_manifest})
    assert draft_resp.status_code == 400
    assert draft_resp.json()["detail"] == "UNKNOWN_COMPONENT"

    # Experiment creation also rejects unknown executable component
    exp_resp = client.post(
        "/research/experiments",
        json={"pipeline_manifest": bad_manifest, "dataset_id": "btc_idr_1h"},
    )
    assert exp_resp.status_code == 400
    assert exp_resp.json()["detail"] == "UNKNOWN_COMPONENT"


def test_rw8_02_program_5(client: TestClient):
    """RW8-02-AC5: Form and YAML edits use one revisioned draft validator.

    Semantic identity is preserved across formats.
    """
    manifest = _sample_manifest()

    # Form creation
    resp = client.post("/research/pipelines/drafts", json={"manifest": manifest.model_dump()})
    assert resp.status_code == 200
    draft_data = resp.json()["data"]
    draft_id = draft_data["draft_id"]
    rev1_digest = draft_data["digest"]
    assert draft_data["revision"] == 1
    assert rev1_digest == manifest_digest(canonicalize(manifest))

    # Export canonical YAML
    yaml_str = export_yaml(manifest)

    # Update draft using YAML presentation
    yaml_resp = client.patch(
        f"/research/pipelines/drafts/{draft_id}?expected_revision=1",
        json={"yaml": yaml_str},
    )
    assert yaml_resp.status_code == 200
    updated_data = yaml_resp.json()["data"]
    assert updated_data["revision"] == 2
    assert updated_data["digest"] == rev1_digest
