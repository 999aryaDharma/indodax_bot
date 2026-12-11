"""Live vs replayed shadow fills are told apart by the bar's market close time, not the order's
creation time (audit C1, 2026-12-10): the feed stamps a replayed bar with its fetch time, so a
warmup BUY on a days-old bar used to fill at today's order book."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from decimal import Decimal

from indodax_lab.backtest.costs import OrderSide
from indodax_lab.execution.oms import OmsOrder
from indodax_lab.execution.simulator_venue import LIVE_BAR_AGE, SimulatorVenueAdapter
from indodax_lab.risk.liquidity_gate import BookLevel, OrderBookSnapshot

NOW = datetime(2026, 12, 9, 10, 3, tzinfo=UTC)
BOOK = OrderBookSnapshot(
    pair="btc_idr",
    asks=(BookLevel(price=Decimal("865937000"), qty=Decimal("1")),),
    bids=(BookLevel(price=Decimal("865000000"), qty=Decimal("1")),),
    venue_ts=None,
    received_at=NOW,
)


def _order(created_at: datetime) -> OmsOrder:
    return OmsOrder(
        internal_order_id="ord_x",
        client_order_id="cl_x",
        pair="btc_idr",
        side=OrderSide.BUY,
        desired_qty=Decimal("0.0001"),
        limit_price=Decimal("1122142000"),
        created_at=created_at,
        updated_at=created_at,
    )


def _venue() -> SimulatorVenueAdapter:
    return SimulatorVenueAdapter(clock=lambda: NOW, book=lambda pair: BOOK)


def test_an_old_replayed_bar_fills_at_its_limit_even_when_fetched_just_now() -> None:
    venue = _venue()
    venue.at_bar(datetime(2026, 12, 1, 16, tzinfo=UTC))  # the warmup bar of the audit
    # The kernel stamps the order with event_time = max(close_time, available_at) = fetch time.
    receipt = venue.submit_order(_order(created_at=NOW))
    assert receipt.price == Decimal("1122142000")


def test_a_fresh_bar_still_walks_the_live_book() -> None:
    venue = _venue()
    venue.at_bar(NOW - timedelta(minutes=3))
    assert venue.submit_order(_order(created_at=NOW)).price == Decimal("865937000")


def test_a_bar_older_than_the_live_age_is_history() -> None:
    venue = _venue()
    venue.at_bar(NOW - LIVE_BAR_AGE - timedelta(seconds=1))
    assert venue.submit_order(_order(created_at=NOW)).price == Decimal("1122142000")
    assert LIVE_BAR_AGE <= timedelta(minutes=15)  # about one poll, never hours


def test_without_a_known_bar_the_fill_is_never_priced_live() -> None:
    assert _venue().submit_order(_order(created_at=NOW)).price == Decimal("1122142000")
