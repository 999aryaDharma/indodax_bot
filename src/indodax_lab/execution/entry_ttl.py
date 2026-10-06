"""J6-5 entry TTL / TIF / emergency-exit policy (Risk Policy v1.1, provisional).

- Entry limit TTL 120 s unfilled -> CANCEL. A reprice is a new proposal,
  never an in-place edit (orders are frozen snapshots).
- TIF for entries is GTC, limit-first (enforced by venue/router semantics).
- Emergency market exit needs explicit approval, otherwise fail-closed.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta

#: J6-5 (P): unfilled entry limit expires after 120 seconds.
ENTRY_LIMIT_TTL_SECONDS = 120


def is_entry_expired(created_at: datetime, now: datetime) -> bool:
    """True once the entry limit has lived at least the TTL."""
    return (now - created_at) >= timedelta(seconds=ENTRY_LIMIT_TTL_SECONDS)


def resolve_expired_entry(created_at: datetime, now: datetime) -> str:
    """Expired entry resolves to CANCEL; live ones HOLD. Never reprice."""
    return "CANCEL" if is_entry_expired(created_at, now) else "HOLD"


@dataclass(frozen=True)
class EmergencyExitGrant:
    """Explicit approval for one emergency market exit (no auto-market)."""

    operator_ref: str
    reason: str


def authorize_emergency_market_exit(
    *,
    approved: bool,
    operator_ref: str,
    reason: str = "",
) -> EmergencyExitGrant:
    """Fail-closed gate: no approval (or blank ref) -> PermissionError."""
    if not approved or not operator_ref.strip():
        raise PermissionError("EMERGENCY_MARKET_EXIT_REQUIRES_APPROVAL")
    return EmergencyExitGrant(operator_ref=operator_ref.strip(), reason=reason)
