from __future__ import annotations

from indodax_lab.api.services.readiness import GATES, build_readiness


def by_id(view):
    return {gate["id"]: gate for gate in view["gates"]}


def test_without_a_registry_nothing_passes_and_later_gates_are_locked() -> None:
    view = build_readiness(None, mode="SHADOW")
    gates = by_id(view)
    assert [g["id"] for g in view["gates"]] == [g.id for g in GATES]
    assert gates["G0"]["status"] == "NOT_STARTED"
    assert all(gates[g]["status"] == "LOCKED" for g in ("G1", "G2", "G3", "G4", "G5", "G6", "G7"))
    assert view["registry_present"] is False
    assert all(r["status"] == "NOT_EVALUATED" for g in view["gates"] for r in g["requirements"])


def test_a_pass_needs_a_recorded_signoff_and_shows_who_signed() -> None:
    registry = {
        "gates": {"G0": {"status": "PASS", "signed_off_by": "arya", "signed_off_at": "2026-09-12"}}
    }
    gates = by_id(build_readiness(registry, mode="SHADOW"))
    assert gates["G0"]["signed_off_by"] == "arya"
    assert gates["G1"]["status"] == "NOT_STARTED"  # previous passed, so it is open, not locked
    assert gates["G2"]["status"] == "LOCKED"


def test_unknown_status_values_are_ignored() -> None:
    gates = by_id(build_readiness({"gates": {"G0": {"status": "DONE!!"}}}, mode=None))
    assert gates["G0"]["status"] == "NOT_STARTED"


def test_g3_progress_counters_compare_with_their_targets() -> None:
    registry = {"requirements": {"G3.days": {"current": 41}, "G3.trades": {"current": 100}}}
    rows = {
        r["key"]: r for r in by_id(build_readiness(registry, mode="SHADOW"))["G3"]["requirements"]
    }
    assert rows["G3.days"]["status"] == "IN_PROGRESS" and rows["G3.days"]["source"] == "RECORDED"
    assert rows["G3.trades"]["status"] == "MET"


def test_observed_counters_win_and_zero_tolerance_means_equal_zero() -> None:
    registry = {"requirements": {"G3.incidents": {"current": 0}}}
    view = build_readiness(
        registry, mode="SHADOW", observed={"G3.incidents": 2.0, "G3.risk_breaches": 0.0}
    )
    rows = {r["key"]: r for r in by_id(view)["G3"]["requirements"]}
    assert (
        rows["G3.incidents"]["current"] == 2.0 and rows["G3.incidents"]["status"] == "IN_PROGRESS"
    )
    assert rows["G3.incidents"]["source"] == "OBSERVED"
    assert rows["G3.risk_breaches"]["status"] == "MET"


def test_check_requirements_are_met_only_when_recorded_as_met() -> None:
    registry = {"requirements": {"G0.1": {"met": True, "evidence": "ci/run/812"}}}
    rows = {r["key"]: r for r in by_id(build_readiness(registry, mode=None))["G0"]["requirements"]}
    assert rows["G0.1"]["status"] == "MET" and rows["G0.1"]["evidence"] == "ci/run/812"
    assert rows["G0.2"]["status"] == "NOT_EVALUATED"


def test_mode_eligibility_lists_unmet_gates_and_never_skips_a_mode() -> None:
    view = build_readiness(
        {"gates": {"G0": {"status": "PASS"}, "G1": {"status": "PASS"}}}, mode="SHADOW"
    )
    assert view["next_mode"] == "MANUAL_APPROVAL"
    assert view["unmet_gates"] == ["G2", "G3", "G4", "G5"]
    assert build_readiness(None, mode="READ_ONLY")["next_mode"] == "SHADOW"
    assert build_readiness(None, mode="HALTED")["next_mode"] is None
