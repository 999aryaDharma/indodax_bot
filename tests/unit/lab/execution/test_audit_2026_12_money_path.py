"""Audit 2026-12-10 money-path fixes at unit level (C1, C2, C3, I2, backtest stop gap fill)."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

from indodax_lab.backtest.costs import OrderSide
from indodax_lab.backtest.events import MarketBar
from indodax_lab.backtest.ledger import ResearchLedger
from indodax_lab.execution import indodax_trading as trading
from indodax_lab.execution.entry_ttl import check_entry_price_drift
from indodax_lab.execution.fill_ingestion import FillIngestionStatus, VenueFillIngester
from indodax_lab.execution.indodax_trading import IndodaxTradingVenue, VenueOrderNotFoundError
from indodax_lab.execution.oms import OmsOrderState, OmsStateMachine, OmsStore
from indodax_lab.execution.order_router import OrderRouter, UnresolvedOrderStateError
from indodax_lab.execution.reconciliation_coordinator import DurableReconciliationCoordinator
from indodax_lab.execution.reconciliation_store import ReconciliationCursorStore
from indodax_lab.execution.venue import TradingVenue
from indodax_lab.runtime.exits import ExitState, advance_exit_state, exit_decisions, open_position
from indodax_lab.runtimes.production.baseline import BotScopedClient
from tests.unit.lab.execution.test_fill_ingestion import FakeClient, FakeService, make_venue_fill

NOW = datetime(2026, 9, 21, 10, 0, tzinfo=UTC)
PRICE = Decimal("1000000000")


def _bar(close_time: datetime, *, open_: Decimal = PRICE, high: Decimal = PRICE,
         low: Decimal = PRICE, close: Decimal = PRICE) -> MarketBar:
    return MarketBar(
        pair="btc_idr", open_time=close_time - timedelta(hours=1), close_time=close_time,
        open=open_, high=high, low=low, close=close, base_volume=Decimal("1"),
        quote_volume=close,
    )


def _held(opened_at: datetime | None = None) -> ExitState:
    return open_position(
        ExitState(), pair="btc_idr", strategy_id="C02", entry_price=PRICE,
        entry_atr=Decimal("1000000"), stop_loss=PRICE * Decimal("0.99"), qty=Decimal("0.01"),
        opened_at=opened_at,
    )


# -- C1 ------------------------------------------------------------------------------------------


def test_bars_older_than_the_last_seen_or_the_fill_never_advance_the_stop() -> None:
    state = _held(opened_at=NOW)
    replay = _bar(NOW - timedelta(hours=3), high=PRICE * Decimal("1.05"))
    assert advance_exit_state(state, replay) == state
    seen = advance_exit_state(state, _bar(NOW + timedelta(hours=1)))
    assert seen.positions[0].bars_held == 1
    assert advance_exit_state(seen, _bar(NOW, high=PRICE * Decimal("1.05"))) == seen


# -- backtest stop fill --------------------------------------------------------------------------


def test_a_bar_that_gaps_through_the_stop_fills_at_its_open() -> None:
    state = _held()
    stop = PRICE * Decimal("0.99")
    gap = _bar(NOW, open_=PRICE * Decimal("0.95"), high=PRICE * Decimal("0.97"),
               low=PRICE * Decimal("0.94"), close=PRICE * Decimal("0.96"))
    [decision] = exit_decisions(state, gap)
    assert decision.price == PRICE * Decimal("0.95")
    touch = _bar(NOW, low=PRICE * Decimal("0.98"), close=PRICE)
    assert exit_decisions(state, touch)[0].price == stop


def test_an_entry_whose_ask_is_at_or_below_its_stop_is_refused() -> None:
    with pytest.raises(ValueError, match="ENTRY_ASK_AT_OR_BELOW_STOP"):
        check_entry_price_drift(PRICE, PRICE * Decimal("0.98"), PRICE * Decimal("0.99"))
    check_entry_price_drift(PRICE, PRICE * Decimal("0.995"), PRICE * Decimal("0.99"))


# -- C2 ------------------------------------------------------------------------------------------


def _unknown(store: OmsStore, at: datetime = NOW):
    order = OmsStateMachine.create(
        internal_order_id="o1", client_order_id="c1", pair="btc_idr", side=OrderSide.BUY,
        desired_qty=Decimal("0.05"), limit_price=PRICE, created_at=at,
    )
    store.create_order(order, event_id="init")
    sub = OmsStateMachine.transition(order, OmsOrderState.SUBMITTING, at=at)
    store.apply_transition(order, sub, event_id="sub")
    unknown = OmsStateMachine.transition(sub, OmsOrderState.UNKNOWN, at=at, reason="TIMEOUT")
    store.apply_transition(sub, unknown, event_id="unk")
    return unknown


def test_not_found_is_inconclusive_until_the_payload_is_verified(tmp_path) -> None:
    """Review: automatic not-found -> REJECTED stays off by default (J4 unproven)."""
    venue = MagicMock(spec=TradingVenue)
    venue.get_order_by_client_order_id.side_effect = VenueOrderNotFoundError("nf")
    store = OmsStore(tmp_path / "oms.db")
    router = OrderRouter(oms_store=store, venue=venue)
    order = _unknown(store)
    for minutes in (2, 4, 6):
        assert router.resolve_unknown_order(order, now=NOW + timedelta(minutes=minutes)).state \
            == OmsOrderState.UNKNOWN


def test_an_order_the_venue_says_does_not_exist_is_rejected_after_the_grace(tmp_path) -> None:
    venue = MagicMock(spec=TradingVenue)
    venue.get_order_by_client_order_id.side_effect = VenueOrderNotFoundError("nf")
    store = OmsStore(tmp_path / "oms.db")
    router = OrderRouter(oms_store=store, venue=venue, auto_reject_not_found=True)
    order = _unknown(store)
    assert router.resolve_unknown_order(order, now=NOW + timedelta(seconds=90)).state \
        == OmsOrderState.UNKNOWN  # first answer: still within grace
    order = store.load_order("o1")
    assert router.resolve_unknown_order(order, now=NOW + timedelta(seconds=30)).state \
        == OmsOrderState.UNKNOWN  # second answer, but too soon
    resolved = router.resolve_unknown_order(order, now=NOW + timedelta(seconds=120))
    assert resolved.state == OmsOrderState.REJECTED
    assert resolved.last_reason == "VENUE_ORDER_NOT_FOUND"


def test_a_transport_failure_never_counts_as_not_found(tmp_path) -> None:
    venue = MagicMock(spec=TradingVenue)
    venue.get_order_by_client_order_id.return_value = None
    store = OmsStore(tmp_path / "oms.db")
    router = OrderRouter(oms_store=store, venue=venue)
    order = _unknown(store)
    for minutes in (2, 4, 6):
        assert router.resolve_unknown_order(order, now=NOW + timedelta(minutes=minutes)).state \
            == OmsOrderState.UNKNOWN


def test_the_venue_order_id_is_kept_before_fill_history_is_required(tmp_path) -> None:
    venue = MagicMock(spec=TradingVenue)
    venue.get_order_by_client_order_id.return_value = SimpleNamespace(
        order_id="v-77", status="filled", executed_qty=Decimal("0.05"))
    store = OmsStore(tmp_path / "oms.db")
    router = OrderRouter(oms_store=store, venue=venue)
    with pytest.raises(UnresolvedOrderStateError, match="FILL_HISTORY_REQUIRED"):
        router.resolve_unknown_order(_unknown(store), now=NOW)
    kept = store.load_order("o1")
    assert kept.state == OmsOrderState.UNKNOWN and kept.venue_order_id == "v-77"
    assert store.find_order_by_venue_id("v-77") is not None


def test_bot_scoped_fills_include_the_bots_client_order_ids() -> None:
    mine = make_venue_fill(fill_id="a", order_id="unknown-venue-id", client_order_id="c1")
    owner = make_venue_fill(fill_id="b", order_id="owner-order", client_order_id="owner")
    inner = SimpleNamespace(get_trade_fills=lambda pair, **kw: (mine, owner))
    client = BotScopedClient(inner, lambda: {}, lambda _vid: False, lambda cid: cid == "c1")
    assert client.get_trade_fills("btc_idr") == (mine,)


def test_the_trading_venue_tells_not_found_from_no_answer(monkeypatch) -> None:
    def session(payload):  # noqa: ANN001
        response = SimpleNamespace(status_code=200, json=lambda: payload)
        return SimpleNamespace(post=lambda *a, **k: response)

    venue = IndodaxTradingVenue("k", "s", http_session=session(
        {"success": 0, "error": "Order not found"}))
    assert venue.get_order_by_client_order_id("btc_idr", "c1") is None  # nothing confirmed yet
    monkeypatch.setattr(trading, "CONFIRMED_ORDER_NOT_FOUND_ERRORS", frozenset({"order not found"}))
    with pytest.raises(VenueOrderNotFoundError):
        venue.get_order_by_client_order_id("btc_idr", "c1")
    expired = IndodaxTradingVenue("k", "s", http_session=session(
        {"success": 0, "error": "Invalid credentials. API not found or session has expired."}))
    assert expired.get_order_by_client_order_id("btc_idr", "c1") is None
    busy = IndodaxTradingVenue("k", "s", http_session=session(
        {"success": 0, "error": "Too many requests"}))
    assert busy.get_order_by_client_order_id("btc_idr", "c1") is None


# -- C3 / I2 -------------------------------------------------------------------------------------


def test_a_bad_fill_is_quarantined_and_other_orders_keep_ingesting(tmp_path) -> None:
    ledger = ResearchLedger(initial_cash=Decimal("150000000"), init_timestamp=NOW)
    ingester = VenueFillIngester(ledger=ledger, oms_store=OmsStore(tmp_path / "oms.db"))
    bad = make_venue_fill(fill_id="bad", order_id="o-bad", commission_asset="btc")
    later = make_venue_fill(fill_id="bad2", order_id="o-bad", timestamp=NOW + timedelta(1))
    good = make_venue_fill(fill_id="good", order_id="o-good", client_order_id="c2",
                           timestamp=NOW + timedelta(seconds=1))
    results = {r.fill_id: r for r in ingester.ingest_fills([bad, good, later])}
    assert results["bad"].status == FillIngestionStatus.REJECTED
    assert "NON_QUOTE_COMMISSION" in results["bad"].error
    assert results["bad2"].error == "ORDER_HAS_QUARANTINED_FILL"
    assert results["good"].status == FillIngestionStatus.INGESTED
    assert ledger.to_dict()["processed_fill_ids"] == ["good"]


def _coordinator(tmp_path: Path, fills, balances, start: datetime):
    store = ReconciliationCursorStore(tmp_path / "cursor.sqlite3")
    store.initialize(scope_id="s", start_ms=int(start.timestamp() * 1000), at=start)
    ledger = ResearchLedger(initial_cash=Decimal("150000000"), init_timestamp=start)
    coordinator = DurableReconciliationCoordinator(
        service=FakeService(FakeClient(fills=fills, balances=balances)), cursor_store=store,
        scope_id="s", fill_ingester=VenueFillIngester(ledger=ledger),
    )
    return coordinator, ledger, store


def test_ingestion_moves_the_cursor_even_while_reconciliation_is_red(tmp_path) -> None:
    """I2: after 7 red days the fill window outgrew Indodax's history and fills were lost."""
    start = NOW - timedelta(days=1)
    coordinator, ledger, store = _coordinator(tmp_path, [], {"idr": Decimal("1")}, start)
    result = coordinator.run(ledger=ledger, tracked_pairs=("btc_idr",),
                             expected_open_order_ids=frozenset(), evaluation_time=NOW,
                             auto_ingest_fills=True)
    assert not result.report.healthy
    assert store.load("s").next_start_ms == int(NOW.timestamp() * 1000) - 5000


