"""K4: append-only, hash-chained G0-G7 sign-off journal with an independent-reviewer rule.

The console only ever READS the derived registry; the CLI appends. A gate can be PASS only when the
previous gate is PASS, every requirement of the gate is recorded as met with evidence, and the
reviewer is not the person who did the work. Any edit or deletion in the journal breaks the chain
and the registry then reads as absent (nothing passes) instead of trusting a tampered file.
"""

from __future__ import annotations

import json
from datetime import UTC, datetime
from pathlib import Path

import pytest

from indodax_lab.api.services.readiness import GATES, build_readiness, read_registry
from indodax_lab.api.services.readiness_journal import (
    JOURNAL_FILE,
    SignoffError,
    append_gate,
    append_requirement,
    derive_registry,
    load_journal,
)

AT = datetime(2026, 10, 7, 12, 0, tzinfo=UTC)


def _meet_gate(root: Path, gate: str, *, by: str = "dev-agent") -> None:
    definition = next(g for g in GATES if g.id == gate)
    for requirement in definition.requirements:
        if requirement.target is None:
            append_requirement(
                root, key=requirement.key, met=True, evidence_ref=f"evidence/{requirement.key}",
                recorded_by=by, at=AT,
            )
        else:
            append_requirement(
                root, key=requirement.key, current=requirement.target,
                evidence_ref=f"evidence/{requirement.key}", recorded_by=by, at=AT,
            )


def test_gate_pass_needs_every_requirement_met_with_evidence(tmp_path: Path) -> None:
    with pytest.raises(SignoffError, match="SIGNOFF_REQUIREMENTS_NOT_MET:G0"):
        append_gate(tmp_path, gate="G0", status="PASS", work_owner="a", reviewer="b", at=AT)
    _meet_gate(tmp_path, "G0")
    entry = append_gate(tmp_path, gate="G0", status="PASS", work_owner="a", reviewer="b", at=AT)
    assert entry["kind"] == "gate" and entry["seq"] == len(load_journal(tmp_path)) - 1
    registry = derive_registry(tmp_path)
    assert registry["gates"]["G0"]["status"] == "PASS"
    assert registry["gates"]["G0"]["signed_off_by"] == "b"
    view = build_readiness(registry, mode="SHADOW")
    assert {g["id"]: g["status"] for g in view["gates"]}["G0"] == "PASS"


def test_reviewer_must_be_independent_of_the_work_owner(tmp_path: Path) -> None:
    _meet_gate(tmp_path, "G0")
    for reviewer in ("Owner-A", " owner-a "):
        with pytest.raises(SignoffError, match="SIGNOFF_REVIEWER_NOT_INDEPENDENT"):
            append_gate(
                tmp_path, gate="G0", status="PASS", work_owner="owner-a", reviewer=reviewer, at=AT
            )
    with pytest.raises(SignoffError, match="SIGNOFF_REVIEWER_REQUIRED"):
        append_gate(tmp_path, gate="G0", status="PASS", work_owner="a", reviewer="  ", at=AT)


def test_gates_pass_in_order(tmp_path: Path) -> None:
    _meet_gate(tmp_path, "G1")
    with pytest.raises(SignoffError, match="SIGNOFF_PREVIOUS_GATE_NOT_PASS:G0"):
        append_gate(tmp_path, gate="G1", status="PASS", work_owner="a", reviewer="b", at=AT)


def test_requirement_inputs_are_validated(tmp_path: Path) -> None:
    with pytest.raises(SignoffError, match="SIGNOFF_UNKNOWN_REQUIREMENT"):
        append_requirement(tmp_path, key="G9.1", met=True, evidence_ref="x", recorded_by="a", at=AT)
    with pytest.raises(SignoffError, match="SIGNOFF_EVIDENCE_REQUIRED"):
        append_requirement(tmp_path, key="G0.1", met=True, evidence_ref=" ", recorded_by="a", at=AT)
    with pytest.raises(SignoffError, match="SIGNOFF_VALUE_KIND_MISMATCH"):
        append_requirement(
            tmp_path, key="G3.days", met=True, evidence_ref="x", recorded_by="a", at=AT
        )
    with pytest.raises(SignoffError, match="SIGNOFF_VALUE_KIND_MISMATCH"):
        append_requirement(
            tmp_path, key="G0.1", current=3, evidence_ref="x", recorded_by="a", at=AT
        )
    with pytest.raises(SignoffError, match="SIGNOFF_VALUE_INVALID"):
        append_requirement(
            tmp_path, key="G3.days", current=float("nan"), evidence_ref="x", recorded_by="a", at=AT
        )
    with pytest.raises(SignoffError, match="SIGNOFF_RECORDER_REQUIRED"):
        append_requirement(tmp_path, key="G0.1", met=True, evidence_ref="x", recorded_by="", at=AT)


