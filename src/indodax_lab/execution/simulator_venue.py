"""Simulated execution venue adapter for research runtimes (RP-04).

``SimulatorVenueAdapter`` implements the shared ``TradingVenue`` order
semantics with an injected fill model and clock. It returns normalized domain
fills and never mutates cash or ledger state directly.
"""

from __future__ import annotations

from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict

from indodax_lab.backtest.costs import OrderSide
from indodax_lab.execution.indodax_readonly import VenueOrder
from indodax_lab.execution.oms import OmsOrder
from indodax_lab.execution.venue import (
    TradingVenue,
    UncertainVenueSubmissionError,
    VenueRejectError,
)


class SimulatedOutcome(BaseModel):
    """Deterministic fill-model outcome for one submission (RP-04-AC3)."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    kind: Literal["ACK", "PARTIAL", "REJECT", "UNCERTAIN"] = "ACK"
    fill_qty: Decimal = Decimal("0")
    fill_price: Decimal | None = None
    reject_reason: str = "SIMULATED_REJECT"


ClockFn = Callable[[], datetime]
"""Injected clock port; research tests supply a fake clock."""

#: A bar that closed this recently is live: the book now is the book its real twin would meet.
#: About one feed poll plus processing; an older bar (warmup, catch-up after an outage) is history
#: and fills at its limit (bar) price. Judged by the bar's close time, never the order's creation
#: time, which the feed stamps with the fetch time (audit C1, 2026-12-10).
LIVE_BAR_AGE = timedelta(minutes=10)


def taker_price(book: Any, side: OrderSide, qty: Decimal) -> Decimal:
    """Average price of a taker order of ``qty`` walking the book; past the book, its last level."""
    levels = book.asks if side == OrderSide.BUY else book.bids
    left, cost = qty, Decimal("0")
    for level in levels:
        take = min(left, level.qty)
        cost += take * level.price
        left -= take
        if left <= 0:
            break
    cost += left * levels[-1].price
    return cost / qty


class SimulatorVenueAdapter(TradingVenue):
    """Research simulator venue: injected fill model, normalized domain fills.

    - ``ACK``: full immediate fill at the order limit price.
    - ``PARTIAL``: partial fill of ``fill_qty`` at ``fill_price`` (or limit).
    - ``REJECT``: raises ``VenueRejectError`` (shared OMS REJECTED path).
    - ``UNCERTAIN``: raises ``UncertainVenueSubmissionError`` (shared OMS
      UNKNOWN path; the caller must reconcile, never blindly resend).
    """

    def __init__(
        self,
        outcome: SimulatedOutcome | None = None,
        *,
        clock: ClockFn | None = None,
        book: Callable[[str], Any] | None = None,
    ) -> None:
        self._outcome = outcome or SimulatedOutcome()
        # Public order book: a live fill pays the spread and depth instead of the bar price.
        self._book = book
        self._clock = clock or (lambda: datetime.now(UTC))
        self._receipts: dict[str, VenueOrder] = {}
        self._bar_close: datetime | None = None

    def at_bar(self, close_time: datetime | None) -> None:
        """The market close time of the bar whose decisions are submitted next."""
        self._bar_close = close_time

    def submit_order(self, order: OmsOrder) -> VenueOrder:
        """Submit through the injected fill model, returning a normalized fill."""
        outcome = self._outcome
        if outcome.kind == "REJECT":
            raise VenueRejectError(f"SIMULATED_REJECT:{outcome.reject_reason}")
        if outcome.kind == "UNCERTAIN":
            raise UncertainVenueSubmissionError(
                "SIMULATED_UNCERTAIN: submission outcome unknown; reconcile by "
                "client_order_id, never blindly resend"
            )
        if order.limit_price is None or order.limit_price <= 0:
            raise ValueError("SIMULATED_LIMIT_PRICE_REQUIRED: positive limit_price")
        price = outcome.fill_price or self._live_price(order) or order.limit_price
        if outcome.kind == "PARTIAL":
            if outcome.fill_qty <= 0 or outcome.fill_qty >= order.desired_qty:
                raise ValueError(
                    "SIMULATED_PARTIAL_QTY_INVALID: fill_qty must be within "
                    "(0, desired_qty)"
                )
            executed = outcome.fill_qty
        else:
            executed = order.desired_qty
        now = self._clock()
        receipt = VenueOrder(
            # From the order, not the counter: a restarted agent's store already holds sim_000001.
            order_id=f"sim_{order.client_order_id}",
            client_order_id=order.client_order_id,
            pair=order.pair,
            side=order.side,
            order_type=order.order_type,
            status="filled" if executed == order.desired_qty else "partial",
            price=price,
            original_qty=order.desired_qty,
            executed_qty=executed,
            remaining_qty=order.desired_qty - executed,
            submitted_at=now,
        )
        self._receipts[receipt.order_id] = receipt
        return receipt

    def _live_price(self, order: OmsOrder) -> Decimal | None:
        bar = self._bar_close
        if self._book is None or bar is None or self._clock() - bar > LIVE_BAR_AGE:
            return None  # a replayed bar (or none known): no book of that moment exists
        try:
            return taker_price(self._book(order.pair), order.side, order.desired_qty)
        except Exception as exc:  # noqa: BLE001 - no book, no fill (as the trader's gate)
            raise VenueRejectError(f"SIMULATED_BOOK_UNAVAILABLE:{exc}") from exc

    def cancel_order(
        self,
        *,
        pair: str,
        venue_order_id: str | None = None,
        client_order_id: str | None = None,
        side: OrderSide | str | None = None,
    ) -> VenueOrder:
        """Simulated cancel: accepted for a known venue order ID, else rejected."""
        raise VenueRejectError("SIMULATED_CANCEL_UNTRACKED: no live order book")

    def get_order(self, pair: str, venue_order_id: str) -> VenueOrder | None:
        """Look up a previously returned simulator receipt (reconcile, no resend)."""
        receipt = self._receipts.get(venue_order_id)
        return receipt if receipt is not None and receipt.pair == pair else None

    def get_order_by_client_order_id(
        self, pair: str, client_order_id: str
    ) -> VenueOrder | None:
        """Look up a previously returned simulator receipt by client ID."""
        for receipt in self._receipts.values():
            if receipt.pair == pair and receipt.client_order_id == client_order_id:
                return receipt
        return None


__all__ = [
    "LIVE_BAR_AGE",
    "ClockFn",
    "SimulatedOutcome",
    "SimulatorVenueAdapter",
]
