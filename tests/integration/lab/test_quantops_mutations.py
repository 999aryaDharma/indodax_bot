"""Integration tests for Sprint RW7-02: Audited QuantOps research mutations.

Covers:
- test_rw7_02_0: Same request retry creates one job/version/agent (idempotency).
- test_rw7_02_1: Same request ID with different payload rejects (payload conflict).
- test_rw7_02_2: Completed experiment/candidate edits reject (immutability).
- test_rw7_02_3: Failed request audit survives restart.
- test_rw7_02_4: No tool can reset production risk or activate release (fail-closed boundary).
"""

from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path
from types import SimpleNamespace

from indodax_lab.contracts.identity import ArtifactRef
from indodax_lab.mcp.mutation_tools import (
    CODE_FORBIDDEN_CAPABILITY,
    CODE_IMMUTABLE_ENTITY,
    CODE_PAYLOAD_CONFLICT,
    FORBIDDEN_TOOLS,
    MutationCapabilities,
    MutationEnvelope,
    QuantOpsMutationServer,
)
from indodax_lab.paper.agents import AgentFactory

NOW = datetime(2026, 9, 30, 12, 0, 0, tzinfo=UTC)
SHA_CAND = "c" * 64


def _cand_ref(cid: str = "cand_01") -> ArtifactRef:
    return ArtifactRef(kind="candidate", id=cid, version="v1", sha256=SHA_CAND)


def _setup_server(tmp_path: Path) -> tuple[QuantOpsMutationServer, AgentFactory, Path]:
    db_path = tmp_path / "quantops_mutations.sqlite3"
    agents_root = tmp_path / "agents"
    factory = AgentFactory(
        root=agents_root,
        candidate_resolver=lambda ref: SimpleNamespace(
            candidate_digest=ref.sha256, plan_digest=f"plan_{ref.id}"
        ),
    )
    caps = MutationCapabilities(agent_factory=factory)
    server = QuantOpsMutationServer(db_path=db_path, capabilities=caps, clock=lambda: NOW)
    return server, factory, db_path


def test_rw7_02_0(tmp_path: Path) -> None:
    """RW7-02-AC0: Same request retry creates one job/version/agent."""
    server, factory, _ = _setup_server(tmp_path)

    manifest_payload = {
        "agent_id": "agent_alpha",
        "version": "v1",
        "candidate_ref": _cand_ref("cand_alpha").model_dump(),
        "cohort_id": "cohort_01",
        "initial_virtual_cash": "1000000",
        "currency": "IDR",
        "runtime_policy_refs": [],
        "namespace_id": "ns_alpha",
        "canonical_feed_identity": "feed_alpha",
    }
    envelope = MutationEnvelope(
        actor="quant_researcher",
        request_id="req_agent_create_01",
        reason="Register candidate agent",
        expected_revision=0,
        payload={"manifest": manifest_payload},
    )

    # First call: creates agent
    result1 = server.call("create_agent", envelope)
    assert result1.outcome == "SUCCESS"
    assert "agent_alpha" in result1.after_refs

    # Verification: Exactly one agent registered in factory
    assert factory.count() == 1

    # Retry call with identical request_id and payload:
    result2 = server.call("create_agent", envelope)
    assert result2.outcome == "SUCCESS"
    assert result2.audit_event_id == result1.audit_event_id
    assert result2.after_refs == result1.after_refs

    # Invariant: exactly one agent was created, not two!
    assert factory.count() == 1


def test_rw7_02_1(tmp_path: Path) -> None:
    """RW7-02-AC1: Same request ID with different payload rejects."""
    server, _, _ = _setup_server(tmp_path)

    envelope_orig = MutationEnvelope(
        actor="quant_researcher",
        request_id="req_draft_01",
        reason="Create initial dataset draft",
        expected_revision=0,
        payload={"pair": "btc_idr", "timeframe": "1h"},
    )
    result_orig = server.call("create_dataset_draft", envelope_orig)
    assert result_orig.outcome == "SUCCESS"

    # Conflicting payload with same request_id
    envelope_conflict = MutationEnvelope(
        actor="quant_researcher",
        request_id="req_draft_01",
        reason="Create conflicting dataset draft",
        expected_revision=0,
        payload={"pair": "eth_idr", "timeframe": "15m"},
    )
    result_conflict = server.call("create_dataset_draft", envelope_conflict)
    assert result_conflict.outcome == "REJECTED"
    assert result_conflict.error is not None
    assert result_conflict.error["code"] == CODE_PAYLOAD_CONFLICT


def test_rw7_02_2(tmp_path: Path) -> None:
    """RW7-02-AC2: Completed experiment/candidate edits reject."""
    server, _, _ = _setup_server(tmp_path)

    # Register completed experiment in capabilities store
    server.record_experiment_state("exp_completed_01", state="COMPLETED", revision=1)

    envelope = MutationEnvelope(
        actor="quant_researcher",
        request_id="req_edit_exp_01",
        reason="Attempt edit on completed experiment",
        expected_revision=1,
        payload={"experiment_id": "exp_completed_01", "notes": "New parameters"},
    )

    result = server.call("edit_pipeline_draft", envelope)
    assert result.outcome == "REJECTED"
    assert result.error is not None
    assert result.error["code"] == CODE_IMMUTABLE_ENTITY


def test_rw7_02_3(tmp_path: Path) -> None:
    """RW7-02-AC3: Failed request audit survives restart."""
    server1, _, db_path = _setup_server(tmp_path)

    # Invoke a bad request (e.g. revision conflict or invalid params)
    envelope = MutationEnvelope(
        actor="quant_researcher",
        request_id="req_fail_01",
        reason="Intentional invalid request",
        expected_revision=99,
        payload={"nonexistent_param": True},
    )
    result_fail = server1.call("edit_pipeline_draft", envelope)
    assert result_fail.outcome == "REJECTED"
    fail_audit_id = result_fail.audit_event_id

    # Simulate restart across crash: close server1 and open server2 with same db_path
    del server1
    server2 = QuantOpsMutationServer(db_path=db_path, clock=lambda: NOW)

    # Invariant: failed request audit is preserved across restart
    audit_events = server2.get_audit_events("req_fail_01")
    assert len(audit_events) >= 1
    assert any(ev["audit_event_id"] == fail_audit_id for ev in audit_events)
    assert any(ev["status"] == "REJECTED" for ev in audit_events)


def test_rw7_02_4(tmp_path: Path) -> None:
    """RW7-02-AC4: No tool can reset production risk or activate release."""
    server, _, _ = _setup_server(tmp_path)

    for forbidden in FORBIDDEN_TOOLS:
        envelope = MutationEnvelope(
            actor="quant_researcher",
            request_id=f"req_forbidden_{forbidden}",
            reason="Illegal production action",
            expected_revision=0,
            payload={},
        )
        result = server.call(forbidden, envelope)
        assert result.outcome == "REJECTED"
        assert result.error is not None
        assert result.error["code"] in {CODE_FORBIDDEN_CAPABILITY, "TOOL_UNKNOWN"}

    # Invariant: request_promotion is allowed as maximum capability, but does not deploy
    envelope_promo = MutationEnvelope(
        actor="quant_researcher",
        request_id="req_promo_check",
        reason="Request promotion only",
        expected_revision=0,
        payload={"candidate_ref": _cand_ref("cand_01").model_dump()},
    )
    result_promo = server.call("request_promotion", envelope_promo)
    # request_promotion returns promotion request, with NO deployed field or live venue authority
    assert result_promo.outcome in {"SUCCESS", "REJECTED"}
    if result_promo.data:
        assert "deployed" not in result_promo.data
