"""Security boundary and promotion request bridge tests (RW9-01).

Acceptance Criteria:
- RW9-01-AC0: Rank-one alone cannot qualify request evidence (test_rw9_01_0).
- RW9-01-AC1: Request retry produces one record (test_rw9_01_1).
- RW9-01-AC2: Missing 90-day/100-trade or unresolved incident blocks export (test_rw9_01_2).
- RW9-01-AC3: Export digest mismatch rejected by production importer (test_rw9_01_3).
- RW9-01-AC4: Request cannot transition mode or submit order (test_rw9_01_4).
"""

from __future__ import annotations

import json
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest
from pydantic import ValidationError

from indodax_lab.contracts.identity import ArtifactRef
from indodax_lab.evaluation.promotion_requests import (
    ExportArtifact,
    ExportDigestMismatchError,
    ProductionImporter,
    ProductionImportReceipt,
    PromotionEvidenceError,
    PromotionRequest,
    PromotionRequestConflictError,
    PromotionService,
    UnqualifiedExportError,
)
from indodax_lab.paper.tournament_service import QualificationDecision

FIXED_NOW = datetime(2026, 9, 30, 12, 0, 0, tzinfo=UTC)


def _fake_clock() -> datetime:
    return FIXED_NOW


def _make_candidate_ref(cid: str = "BTC-C01", sha: str | None = None) -> ArtifactRef:
    return ArtifactRef(
        kind="candidate",
        id=cid,
        version="v1",
        sha256=sha or ("a" * 64),
    )


def _make_qual_decision(
    *,
    candidate_ref: ArtifactRef,
    elapsed_days: int = 95,
    closed_forward_trades: int = 120,
    incident_refs: tuple[str, ...] = (),
    qualified: bool = True,
    agent_id: str = "agent-btc-01",
) -> QualificationDecision:
    agent_ref = ArtifactRef(
        kind="agent",
        id=agent_id,
        version="v1",
        sha256="b" * 64,
    )
    return QualificationDecision(
        agent_ref=agent_ref,
        candidate_ref=candidate_ref,
        elapsed_days=elapsed_days,
        closed_forward_trades=closed_forward_trades,
        incident_refs=incident_refs,
        recovery_evidence_refs=(),
        qualified=qualified,
        rejection_reasons=() if qualified else ("UNQUALIFIED",),
        decided_at_utc=FIXED_NOW,
    )


def test_rw9_01_0(tmp_path: Path) -> None:
    """RW9-01-AC0: Rank-one alone cannot qualify request evidence."""
    cand_ref = _make_candidate_ref("cand-top-rank")

    # Leaderboard evidence where candidate is Rank 1, but without QualificationDecision
    leaderboard_ref = ArtifactRef(
        kind="leaderboard",
        id="cohort-q3-2026",
        version="v1",
        sha256="c" * 64,
    )
    leaderboard_payload = {
        "cohort_id": "cohort-q3-2026",
        "rank": 1,
        "candidate_id": cand_ref.id,
        "net_return": 0.45,
    }

    # Resolver that knows about leaderboard and an unqualified decision (rank 1 but unqualified)
    unqualified_decision = _make_qual_decision(
        candidate_ref=cand_ref,
        elapsed_days=40,  # < 90 days!
        closed_forward_trades=50,  # < 100 trades!
        qualified=False,
    )
    unqualified_qual_ref = ArtifactRef(
        kind="qualification",
        id="qual-cand-top-rank",
        version="v1",
        sha256="d" * 64,
    )

    qualified_decision = _make_qual_decision(
        candidate_ref=cand_ref,
        elapsed_days=95,
        closed_forward_trades=120,
        incident_refs=(),
        qualified=True,
    )
    qualified_ref = ArtifactRef(
        kind="qualification",
        id="qual-cand-top-rank-valid",
        version="v1",
        sha256="e" * 64,
    )

    store: dict[str, Any] = {
        f"leaderboard:{leaderboard_ref.id}:{leaderboard_ref.version}": leaderboard_payload,
        f"qualification:{unqualified_qual_ref.id}:{unqualified_qual_ref.version}": (
            unqualified_decision
        ),
        f"qualification:{qualified_ref.id}:{qualified_ref.version}": qualified_decision,
    }

    def resolver(ref: ArtifactRef) -> bytes:
        key = f"{ref.kind}:{ref.id}:{ref.version}"
        val = store[key]
        if isinstance(val, (bytes, str)):
            return val.encode("utf-8") if isinstance(val, str) else val
        if hasattr(val, "model_dump_json"):
            return val.model_dump_json().encode("utf-8")
        return json.dumps(val).encode("utf-8")

    service = PromotionService(
        root=tmp_path / "promotion",
        clock=_fake_clock,
        artifact_resolver=resolver,
    )

    # 1. Attempting request with ONLY rank-1 leaderboard evidence fails fail-closed
    with pytest.raises(PromotionEvidenceError) as exc_info:
        service.request(
            candidate_ref=cand_ref,
            evidence_refs=[leaderboard_ref],
            actor="researcher-01",
            reason="Champion of tournament cohort (rank 1)",
            request_id="req-rank-only-001",
        )
    assert (
        "RANK_ONE" in str(exc_info.value)
        or "QUALIFICATION" in str(exc_info.value)
    )

    # 2. Attempting request with rank-1 + unqualified decision fails fail-closed
    with pytest.raises(PromotionEvidenceError) as exc_info2:
        service.request(
            candidate_ref=cand_ref,
            evidence_refs=[leaderboard_ref, unqualified_qual_ref],
            actor="researcher-01",
            reason="Rank 1 with unqualified decision",
            request_id="req-unqual-002",
        )
    assert "UNQUALIFIED" in str(exc_info2.value) or "QUALIFIED" in str(exc_info2.value)

    # 3. Request with valid qualification decision succeeds
    req = service.request(
        candidate_ref=cand_ref,
        evidence_refs=[leaderboard_ref, qualified_ref],
        actor="researcher-01",
        reason="Rank 1 with verified qualification decision",
        request_id="req-valid-003",
    )
    assert req.request_id == "req-valid-003"
    assert req.candidate_ref == cand_ref