def test_a_later_unmet_requirement_revokes_the_pass_basis(tmp_path: Path) -> None:
    _meet_gate(tmp_path, "G0")
    append_gate(tmp_path, gate="G0", status="PASS", work_owner="a", reviewer="b", at=AT)
    append_requirement(
        tmp_path, key="G0.2", met=False, evidence_ref="ci/red", recorded_by="ci", at=AT
    )
    # The recorded PASS stands as history, but the derived registry no longer claims it.
    registry = derive_registry(tmp_path)
    assert registry["gates"]["G0"]["status"] == "BLOCKED"
    assert "G0.2" in registry["gates"]["G0"]["note"]


def test_a_pass_can_be_revoked_explicitly(tmp_path: Path) -> None:
    _meet_gate(tmp_path, "G0")
    append_gate(tmp_path, gate="G0", status="PASS", work_owner="a", reviewer="b", at=AT)
    append_gate(
        tmp_path, gate="G0", status="BLOCKED", work_owner="a", reviewer="b",
        note="secret scan reopened", at=AT,
    )
    assert derive_registry(tmp_path)["gates"]["G0"]["status"] == "BLOCKED"
    assert [e["kind"] for e in load_journal(tmp_path)][-2:] == ["gate", "gate"]  # history kept


def test_chain_detects_edit_deletion_and_reorder(tmp_path: Path) -> None:
    _meet_gate(tmp_path, "G0")
    append_gate(tmp_path, gate="G0", status="PASS", work_owner="a", reviewer="b", at=AT)
    path = tmp_path / JOURNAL_FILE
    original = path.read_text(encoding="utf-8").splitlines()

    edited = list(original)
    record = json.loads(edited[2])
    record["recorded_by"] = "someone-else"
    edited[2] = json.dumps(record, sort_keys=True)
    path.write_text("\n".join(edited) + "\n", encoding="utf-8")
    with pytest.raises(SignoffError, match="SIGNOFF_CHAIN_BROKEN"):
        load_journal(tmp_path)

    path.write_text("\n".join(original[:3] + original[4:]) + "\n", encoding="utf-8")
    with pytest.raises(SignoffError, match="SIGNOFF_CHAIN_BROKEN"):
        load_journal(tmp_path)

    swapped = list(original)
    swapped[1], swapped[2] = swapped[2], swapped[1]
    path.write_text("\n".join(swapped) + "\n", encoding="utf-8")
    with pytest.raises(SignoffError, match="SIGNOFF_CHAIN_BROKEN"):
        load_journal(tmp_path)


def test_a_broken_journal_makes_the_registry_absent_not_trusted(tmp_path: Path) -> None:
    _meet_gate(tmp_path, "G0")
    append_gate(tmp_path, gate="G0", status="PASS", work_owner="a", reviewer="b", at=AT)
    assert read_registry(tmp_path)["gates"]["G0"]["status"] == "PASS"
    path = tmp_path / JOURNAL_FILE
    forged = path.read_text(encoding="utf-8").replace("evidence/", "forged/")
    path.write_text(forged, encoding="utf-8")
    assert read_registry(tmp_path) is None  # fail closed: nothing passes


def test_without_a_journal_the_legacy_registry_file_is_still_read(tmp_path: Path) -> None:
    (tmp_path / "readiness.json").write_text('{"gates": {"G0": {"status": "IN_PROGRESS"}}}')
    assert read_registry(tmp_path)["gates"]["G0"]["status"] == "IN_PROGRESS"


def test_the_journal_wins_over_a_hand_edited_registry_file(tmp_path: Path) -> None:
    (tmp_path / "readiness.json").write_text('{"gates": {"G0": {"status": "PASS"}}}')
    append_requirement(
        tmp_path, key="G0.1", met=True, evidence_ref="x", recorded_by="a", at=AT
    )
    assert read_registry(tmp_path)["gates"].get("G0", {}).get("status") != "PASS"


def test_cli_records_verifies_and_refuses_with_a_reason(tmp_path: Path, capsys) -> None:
    from indodax_lab.cli.signoff import main

    root = str(tmp_path)
    assert main(["--root", root, "requirement", "--key", "G0.1", "--met",
                 "--evidence", "ci/1", "--by", "alice"]) == 0
    assert main(["--root", root, "requirement", "--key", "G3.days", "--current", "41",
                 "--evidence", "shadow/log", "--by", "alice"]) == 0
    assert main(["--root", root, "gate", "--gate", "G0", "--status", "PASS",
                 "--work-owner", "alice", "--reviewer", "bob"]) == 2
    err = capsys.readouterr().err
    assert "SIGNOFF_REQUIREMENTS_NOT_MET:G0" in err
    assert main(["--root", root, "verify"]) == 0
    assert '"entries": 2' in capsys.readouterr().out
    assert main(["--root", root, "show"]) == 0
