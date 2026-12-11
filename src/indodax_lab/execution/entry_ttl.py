"""J6-5 entry TTL / TIF / emergency-exit policy (Risk Policy v1.2, provisional).

- Entry limit TTL 900 s (15 min; v1.1 was 120 s) unfilled -> CANCEL. A reprice is a new proposal,
  never an in-place edit (orders are frozen snapshots).
- TIF for entries is GTC, limit-first (enforced by venue/router semantics).
- Submit price tolerance: refuse when the best ask drifted more than 0.3%
  above the proposal price; no reference price -> refuse (fail closed).
- Emergency market exit needs explicit approval, otherwise fail-closed.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta
from decimal import Decimal

#: J6-5 v1.2 (P): unfilled entry limit expires after 15 minutes.
ENTRY_LIMIT_TTL_SECONDS = 900
#: J6-5 v1.2: maximum adverse drift of the best ask over the proposal price.
ENTRY_PRICE_TOLERANCE = Decimal("0.003")


def is_entry_expired(created_at: datetime, now: datetime) -> bool:
    """True once the entry limit has lived at least the TTL."""
    return (now - created_at) >= timedelta(seconds=ENTRY_LIMIT_TTL_SECONDS)


def resolve_expired_entry(created_at: datetime, now: datetime) -> str:
    """Expired entry resolves to CANCEL; live ones HOLD. Never reprice."""
    return "CANCEL" if is_entry_expired(created_at, now) else "HOLD"


def check_entry_price_drift(
    proposal_price: Decimal, best_ask: Decimal | None, stop_loss: Decimal | None = None
) -> None:
    """Refuse an entry whose best ask moved > 0.3% above the proposal price.

    A cheaper ask is not adverse and passes, unless it is already at or below the
    plan's stop (the position would be stopped out on arrival). A missing or
    non-positive reference is unknown, never zero: the entry is refused.
    """
    if best_ask is None or best_ask <= Decimal("0") or proposal_price <= Decimal("0"):
        raise ValueError("ENTRY_PRICE_REFERENCE_UNAVAILABLE")
    if stop_loss is not None and best_ask <= stop_loss:
        raise ValueError(f"ENTRY_ASK_AT_OR_BELOW_STOP:{best_ask}<={stop_loss}")
    drift = (best_ask - proposal_price) / proposal_price
    if drift > ENTRY_PRICE_TOLERANCE:
        raise ValueError(
            f"ENTRY_PRICE_DRIFT:{drift} exceeds {ENTRY_PRICE_TOLERANCE}; re-propose"
        )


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
