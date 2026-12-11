"""Historical replay venue that honours ``execution_timing: next_bar_open`` (GAP I3).

Every strategy spec declares ``signal_timing: bar_close`` and ``execution_timing: next_bar_open``
(``strategies/base.py`` default; all ``configs/strategies/*.yaml``). The plain simulator fills at
the order's limit price, which strategies set to the signal bar's close: a fill one bar earlier
than the spec allows, at a price nobody could trade. This venue fills at the NEXT bar's open:

- the replay harness arms it with the decision bar and the bar after it before each event;
- no next bar, or a hole between the two (data missing), means no fill (``VenueRejectError``),
  never the decision close;
- the cost schedule carries no spread/slippage, so none is invented: the evidence names the
  limitation (``NOT_MODELLED``) unless a rate is injected, which is applied adversely.

The fill is stamped at the decision bar's market time (the kernel's clock); only its price moves.
"""

from __future__ import annotations

from datetime import timedelta
from decimal import Decimal
from typing import Any

from indodax_lab.backtest.costs import OrderSide
from indodax_lab.execution.oms import OmsOrder
from indodax_lab.execution.simulator_venue import SimulatorVenueAdapter
from indodax_lab.execution.venue import VenueRejectError

FILL_TIMING = "next_bar_open"
SLIPPAGE_NOT_MODELLED = "NOT_MODELLED:COST_SCHEDULE_HAS_NO_SPREAD_OR_SLIPPAGE"
# Risk sizes the order at the signal close; a gap to the next open can breach the per-trade risk
# cap or the minimum notional. Named, not corrected (backlog).
SIZED_AT_SIGNAL_CLOSE = (
    "LIMITATION:SIZED_AT_SIGNAL_CLOSE_FILLED_AT_NEXT_OPEN:"
    "RISK_CAP_AND_MIN_NOTIONAL_MAY_BE_BREACHED_ON_GAPS"
)
# Bars carry close_time == next open_time; allow clock jitter, never a missing bar.
_CONTIGUITY_TOLERANCE = timedelta(seconds=1)


class NextBarOpenVenue(SimulatorVenueAdapter):
    """Simulator whose fill price is the next bar's open (adverse slippage when known)."""

    def __init__(self, *, slippage_rate: Decimal | None = None, **kwargs: Any) -> None:
        super().__init__(**kwargs)
        if slippage_rate is not None and not (Decimal("0") <= slippage_rate < Decimal("1")):
            raise ValueError("SLIPPAGE_RATE_OUT_OF_RANGE")
        self._slippage = slippage_rate
        self._decision_bar: Any = None
        self._next_bar: Any = None

    def arm(self, decision_bar: Any, next_bar: Any) -> None:
        """Set the bar being decided on and the bar after it (``None`` at the end of data)."""
        self._decision_bar, self._next_bar = decision_bar, next_bar

    def execution_evidence(self) -> dict[str, str]:
        return {
            "fill_timing": FILL_TIMING,
            "slippage": SLIPPAGE_NOT_MODELLED if self._slippage is None else str(self._slippage),
            "sizing": SIZED_AT_SIGNAL_CLOSE,
        }

    # The parent's price hook (book price for live orders); here it is the next bar's open.
    def _live_price(self, order: OmsOrder) -> Decimal | None:
        bar, nxt = self._decision_bar, self._next_bar
        if (
            bar is None
            or nxt is None
            or nxt.pair != order.pair
            or abs(nxt.open_time - bar.close_time) > _CONTIGUITY_TOLERANCE
        ):
            raise VenueRejectError("NO_NEXT_BAR_OPEN: no contiguous bar after the signal bar")
        if self._slippage is None:
            return nxt.open
        sign = 1 if order.side == OrderSide.BUY else -1
        return nxt.open * (1 + sign * self._slippage)


__all__ = ["FILL_TIMING", "SLIPPAGE_NOT_MODELLED", "NextBarOpenVenue"]