def test_rw9_01_1(tmp_path: Path) -> None:
    """RW9-01-AC1: Request retry produces one record."""
    cand_ref = _make_candidate_ref("cand-idemp")
    qual_decision = _make_qual_decision(candidate_ref=cand_ref)
    qual_ref = ArtifactRef(
        kind="qualification",
        id="qual-idemp",
        version="v1",
        sha256="1" * 64,
    )

    def resolver(ref: ArtifactRef) -> bytes:
        return qual_decision.model_dump_json().encode("utf-8")

    service = PromotionService(
        root=tmp_path / "promotion",
        clock=_fake_clock,
        artifact_resolver=resolver,
    )

    # First request
    req1 = service.request(
        candidate_ref=cand_ref,
        evidence_refs=[qual_ref],
        actor="operator_1",
        reason="Passing all forward qualification criteria",
        request_id="req-idemp-001",
    )
    assert req1.request_id == "req-idemp-001"

    # Retry with identical parameters -> idempotent, produces same record
    req2 = service.request(
        candidate_ref=cand_ref,
        evidence_refs=[qual_ref],
        actor="operator_1",
        reason="Passing all forward qualification criteria",
        request_id="req-idemp-001",
    )
    assert req1.request_id == req2.request_id
    assert req1.candidate_digest == req2.candidate_digest

    # Verify underlying store contains exactly 1 record
    all_requests = service.list_requests()
    assert len(all_requests) == 1
    assert all_requests[0].request_id == "req-idemp-001"

    # Conflicting retry with different candidate_ref under same request_id must be rejected
    other_cand = _make_candidate_ref("cand-conflicting", sha="9" * 64)
    with pytest.raises(PromotionRequestConflictError) as exc_info:
        service.request(
            candidate_ref=other_cand,
            evidence_refs=[qual_ref],
            actor="operator_1",
            reason="Passing all forward qualification criteria",
            request_id="req-idemp-001",
        )
    assert "CONFLICT" in str(exc_info.value)

    # Store count remains strictly 1
    assert len(service.list_requests()) == 1


