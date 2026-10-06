"""J6-8 per-agent drawdown allowance, degradation diagnostic, and retirement (Risk Policy v1.1).

Versioned policy values from ``docs/decisions/J6-RESOLUTIONS-2026-10.md`` §J6-8:
- Per-agent drawdown allowance: IDR 30.000.
- Degradation diagnostic over rolling 30 closed trades (net expectancy,
  observed slippage vs model, calibration hit-rate).
- Automatic return-to-shadow: 2 consecutive negative months AND negative
  rolling-30 net expectancy. Full retirement always requires approval.
- Observed slippage > 2x model over rolling-30 raises a review flag only.

Pure evaluation helpers; durable lifecycle transitions stay in
``portfolio/lifecycle.py`` and ``paper/agents.py``. No network/credentials.
"""

from __future__ import annotations

from collections.abc import Sequence
from decimal import Decimal

from pydantic import BaseModel, ConfigDict, Field

POLICY_ID = "risk-agent-drawdown"
POLICY_VERSION = "1.1.0"

AGENT_DRAWDOWN_ALLOWANCE_IDR = Decimal("30000")
ROLLING_WINDOW_TRADES = 30
SLIPPAGE_REVIEW_MULTIPLE = Decimal("2")
RETURN_TO_SHADOW_CONSECUTIVE_MONTHS = 2
FULL_RETIREMENT_REQUIRES_APPROVAL = True


class ClosedTrade(BaseModel):
    """One closed trade with net PnL and slippage evidence (all IDR)."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    net_pnl_idr: Decimal
    modelled_slippage_idr: Decimal = Field(ge=0)
    observed_slippage_idr: Decimal = Field(ge=0)
    predicted_win: bool | None = None


class Rolling30Diagnostic(BaseModel):
    """Degradation diagnostic over the trailing window (up to 30 trades)."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    trade_count: int
    is_complete: bool
    net_expectancy_idr: Decimal
    observed_slippage_total_idr: Decimal
    modelled_slippage_total_idr: Decimal
    slippage_review_flag: bool
    calibration_hit_rate: float | None
    reasons: tuple[str, ...] = ()


class ReturnToShadowDecision(BaseModel):
    """Automatic return-to-shadow verdict with named reasons."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    should_return: bool
    reasons: tuple[str, ...]


class FullRetirementReceipt(BaseModel):
    """Approval-gated full-retirement authorization (never automatic)."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    agent_id: str
    approval_ref: str
    policy_id: str = POLICY_ID
    policy_version: str = POLICY_VERSION


def exceeds_allowance(realized_loss_idr: Decimal) -> bool:
    """True when a per-agent realized loss exceeds the IDR 30.000 allowance."""
    return realized_loss_idr < -AGENT_DRAWDOWN_ALLOWANCE_IDR


def rolling_30_diagnostic(trades: Sequence[ClosedTrade]) -> Rolling30Diagnostic:
    """Evaluate net expectancy, slippage, and calibration over trailing ≤30 trades."""
    window = tuple(trades[-ROLLING_WINDOW_TRADES:])
    count = len(window)
    if count == 0:
        raise ValueError("NO_CLOSED_TRADES_FOR_DIAGNOSTIC")
    net_total = sum((t.net_pnl_idr for t in window), Decimal("0"))
    expectancy = net_total / count
    observed_total = sum((t.observed_slippage_idr for t in window), Decimal("0"))
    modelled_total = sum((t.modelled_slippage_idr for t in window), Decimal("0"))
    review_flag = modelled_total > 0 and observed_total > SLIPPAGE_REVIEW_MULTIPLE * modelled_total
    predicted = [t for t in window if t.predicted_win is not None]
    hit_rate: float | None = None
    if predicted:
        hits = sum(1 for t in predicted if t.predicted_win == (t.net_pnl_idr > 0))
        hit_rate = hits / len(predicted)
    reasons: list[str] = []
    if review_flag:
        reasons.append("SLIPPAGE_ABOVE_2X_MODEL")
    if count < ROLLING_WINDOW_TRADES:
        reasons.append("WINDOW_INCOMPLETE")
    return Rolling30Diagnostic(
        trade_count=count,
        is_complete=count == ROLLING_WINDOW_TRADES,
        net_expectancy_idr=expectancy,
        observed_slippage_total_idr=observed_total,
        modelled_slippage_total_idr=modelled_total,
        slippage_review_flag=review_flag,
        calibration_hit_rate=hit_rate,
        reasons=tuple(reasons),
    )


def should_return_to_shadow(
    monthly_net_idr: Sequence[Decimal],
    diagnostic: Rolling30Diagnostic,
) -> ReturnToShadowDecision:
    """Auto return-to-shadow iff 2 consecutive negative months + negative rolling-30 expectancy."""
    months = tuple(monthly_net_idr)
    tail = months[-RETURN_TO_SHADOW_CONSECUTIVE_MONTHS:]
    consecutive_negative = len(tail) == RETURN_TO_SHADOW_CONSECUTIVE_MONTHS and all(
        m < 0 for m in tail
    )
    negative_expectancy = diagnostic.is_complete and diagnostic.net_expectancy_idr < 0
    reasons: list[str] = []
    if consecutive_negative:
        reasons.append("TWO_CONSECUTIVE_NEGATIVE_MONTHS")
    if negative_expectancy:
        reasons.append("NEGATIVE_ROLLING_30_EXPECTANCY")
    if not diagnostic.is_complete:
        reasons.append("WINDOW_INCOMPLETE_NO_AUTO_ACTION")
    should_return = bool(consecutive_negative and negative_expectancy)
    if not should_return:
        reasons.append("REMAIN_ACTIVE")
    return ReturnToShadowDecision(should_return=should_return, reasons=tuple(reasons))


def full_retirement_needs_approval() -> bool:
    """Full retirement always requires explicit approval; never automatic."""
    return FULL_RETIREMENT_REQUIRES_APPROVAL


def request_full_retirement(agent_id: str, approval_ref: str | None) -> FullRetirementReceipt:
    """Authorize full retirement only with an explicit approval reference."""
    if not approval_ref:
        raise ValueError("APPROVAL_REQUIRED:FULL_RETIREMENT_NEEDS_APPROVAL")
    return FullRetirementReceipt(agent_id=agent_id, approval_ref=approval_ref)
