"""J6-9 feed health / UNKNOWN / escalation policy (Risk Policy v1.1) — RED."""

from __future__ import annotations

from datetime import timedelta

from indodax_lab.control.feed_health import (
    FEED_UNKNOWN_AFTER_SECONDS,
    HEARTBEAT_MISSED_FAILURE_COUNT,
    UNKNOWN_CRITICAL_AFTER_SECONDS,
    FeedHealth,
    HeartbeatMonitor,
    default_escalation_policy,
    evaluate_feed_health,
    evaluate_unknown_persistence,
)
from indodax_lab.control.incident_escalation import EscalationPolicy


def test_feed_unknown_threshold_is_120s() -> None:
    assert FEED_UNKNOWN_AFTER_SECONDS == 120.0
    assert evaluate_feed_health(119.9) is FeedHealth.HEALTHY
    assert evaluate_feed_health(120.0) is FeedHealth.HEALTHY
    assert evaluate_feed_health(120.1) is FeedHealth.UNKNOWN


def test_unknown_critical_threshold_is_30min() -> None:
    assert UNKNOWN_CRITICAL_AFTER_SECONDS == 1800.0
    assert evaluate_unknown_persistence(1799.9) is None
    incident = evaluate_unknown_persistence(1800.1)
    assert incident is not None
    assert incident.severity == "CRITICAL"


def test_unknown_incident_reuses_escalation_module_defaults() -> None:
    incident = evaluate_unknown_persistence(3600.0)
    assert incident is not None
    assert incident.escalation == EscalationPolicy()
    assert incident.escalation.min_severity == "CRITICAL"
    assert incident.escalation.escalate_after == timedelta(minutes=10)
    assert incident.escalation.max_escalations == 3


def test_default_escalation_policy_matches_module() -> None:
    assert default_escalation_policy() == EscalationPolicy()


def test_heartbeat_failure_criterion_is_3_missed() -> None:
    assert HEARTBEAT_MISSED_FAILURE_COUNT == 3
    monitor = HeartbeatMonitor()
    assert monitor.register(missed=False) is False
    assert monitor.register(missed=True) is False
    assert monitor.register(missed=True) is False
    assert monitor.register(missed=True) is True


def test_heartbeat_success_resets_streak() -> None:
    monitor = HeartbeatMonitor()
    monitor.register(missed=True)
    monitor.register(missed=True)
    monitor.register(missed=False)
    assert monitor.consecutive_misses == 0
    assert monitor.register(missed=True) is False


def test_ack_never_opens_gates_documented() -> None:
    # Ack only silences/stops escalation (incident_escalation.handle_ack);
    # it must never report a gate opening.
    from indodax_lab.control.feed_health import ACK_OPENS_GATES

    assert ACK_OPENS_GATES is False