def test_rw9_01_2(tmp_path: Path) -> None:
    """RW9-01-AC2: Missing 90-day/100-trade or incident blocks qualified export."""
    cand_ref = _make_candidate_ref("cand-gates")

    # Case A: < 90 days (89 days, 150 trades, 0 incidents)
    decision_short_days = _make_qual_decision(
        candidate_ref=cand_ref,
        elapsed_days=89,
        closed_forward_trades=150,
        incident_refs=(),
        qualified=False,
    )
    ref_short_days = ArtifactRef(
        kind="qualification",
        id="qual-short-days",
        version="v1",
        sha256="2" * 64,
    )

    # Case B: < 100 trades (95 days, 99 trades, 0 incidents)
    decision_few_trades = _make_qual_decision(
        candidate_ref=cand_ref,
        elapsed_days=95,
        closed_forward_trades=99,
        incident_refs=(),
        qualified=False,
    )
    ref_few_trades = ArtifactRef(
        kind="qualification",
        id="qual-few-trades",
        version="v1",
        sha256="3" * 64,
    )

    # Case C: Unresolved incident (95 days, 150 trades, 1 unresolved incident)
    decision_incident = _make_qual_decision(
        candidate_ref=cand_ref,
        elapsed_days=95,
        closed_forward_trades=150,
        incident_refs=("INC-2026-09-01",),
        qualified=False,
    )
    ref_incident = ArtifactRef(
        kind="qualification",
        id="qual-incident",
        version="v1",
        sha256="4" * 64,
    )

    # Case D: Fully qualified (95 days, 150 trades, 0 incidents, qualified=True)
    decision_qualified = _make_qual_decision(
        candidate_ref=cand_ref,
        elapsed_days=95,
        closed_forward_trades=150,
        incident_refs=(),
        qualified=True,
    )
    ref_qualified = ArtifactRef(
        kind="qualification",
        id="qual-ok",
        version="v1",
        sha256="5" * 64,
    )

    store = {
        "qual-short-days": decision_short_days,
        "qual-few-trades": decision_few_trades,
        "qual-incident": decision_incident,
        "qual-ok": decision_qualified,
    }

    def resolver(ref: ArtifactRef) -> bytes:
        return store[ref.id].model_dump_json().encode("utf-8")

    service = PromotionService(
        root=tmp_path / "promotion",
        clock=_fake_clock,
        artifact_resolver=resolver,
    )

    # Submitting short days export attempt
    with pytest.raises((UnqualifiedExportError, PromotionEvidenceError)) as exc_a:
        service.request(
            candidate_ref=cand_ref,
            evidence_refs=[ref_short_days],
            actor="tester",
            reason="testing short days",
            request_id="req-short-days",
        )
        service.export("req-short-days")
    err_a = str(exc_a.value)
    assert "90" in err_a or "DAYS" in err_a or "UNQUALIFIED" in err_a

    # Submitting few trades export attempt
    with pytest.raises((UnqualifiedExportError, PromotionEvidenceError)) as exc_b:
        service.request(
            candidate_ref=cand_ref,
            evidence_refs=[ref_few_trades],
            actor="tester",
            reason="testing few trades",
            request_id="req-few-trades",
        )
        service.export("req-few-trades")
    err_b = str(exc_b.value)
    assert "100" in err_b or "TRADES" in err_b or "UNQUALIFIED" in err_b

    # Submitting unresolved incident export attempt
    with pytest.raises((UnqualifiedExportError, PromotionEvidenceError)) as exc_c:
        service.request(
            candidate_ref=cand_ref,
            evidence_refs=[ref_incident],
            actor="tester",
            reason="testing incident",
            request_id="req-incident",
        )
        service.export("req-incident")
    err_c = str(exc_c.value)
    assert "INCIDENT" in err_c or "UNQUALIFIED" in err_c

    # Fully qualified candidate exports successfully
    service.request(
        candidate_ref=cand_ref,
        evidence_refs=[ref_qualified],
        actor="tester",
        reason="fully qualified forward shadow",
        request_id="req-ok",
    )
    artifact = service.export("req-ok")
    assert isinstance(artifact, ExportArtifact)
    assert artifact.candidate_ref == cand_ref
    assert artifact.export_checksum is not None
    assert len(artifact.export_checksum) == 64


