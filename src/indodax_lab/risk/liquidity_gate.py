"""J6-7 pre-trade pair liquidity gate (Risk Policy v1.2, owner amendment 2026-10-07).

Versioned values from ``docs/decisions/J6-RESOLUTIONS-2026-10.md`` §J6-7/v1.2:
- Spread <= 0.25% of mid; impact (VWAP vs best) <= 0.20% (P).
- Executable depth on the CONSUMED side (BUY -> asks, SELL -> bids), summed
  within best price +/- 0.20%, in IDR notional, >= 5x the order notional.
- Book age = now minus the OLDER of (venue timestamp, local receive time),
  <= 10 s (P); without a venue timestamp the receive time is used. Closed
  bar age <= 120 s.
- Missing book/bar is UNAVAILABLE, never zero: no new exposure. Risk-reducing
  exits are never blocked by these entry-only rules (findings are advisories).

Pure evaluation; no network or credentials. Live proof stays evidence-gated.
"""

from __future__ import annotations

from datetime import datetime, timedelta
from decimal import Decimal

from pydantic import BaseModel, ConfigDict, Field

from indodax_lab.backtest.costs import OrderSide

POLICY_ID = "risk-liquidity-gate"
POLICY_VERSION = "1.2.0"

SPREAD_MAX = Decimal("0.0025")
IMPACT_CEILING = Decimal("0.0020")
DEPTH_BAND = Decimal("0.0020")
DEPTH_MULTIPLE_MIN = Decimal("5")
BOOK_MAX_AGE_SECONDS = 10
BAR_MAX_AGE_SECONDS = 120


class BookLevel(BaseModel):
    """One price level; ``qty`` is base-asset quantity."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    price: Decimal = Field(gt=0)
    qty: Decimal = Field(gt=0)


class OrderBookSnapshot(BaseModel):
    """Executable book; asks ascending, bids descending (best first)."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    pair: str
    asks: tuple[BookLevel, ...]
    bids: tuple[BookLevel, ...]
    venue_ts: datetime | None
    received_at: datetime


class LiquidityDecision(BaseModel):
    """Gate verdict with named reasons (blocking) and advisories (exits)."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    eligible: bool
    reasons: tuple[str, ...] = ()
    advisories: tuple[str, ...] = ()
    spread: Decimal | None = None
    depth_idr: Decimal | None = None
    impact: Decimal | None = None
    book_age_seconds: Decimal | None = None
    policy_id: str = POLICY_ID
    policy_version: str = POLICY_VERSION


def _impact(levels: tuple[BookLevel, ...], notional: Decimal) -> Decimal | None:
    """VWAP distance from the best price to fill ``notional``; None if the book is short."""
    best = levels[0].price
    remaining = notional
    qty = Decimal("0")
    for level in levels:
        take = min(remaining, level.price * level.qty)
        qty += take / level.price
        remaining -= take
        if remaining <= 0:
            break
    if remaining > 0 or qty <= 0:
        return None
    vwap = notional / qty
    return abs(vwap - best) / best


def evaluate_liquidity(
    book: OrderBookSnapshot | None,
    *,
    side: OrderSide,
    order_notional_idr: Decimal,
    risk_reducing: bool,
    bar_available_at: datetime | None,
    now: datetime,
) -> LiquidityDecision:
    """Evaluate the J6-7 gate for one intended order."""
    findings: list[str] = []
    spread = depth = impact = age = None

    if bar_available_at is None or now - bar_available_at > timedelta(
        seconds=BAR_MAX_AGE_SECONDS
    ):
        findings.append("BAR_STALE")

    if book is None or not book.asks or not book.bids:
        findings.append("BOOK_UNAVAILABLE")
    else:
        origin = book.received_at if book.venue_ts is None else min(
            book.venue_ts, book.received_at
        )
        age = Decimal(str((now - origin).total_seconds()))
        if age > BOOK_MAX_AGE_SECONDS:
            findings.append("BOOK_STALE")

        best_ask, best_bid = book.asks[0].price, book.bids[0].price
        mid = (best_ask + best_bid) / 2
        spread = (best_ask - best_bid) / mid
        if spread > SPREAD_MAX:
            findings.append("SPREAD_TOO_WIDE")

        consumed = book.asks if side == OrderSide.BUY else book.bids
        best = consumed[0].price
        if side == OrderSide.BUY:
            in_band = [lv for lv in consumed if lv.price <= best * (1 + DEPTH_BAND)]
        else:
            in_band = [lv for lv in consumed if lv.price >= best * (1 - DEPTH_BAND)]
        depth = sum((lv.price * lv.qty for lv in in_band), Decimal("0"))
        if depth < DEPTH_MULTIPLE_MIN * order_notional_idr:
            findings.append("DEPTH_TOO_LOW")

        impact = _impact(consumed, order_notional_idr)
        if impact is None or impact > IMPACT_CEILING:
            findings.append("IMPACT_TOO_HIGH")

    metrics = {
        "spread": spread,
        "depth_idr": depth,
        "impact": impact,
        "book_age_seconds": age,
    }
    if risk_reducing:
        return LiquidityDecision(eligible=True, advisories=tuple(findings), **metrics)
    return LiquidityDecision(eligible=not findings, reasons=tuple(findings), **metrics)
