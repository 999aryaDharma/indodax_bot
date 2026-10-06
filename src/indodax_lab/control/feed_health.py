"""J6-9 feed health, UNKNOWN persistence, and escalation policy (Risk Policy v1.1).

Versioned values from ``docs/decisions/J6-RESOLUTIONS-2026-10.md`` §J6-9:
- Feed unhealthy > 120 s → UNKNOWN.
- UNKNOWN persistent > 30 min → CRITICAL incident + escalation, reusing the
  ``control/incident_escalation.py`` module defaults (CRITICAL, 10 min, ≤3).
- Failed heartbeat criterion: 3 missed heartbeats in a row.
- Ack silences/stops escalation via ``IncidentEscalator.handle_ack`` and never
  opens gates (``ACK_OPENS_GATES is False`` documents the invariant).

Pure evaluation helpers; delivery stays in ``incident_escalation.py``.
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum

from indodax_lab.control.incident_escalation import EscalationPolicy

POLICY_ID = "risk-feed-health"
POLICY_VERSION = "1.1.0"

FEED_UNKNOWN_AFTER_SECONDS = 120.0
UNKNOWN_CRITICAL_AFTER_SECONDS = 1800.0
HEARTBEAT_MISSED_FAILURE_COUNT = 3

# Ack mutes/escalates notification only; it never opens gates.
ACK_OPENS_GATES = False


class FeedHealth(StrEnum):
    HEALTHY = "HEALTHY"
    UNKNOWN = "UNKNOWN"


@dataclass(frozen=True)
class UnknownIncident:
    severity: str
    reason: str
    unknown_duration_seconds: float
    escalation: EscalationPolicy


def default_escalation_policy() -> EscalationPolicy:
    """Escalation in force: the incident_escalation module defaults (CRITICAL, 10 min, ≤3)."""
    return EscalationPolicy()


def evaluate_feed_health(seconds_since_last_message: float) -> FeedHealth:
    """Feed with no healthy message for >120 s is UNKNOWN."""
    if seconds_since_last_message <= FEED_UNKNOWN_AFTER_SECONDS:
        return FeedHealth.HEALTHY
    return FeedHealth.UNKNOWN


def evaluate_unknown_persistence(unknown_duration_seconds: float) -> UnknownIncident | None:
    """UNKNOWN persisting >30 min becomes a CRITICAL incident with escalation."""
    if unknown_duration_seconds <= UNKNOWN_CRITICAL_AFTER_SECONDS:
        return None
    return UnknownIncident(
        severity="CRITICAL",
        reason="UNKNOWN_PERSISTENT_OVER_30MIN",
        unknown_duration_seconds=unknown_duration_seconds,
        escalation=default_escalation_policy(),
    )


class HeartbeatMonitor:
    """Tracks consecutive missed heartbeats; 3 in a row is a failed heartbeat."""

    def __init__(self) -> None:
        self.consecutive_misses = 0

    def register(self, missed: bool) -> bool:
        """Record one heartbeat slot; returns True when the failure criterion trips."""
        self.consecutive_misses = self.consecutive_misses + 1 if missed else 0
        return self.consecutive_misses >= HEARTBEAT_MISSED_FAILURE_COUNT