def test_rw9_01_3(tmp_path: Path) -> None:
    """RW9-01-AC3: Export digest mismatch rejected by production importer."""
    cand_ref = _make_candidate_ref("cand-export-verify")
    qual_decision = _make_qual_decision(candidate_ref=cand_ref)
    qual_ref = ArtifactRef(
        kind="qualification",
        id="qual-exp",
        version="v1",
        sha256="6" * 64,
    )

    def resolver(ref: ArtifactRef) -> bytes:
        return qual_decision.model_dump_json().encode("utf-8")

    service = PromotionService(
        root=tmp_path / "promotion",
        clock=_fake_clock,
        artifact_resolver=resolver,
    )

    service.request(
        candidate_ref=cand_ref,
        evidence_refs=[qual_ref],
        actor="operator_audit",
        reason="Candidate passed all gates",
        request_id="req-verify-01",
    )
    valid_export = service.export("req-verify-01")

    importer = ProductionImporter()

    # Valid export passes verification and import
    assert importer.verify(valid_export) is True
    receipt = importer.import_export(valid_export)
    assert isinstance(receipt, ProductionImportReceipt)
    assert receipt.candidate_id == cand_ref.id
    assert receipt.export_checksum == valid_export.export_checksum

    # 1. Tampered checksum is rejected fail-closed
    tampered_checksum_export = valid_export.model_copy(
        update={"export_checksum": "f" * 64}
    )
    with pytest.raises(ExportDigestMismatchError) as exc_info:
        importer.verify(tampered_checksum_export)
    assert "EXPORT_DIGEST_MISMATCH" in str(exc_info.value)

    with pytest.raises(ExportDigestMismatchError):
        importer.import_export(tampered_checksum_export)

    # 2. Tampered content (e.g. altered author) with original checksum is rejected
    tampered_content_export = valid_export.model_copy(
        update={"author": "malicious_actor"}
    )
    with pytest.raises(ExportDigestMismatchError) as exc_info2:
        importer.verify(tampered_content_export)
    assert "EXPORT_DIGEST_MISMATCH" in str(exc_info2.value)


def test_rw9_01_4(tmp_path: Path) -> None:
    """RW9-01-AC4: Request cannot transition mode or submit order."""
    cand_ref = _make_candidate_ref("cand-zero-auth")
    qual_decision = _make_qual_decision(candidate_ref=cand_ref)
    qual_ref = ArtifactRef(
        kind="qualification",
        id="qual-auth",
        version="v1",
        sha256="7" * 64,
    )

    def resolver(ref: ArtifactRef) -> bytes:
        return qual_decision.model_dump_json().encode("utf-8")

    service = PromotionService(
        root=tmp_path / "promotion",
        clock=_fake_clock,
        artifact_resolver=resolver,
    )

    req = service.request(
        candidate_ref=cand_ref,
        evidence_refs=[qual_ref],
        actor="operator",
        reason="Testing authority boundaries",
        request_id="req-auth-01",
    )
    export_art = service.export("req-auth-01")
    importer = ProductionImporter()
    receipt = importer.import_export(export_art)

    # 1. PromotionRequest has zero live execution authority and NO deployed field
    assert not hasattr(req, "deployed")
    assert not hasattr(req, "mode")
    assert not hasattr(req, "execution_mode")
    assert not hasattr(req, "credentials")

    # Extra fields like deployed or mode are rejected fail-closed
    with pytest.raises(ValidationError):
        PromotionRequest(
            request_id="req-bad",
            candidate_ref=cand_ref,
            candidate_digest=cand_ref.sha256,
            actor="op",
            reason="r",
            evidence_refs=(qual_ref,),
            deployed=True,  # type: ignore[call-arg]
        )

    with pytest.raises(ValidationError):
        PromotionRequest(
            request_id="req-bad2",
            candidate_ref=cand_ref,
            candidate_digest=cand_ref.sha256,
            actor="op",
            reason="r",
            evidence_refs=(qual_ref,),
            execution_mode="LIVE",  # type: ignore[call-arg]
        )

    # 2. ExportArtifact has zero live execution authority and NO deployed field
    assert not hasattr(export_art, "deployed")
    assert not hasattr(export_art, "mode")
    assert not hasattr(export_art, "execution_mode")

    with pytest.raises(ValidationError):
        ExportArtifact(
            export_id="exp-bad",
            request_ref=qual_ref,
            candidate_ref=cand_ref,
            runtime_plan_ref=qual_ref,
            component_hashes={},
            evidence_hashes={},
            export_checksum="0" * 64,
            author="op",
            deployed=True,  # type: ignore[call-arg]
        )

    # 3. ProductionImportReceipt has NO deployed field
    assert not hasattr(receipt, "deployed")
    assert not hasattr(receipt, "mode")
    assert not hasattr(receipt, "execution_mode")

    # 4. PromotionService has zero venue, ordering, or mode transition authority
    forbidden_methods = [
        "submit_order",
        "place_order",
        "cancel_order",
        "transition_mode",
        "set_mode",
        "activate_live",
        "deploy",
    ]
    for method in forbidden_methods:
        assert not hasattr(service, method), f"PromotionService must not expose {method}"