def test_a_quarantined_fill_holds_the_cursor_and_is_named(tmp_path) -> None:
    start = NOW - timedelta(hours=1)
    bad = make_venue_fill(fill_id="bad", commission_asset="btc", timestamp=NOW - timedelta(
        minutes=30))
    coordinator, ledger, store = _coordinator(
        tmp_path, [bad], {"idr": Decimal("150000000")}, start)
    result = coordinator.run(ledger=ledger, tracked_pairs=("btc_idr",),
                             expected_open_order_ids=frozenset(), evaluation_time=NOW,
                             auto_ingest_fills=True)
    assert "FILL_QUARANTINED" in [issue.code for issue in result.report.issues]
    assert store.load("s").next_start_ms <= int(bad.timestamp.timestamp() * 1000)


def test_a_fill_rejected_without_raising_still_holds_its_orders_later_fills(tmp_path) -> None:
    ledger = ResearchLedger(initial_cash=Decimal("150000000"), init_timestamp=NOW)
    ingester = VenueFillIngester(ledger=ledger, oms_store=OmsStore(tmp_path / "oms.db"),
                                 fail_closed=False)
    bad = make_venue_fill(fill_id="bad", order_id="o-bad", commission_asset="btc")
    later = make_venue_fill(fill_id="bad2", order_id="o-bad", timestamp=NOW + timedelta(1))
    results = {r.fill_id: r for r in ingester.ingest_fills([bad, later])}
    assert results["bad2"].error == "ORDER_HAS_QUARANTINED_FILL"


