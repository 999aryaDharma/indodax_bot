"""Historical replay honours ``execution_timing: next_bar_open`` (GAP I3, audit 2026-12-10)."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from decimal import Decimal

import pytest

from indodax_lab.backtest.costs import OrderSide
from indodax_lab.backtest.events import MarketBar
from indodax_lab.evaluation.replay_venue import NextBarOpenVenue
from indodax_lab.execution.oms import OmsOrder
from indodax_lab.execution.venue import VenueRejectError

T0 = datetime(2026, 1, 1, tzinfo=UTC)


def _bar(hour: int, open_: str, close: str) -> MarketBar:
    o, c = Decimal(open_), Decimal(close)
    return MarketBar(
        pair="btc_idr", open_time=T0 + timedelta(hours=hour),
        close_time=T0 + timedelta(hours=hour + 1), open=o, high=max(o, c) + 1,
        low=min(o, c) - 1, close=c, base_volume=Decimal("1"), quote_volume=Decimal("0"),
    )


def _order(side: OrderSide, limit: str = "100") -> OmsOrder:
    return OmsOrder(
        internal_order_id="o1", client_order_id=f"c-{side}", pair="btc_idr", side=side,
        order_type="limit", desired_qty=Decimal("0.5"), limit_price=Decimal(limit),
        created_at=T0 + timedelta(hours=1), updated_at=T0 + timedelta(hours=1),
    )


def test_fills_at_next_bar_open_not_signal_close() -> None:
    venue = NextBarOpenVenue()
    venue.arm(_bar(0, "100", "100"), _bar(1, "107", "110"))
    receipt = venue.submit_order(_order(OrderSide.BUY))
    assert receipt.price == Decimal("107")
    assert venue.execution_evidence()["slippage"].startswith("NOT_MODELLED")


def test_no_next_bar_means_no_fill() -> None:
    venue = NextBarOpenVenue()
    venue.arm(_bar(0, "100", "100"), None)
    with pytest.raises(VenueRejectError, match="NO_NEXT_BAR_OPEN"):
        venue.submit_order(_order(OrderSide.BUY))


def test_a_hole_after_the_signal_bar_means_no_fill() -> None:
    venue = NextBarOpenVenue()
    venue.arm(_bar(0, "100", "100"), _bar(3, "90", "90"))  # bars 1-2 missing
    with pytest.raises(VenueRejectError, match="NO_NEXT_BAR_OPEN"):
        venue.submit_order(_order(OrderSide.SELL))


def test_known_slippage_is_adverse_on_both_sides() -> None:
    venue = NextBarOpenVenue(slippage_rate=Decimal("0.001"))
    venue.arm(_bar(0, "100", "100"), _bar(1, "200", "200"))
    assert venue.submit_order(_order(OrderSide.BUY)).price == Decimal("200.200")
    assert venue.submit_order(_order(OrderSide.SELL)).price == Decimal("199.800")
    assert venue.execution_evidence()["slippage"] == "0.001"


def test_next_bar_of_another_pair_means_no_fill() -> None:
    venue = NextBarOpenVenue()
    other = _bar(1, "107", "110").model_copy(update={"pair": "eth_idr"})
    venue.arm(_bar(0, "100", "100"), other)
    with pytest.raises(VenueRejectError, match="NO_NEXT_BAR_OPEN"):
        venue.submit_order(_order(OrderSide.BUY))
    assert venue.execution_evidence()["sizing"].startswith("LIMITATION:SIZED_AT_SIGNAL_CLOSE")


def test_a_stop_exit_through_the_kernel_fills_at_the_next_open(tmp_path) -> None:
    from indodax_lab.contracts.decision import SignalIntent
    from indodax_lab.execution.state_store import ExecutionStateStore
    from indodax_lab.runtime.candidate import CanonicalMarketEvent
    from indodax_lab.runtime.exits import exit_decisions
    from indodax_lab.runtime.kernel import RuntimeKernel
    from indodax_lab.runtime.research_risk import research_risk_stage

    cash = Decimal("500000")

    def bar(seq: int, open_: str, close: str, low: str | None = None) -> MarketBar:
        o, c = Decimal(open_), Decimal(close)
        return MarketBar(
            pair="eth_idr", open_time=T0 + timedelta(hours=seq - 1),
            close_time=T0 + timedelta(hours=seq), open=o, high=max(o, c) + 50,
            low=Decimal(low) if low else min(o, c) - 50, close=c,
            base_volume=Decimal("1"), quote_volume=c,
        )

    class Candidate:  # buys on bar 20 (stop 200 below close); exits come from the exit state
        plan_digest, candidate_digest = "p" * 64, None

        def evaluate(self, event, state):
            b = event.observation
            out = [SignalIntent(intent_id=f"exit-{event.sequence}", decision_ts=event.event_time,
                                pair=d.pair, side=OrderSide.SELL, desired_qty=d.qty,
                                limit_price=d.price, strategy_id=d.strategy_id)
                   for d in exit_decisions(state.exit_state, b)]
            if event.sequence == 20:
                out.append(SignalIntent(intent_id="buy-20", decision_ts=event.event_time,
                                        pair=b.pair, side=OrderSide.BUY,
                                        desired_qty=Decimal("100"), limit_price=b.close,
                                        stop_loss=b.close - 200, strategy_id="c02"))
            return tuple(out)

    bars = [bar(s, "10000", "10000") for s in range(1, 21)]
    bars += [bar(21, "10000", "9750", low="9700"), bar(22, "9600", "9600")]
    events = [CanonicalMarketEvent(event_id=f"feed:{i}", feed_id="feed",
                                   sequence=i + 1, pair="eth_idr", event_time=b.close_time,
                                   available_at=b.close_time, observation=b)
              for i, b in enumerate(bars)]
    store = ExecutionStateStore(tmp_path / "ns.db", namespace="ns", initial_cash=cash)
    venue = NextBarOpenVenue(clock=lambda: T0)
    kernel = RuntimeKernel(candidate_runtime=Candidate(), store=store, venue=venue,
                           venue_name="simulator", risk_stage=research_risk_stage(cash),
                           keep_positions=True)
    for i, event in enumerate(events):
        venue.arm(bars[i], bars[i + 1] if i + 1 < len(bars) else None)
        kernel.process(event)
    snap = store.restore()
    assert sorted(o["side"] for o in snap.orders.values()) == ["buy", "sell"]
    assert snap.positions["eth_idr"]["base_qty"] == 0
    # Bought 12.5 at bar 21's open (10000); the stop hit on bar 21 sells at bar 22's open (9600),
    # not at min(close, stop) = 9750 of the signal bar.
    assert snap.cash == cash - Decimal("125000") + Decimal("12.5") * Decimal("9600")
