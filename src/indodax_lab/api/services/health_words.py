"""One-word health states derived only from observations this process actually made."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import Any

from indodax_lab.api.services.observation import MarksUnavailable

STALE_AFTER = timedelta(minutes=5)


def venue_health_word(recorder: Any, now: datetime | None = None) -> str:
    """HEALTHY / WARNING / CRITICAL from the recent request log; UNKNOWN with no requests."""
    summary = recorder.summary()
    if summary["requests_total"] == 0:
        return "UNKNOWN"
    moment = now or datetime.now(UTC)
    last_ok = summary["last_success_at"]
    rate = summary["error_rate"] or Decimal("0")
    if last_ok is None or moment - last_ok > STALE_AFTER or rate >= Decimal("0.5"):
        return "CRITICAL"
    if rate >= Decimal("0.1"):
        return "WARNING"
    return "HEALTHY"


def market_health_word(mark_source: Any) -> str:
    """Marks fetched fresh from the public ticker means market data is reachable right now."""
    if mark_source is None:
        return "UNKNOWN"
    try:
        mark_source.get_marks()
    except MarksUnavailable:
        return "CRITICAL"
    return "HEALTHY"


def risk_state_word(insight: Any) -> str:
    """Worst limit utilization status; UNKNOWN when no limit could be evaluated."""
    statuses = {item.status for item in insight.risk_limits().items}
    if "BREACH" in statuses:
        return "CRITICAL"
    if "WARN" in statuses:
        return "WARNING"
    if "WITHIN_LIMIT" in statuses and "UNAVAILABLE" not in statuses:
        return "HEALTHY"  # a limit that could not be evaluated is not within it
    return "UNKNOWN"
