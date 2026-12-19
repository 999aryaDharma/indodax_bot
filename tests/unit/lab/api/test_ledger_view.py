from __future__ import annotations

from datetime import UTC, datetime, timedelta
from decimal import Decimal

from indodax_lab.api.services.ledger_view import build_ledger_view
from indodax_lab.backtest.costs import OrderSide
from indodax_lab.backtest.ledger import ResearchLedger
from indodax_lab.backtest.orders import Fill

START = datetime(2026, 12, 1, tzinfo=UTC)


class Book:
    def __init__(self, cash: str = "500000") -> None:
        self.ledger = ResearchLedger(Decimal(cash), init_timestamp=START)
        self.agents: dict[str, str] = {}
        self.count = 0

    def fill(self, side: OrderSide, qty: str, price: str, fee: str, agent: str | None = None,
             pair: str = "eth_idr") -> None:
        self.count += 1
        fill_id = f"f{self.count}"
        self.ledger.process_fill(Fill(
            fill_id=fill_id, order_id=f"o{self.count}", event_id=f"e{self.count}", pair=pair,
            side=side, qty=Decimal(qty), price=Decimal(price), fees=Decimal(fee),
            timestamp=START + timedelta(hours=self.count),
        ))
        if agent is not None:
            self.agents[fill_id] = agent

    def view(self):  # noqa: ANN201
        return build_ledger_view(
            self.ledger, agent_of_fill=self.agents.get, bot_equity=self.ledger.cash,
            now=START + timedelta(days=2),
        )


def test_a_round_trip_over_several_fills_is_one_trade_net_of_every_fee() -> None:
    book = Book()
    book.fill(OrderSide.BUY, "0.001", "20000000", "40", "eth-c02")
    book.fill(OrderSide.BUY, "0.003", "24000000", "160", "eth-c02")
    book.fill(OrderSide.SELL, "0.001", "25000000", "50")
    assert book.view().trades == ()  # still holding: nothing is closed yet
    book.fill(OrderSide.SELL, "0.003", "26000000", "150")

    view = book.view()
    [trade] = view.trades
    assert (trade.pair, trade.strategy_id) == ("eth_idr", "eth-c02")
    assert trade.quantity == Decimal("0.004")
    assert trade.avg_buy_price == Decimal("23000000")
    assert trade.avg_sell_price == Decimal("25750000")
    assert (trade.gross_pnl, trade.fees, trade.net_pnl) == (
        Decimal("11000"), Decimal("400"), Decimal("10600"))
    assert trade.return_fraction == Decimal("0.115217")  # 10600 / 92000
    assert (trade.opened_at, trade.closed_at) == (
        START + timedelta(hours=1), START + timedelta(hours=4))
    assert view.net_pnl == trade.net_pnl == view.cash - view.initial_cash
    assert (view.closed_trades, view.winning_trades) == (1, 1)


def test_each_round_trip_is_separate_and_a_fee_can_turn_a_gain_into_a_loss() -> None:
    book = Book()
    book.fill(OrderSide.BUY, "0.001", "20000000", "50", "a")
    book.fill(OrderSide.SELL, "0.001", "20060000", "50")
    book.fill(OrderSide.BUY, "0.001", "20000000", "50", "b")
    book.fill(OrderSide.SELL, "0.001", "21000000", "50")
    view = book.view()
    assert [(t.strategy_id, t.net_pnl) for t in view.trades] == [
        ("b", Decimal("900")), ("a", Decimal("-40"))]  # newest first
    assert (view.closed_trades, view.winning_trades) == (2, 1)


def test_an_unattributed_fill_keeps_its_trade_with_an_unknown_agent() -> None:
    book = Book()
    book.fill(OrderSide.BUY, "0.001", "20000000", "50")
    book.fill(OrderSide.SELL, "0.001", "21000000", "50")
    [trade] = book.view().trades
    assert trade.strategy_id is None


def test_entries_are_the_cash_movements_with_a_running_balance() -> None:
    book = Book("100000")
    book.ledger.deposit(Decimal("5000"), START + timedelta(minutes=1))
    book.fill(OrderSide.BUY, "0.001", "20000000", "50", "a")
    book.fill(OrderSide.SELL, "0.001", "21000000", "60")
    view = book.view()
    assert [(e.kind, e.cash_delta, e.cash_after) for e in view.entries] == [
        ("SELL", Decimal("20940"), Decimal("105890")),
        ("BUY", Decimal("-20050"), Decimal("84950")),
        ("DEPOSIT", Decimal("5000"), Decimal("105000")),
        ("CAPITAL", Decimal("100000"), Decimal("100000")),
    ]
    assert (view.entries[1].price, view.entries[1].fee) == (Decimal("20000000"), Decimal("50"))
    assert view.entries[0].cash_after == view.cash
    assert view.entries[2].pair is None and view.entries[2].fee is None
    assert (view.initial_cash, view.deposits) == (Decimal("100000"), Decimal("5000"))
