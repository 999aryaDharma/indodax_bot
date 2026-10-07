"""J6-7 pair liquidity gate (Risk Policy v1.2, owner amendment 2026-10-07).

Depth is counted on the consumed side (BUY -> asks, SELL -> bids) within
best price +/- 0.20%, in IDR notional, and must be >= 5x the order notional.
Spread <= 0.25%, impact <= 0.20%. Book age uses the OLDER of venue and
local-receive timestamps (<= 10 s); bars <= 120 s. Risk-reducing exits are
never blocked by these entry-only rules.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from decimal import Decimal

import pytest

from indodax_lab.backtest.costs import OrderSide
from indodax_lab.risk.liquidity_gate import (
    BAR_MAX_AGE_SECONDS,
    BOOK_MAX_AGE_SECONDS,
    DEPTH_BAND,
    DEPTH_MULTIPLE_MIN,
    IMPACT_CEILING,
    SPREAD_MAX,
    BookLevel,
    OrderBookSnapshot,
    evaluate_liquidity,
)

NOW = datetime(2026, 10, 7, 12, 0, 0, tzinfo=UTC)
D = Decimal


def _book(
    *,
    asks: list[tuple[str, str]] | None = None,
    bids: list[tuple[str, str]] | None = None,
    venue_ts: datetime | None = NOW,
    received_at: datetime = NOW,
) -> OrderBookSnapshot:
    asks = asks if asks is not None else [("100000", "10")]
    bids = bids if bids is not None else [("99900", "10")]
    return OrderBookSnapshot(
        pair="btc_idr",
        asks=tuple(BookLevel(price=D(p), qty=D(q)) for p, q in asks),
        bids=tuple(BookLevel(price=D(p), qty=D(q)) for p, q in bids),
        venue_ts=venue_ts,
        received_at=received_at,
    )


def _eval(book: OrderBookSnapshot | None, **kw: object):
    params: dict[str, object] = {
        "side": OrderSide.BUY,
        "order_notional_idr": D("100000"),
        "risk_reducing": False,
        "bar_available_at": NOW,
        "now": NOW,
    }
    params.update(kw)
    return evaluate_liquidity(book, **params)  # type: ignore[arg-type]


def test_policy_values_match_v1_2() -> None:
    assert SPREAD_MAX == D("0.0025")
    assert IMPACT_CEILING == D("0.0020")
    assert DEPTH_BAND == D("0.0020")
    assert DEPTH_MULTIPLE_MIN == D("5")
    assert BOOK_MAX_AGE_SECONDS == 10
    assert BAR_MAX_AGE_SECONDS == 120


def test_deep_tight_fresh_book_is_eligible() -> None:
    decision = _eval(_book())
    assert decision.eligible is True
    assert decision.reasons == ()
    assert decision.depth_idr == D("1000000")


def test_depth_counts_only_consumed_side_within_band() -> None:
    # Asks: 3 IDR-notional chunks inside +0.20% band, one far outside.
    asks = [("100000", "2"), ("100200", "2"), ("100201", "100")]
    decision = _eval(_book(asks=asks, bids=[("99900", "1000")]), order_notional_idr=D("90000"))
    assert decision.depth_idr == D("400400")  # 200000 + 200400, 100201 excluded
    assert "DEPTH_TOO_LOW" in decision.reasons  # 400400 < 5 x 90000
    # Huge bids never rescue a thin ask side for a BUY.
    sell = _eval(
        _book(asks=asks, bids=[("99900", "1000")]),
        side=OrderSide.SELL,
        order_notional_idr=D("90000"),
    )
    assert "DEPTH_TOO_LOW" not in sell.reasons


def test_wide_spread_blocks_entry() -> None:
    decision = _eval(_book(bids=[("99700", "10")]))  # 0.30% of mid
    assert decision.eligible is False
    assert "SPREAD_TOO_WIDE" in decision.reasons


def test_impact_above_ceiling_blocks_entry() -> None:
    # 10k IDR at best, remaining 90k at +0.50% -> VWAP impact ~0.45%.
    asks = [("100000", "0.1"), ("100500", "100")]
    decision = _eval(_book(asks=asks), order_notional_idr=D("100000"))
    assert "IMPACT_TOO_HIGH" in decision.reasons


def test_book_age_uses_older_timestamp() -> None:
    stale_venue = _book(venue_ts=NOW - timedelta(seconds=11), received_at=NOW)
    assert "BOOK_STALE" in _eval(stale_venue).reasons
    stale_local = _book(venue_ts=NOW, received_at=NOW - timedelta(seconds=11))
    assert "BOOK_STALE" in _eval(stale_local).reasons
    no_venue_ts = _book(venue_ts=None, received_at=NOW - timedelta(seconds=10))
    assert "BOOK_STALE" not in _eval(no_venue_ts).reasons


def test_stale_bar_blocks_entry() -> None:
    decision = _eval(_book(), bar_available_at=NOW - timedelta(seconds=121))
    assert "BAR_STALE" in decision.reasons
    assert _eval(_book(), bar_available_at=None).eligible is False


@pytest.mark.parametrize("book", [None, "empty"])
def test_missing_book_is_unavailable_not_zero(book: object) -> None:
    snapshot = None if book is None else _book(asks=[], bids=[])
    decision = _eval(snapshot)
    assert decision.eligible is False
    assert "BOOK_UNAVAILABLE" in decision.reasons
    assert decision.depth_idr is None


def test_risk_reducing_exit_never_blocked() -> None:
    decision = _eval(
        None,
        side=OrderSide.SELL,
        risk_reducing=True,
        bar_available_at=NOW - timedelta(hours=1),
    )
    assert decision.eligible is True
    assert "BOOK_UNAVAILABLE" in decision.advisories
    assert decision.reasons == ()
