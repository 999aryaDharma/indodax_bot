from __future__ import annotations

from datetime import UTC, datetime, timedelta
from pathlib import Path

from indodax_lab.api.services.incidents import (
    IncidentDetector,
    IncidentStore,
    build_incidents_view,
    incident_label,
)

T0 = datetime(2026, 10, 2, 12, 0, tzinfo=UTC)
OK = {
    "mode": "SHADOW",
    "venue_health": "HEALTHY",
    "market_health": "HEALTHY",
    "risk_status": "HEALTHY",
    "unknown_orders": 0,
    "kill_switch": False,
    "reconciliation_healthy": True,
    "mismatch_count": 0,
}


def detector(tmp_path: Path):
    now = [T0]
    store = IncidentStore(tmp_path / "incidents.sqlite3")
    return IncidentDetector(store, clock=lambda: now[0]), store, now


def test_healthy_observations_open_nothing(tmp_path: Path) -> None:
    det, store, _ = detector(tmp_path)
    det.observe(OK)
    det.observe(OK)
    assert store.open_by_key() == {}
    assert store.first_observation() is None


def test_a_condition_opens_once_and_closes_when_it_clears(tmp_path: Path) -> None:
    det, store, now = detector(tmp_path)
    bad = {**OK, "reconciliation_healthy": False, "mismatch_count": 1}
    det.observe(bad)
    det.observe(bad)  # still on: no second incident
    assert list(store.open_by_key()) == ["reconciliation_mismatch"]
    now[0] = T0 + timedelta(seconds=90)
    det.observe(OK)
    view = build_incidents_view(store, 30, now[0])
    assert view["open"] == 0 and view["window_count"] == 1
    incident = view["incidents"][0]
    assert incident["id"] == incident_label(1) == "INC-0001"
    assert incident["duration_seconds"] == 90
    assert [e["message"].split(" · ")[-1] for e in incident["events"]] == [
        "observed",
        "condition cleared",
    ]
    assert view["median_resolve_seconds"] == 90


def test_unknown_inputs_never_open_incidents(tmp_path: Path) -> None:
    det, store, _ = detector(tmp_path)
    det.observe(
        {"reconciliation_healthy": None, "venue_health": "UNKNOWN", "risk_status": "UNKNOWN"}
    )
    assert store.open_by_key() == {}


def test_each_condition_maps_to_its_severity(tmp_path: Path) -> None:
    det, store, now = detector(tmp_path)
    det.observe(
        {
            **OK,
            "kill_switch": True,
            "unknown_orders": 2,
            "venue_health": "WARNING",
            "market_health": "CRITICAL",
            "risk_status": "CRITICAL",
        }
    )
    view = build_incidents_view(store, 30, now[0])
    by_key = {i["key"]: i["severity"] for i in view["incidents"]}
    assert by_key == {
        "kill_switch_armed": "HALT",
        "unknown_orders": "CRITICAL",
        "venue_degraded": "WARN",
        "market_data_degraded": "CRITICAL",
        "risk_limit": "CRITICAL",
    }
    assert view["last_halt_at"] == T0


def test_mode_transition_is_a_standalone_control_event(tmp_path: Path) -> None:
    det, store, now = detector(tmp_path)
    det.observe(OK)
    det.observe({**OK, "mode": "HALTED"})
    messages = [e["message"] for e in store.loose_events(T0 - timedelta(days=1))]
    assert "Execution mode SHADOW → HALTED" in messages
    assert "mode_halted" in store.open_by_key()


def test_history_survives_a_reopened_store(tmp_path: Path) -> None:
    det, store, now = detector(tmp_path)
    det.observe({**OK, "venue_health": "WARNING"})
    reopened = IncidentStore(tmp_path / "incidents.sqlite3")
    assert list(reopened.open_by_key()) == ["venue_degraded"]
    assert reopened.first_observation() == T0