def test_a_full_raw_page_holds_the_cursor_at_its_newest_fill(tmp_path) -> None:
    """Review: a saturated page (owner fills count too) must never let the cursor skip fills."""
    start = NOW - timedelta(hours=1)
    page = [make_venue_fill(fill_id=f"o{k}", order_id=f"owner{k}", client_order_id=None,
                            timestamp=start + timedelta(minutes=k)) for k in range(10)]
    inner = FakeClient(fills=page, balances={"idr": Decimal("150000000")})
    client = BotScopedClient(inner, lambda: {}, lambda _vid: False)
    store = ReconciliationCursorStore(tmp_path / "cursor.sqlite3")
    store.initialize(scope_id="s", start_ms=int(start.timestamp() * 1000), at=start)
    ledger = ResearchLedger(initial_cash=Decimal("150000000"), init_timestamp=start)
    coordinator = DurableReconciliationCoordinator(
        service=FakeService(client), cursor_store=store, scope_id="s",
        fill_ingester=VenueFillIngester(ledger=ledger),
    )
    result = coordinator.run(ledger=ledger, tracked_pairs=("btc_idr",),
                             expected_open_order_ids=frozenset(), evaluation_time=NOW,
                             history_limit=10, auto_ingest_fills=True)
    assert "FILL_WINDOW_SATURATED" in [issue.code for issue in result.report.issues]
    assert not result.report.healthy
    newest_ms = int(page[-1].timestamp.timestamp() * 1000)
    assert store.load("s").next_start_ms == newest_ms - 5000
