"""The bot ledger as a read model: closed round trips, totals and cash movements."""

from __future__ import annotations

from collections.abc import Callable
from datetime import datetime
from decimal import Decimal

from indodax_lab.api.contracts.production import (
    LedgerEntryView,
    LedgerTradeView,
    LedgerView,
    ResourceEvidence,
)
from indodax_lab.backtest.ledger import AccountType, LedgerTransaction, ResearchLedger

SOURCE = "production.ledger"
MAX_ROWS = 200  # newest rows sent; totals and counts always cover the whole ledger
ZERO = Decimal("0")
CENT = Decimal("0.01")


def _posted(tx: LedgerTransaction, account: AccountType) -> Decimal:
    return sum((p.amount for p in tx.postings if p.account == account), ZERO)


class _RoundTrip:
    """One pair from flat to flat, however many fills that took."""

    def __init__(self, opened_at: datetime) -> None:
        self.opened_at = opened_at
        self.bought = self.held = self.paid = self.received = self.fees = ZERO
        self.agents: set[str] = set()

    def closed(self, tx: LedgerTransaction) -> LedgerTradeView:
        gross = self.received - self.paid
        net = gross - self.fees
        return LedgerTradeView(
            trade_id=tx.transaction_id,
            pair=tx.pair or "",
            strategy_id=",".join(sorted(self.agents)) or None,
            opened_at=self.opened_at,
            closed_at=tx.timestamp,
            quantity=self.bought,
            avg_buy_price=(self.paid / self.bought).quantize(CENT),
            avg_sell_price=(self.received / self.bought).quantize(CENT),
            gross_pnl=gross,
            fees=self.fees,
            net_pnl=net,
            return_fraction=(net / self.paid).quantize(Decimal("0.000001")),
        )


def build_ledger_view(
    ledger: ResearchLedger,
    *,
    agent_of_fill: Callable[[str], str | None],
    bot_equity: Decimal | None,
    now: datetime,
) -> LedgerView:
    """Read-only projection. An unknown agent stays None; it is never guessed."""
    with ledger.allocation_lock:
        transactions = tuple(ledger.transactions)
        cash, fees = ledger.cash, ledger.total_fees_paid
        gross, net = ledger.total_realized_gross_pnl, ledger.total_net_pnl

    entries: list[LedgerEntryView] = []
    trades: list[LedgerTradeView] = []
    open_trips: dict[str, _RoundTrip] = {}
    balance = ZERO
    for index, tx in enumerate(transactions):
        delta = _posted(tx, AccountType.CASH)
        balance += delta
        if tx.pair is None:
            kind = "CAPITAL" if index == 0 else "DEPOSIT"
            entries.append(LedgerEntryView(
                entry_id=tx.transaction_id, at=tx.timestamp, kind=kind,
                cash_delta=delta, cash_after=balance,
            ))
            continue
        fee = _posted(tx, AccountType.FEE)
        buy = tx.base_qty_delta > 0
        qty = abs(tx.base_qty_delta)
        value = -delta - fee if buy else delta + fee
        entries.append(LedgerEntryView(
            entry_id=tx.transaction_id, at=tx.timestamp, kind="BUY" if buy else "SELL",
            pair=tx.pair, quantity=qty, price=(value / qty).quantize(CENT), fee=fee,
            cash_delta=delta, cash_after=balance,
        ))
        # shortcut: a trade closes at exactly zero, so dust below the venue minimum keeps it open
        # and joins the next round trip; split on dust if that ever hides a result.
        trip = open_trips.setdefault(tx.pair, _RoundTrip(tx.timestamp))
        trip.fees += fee
        trip.held += tx.base_qty_delta
        if buy:
            trip.bought += qty
            trip.paid += value
            agent = agent_of_fill(tx.fill_id) if tx.fill_id else None
            if agent:
                trip.agents.add(agent)
        else:
            trip.received += value
            if trip.held == 0:
                trades.append(trip.closed(tx))
                del open_trips[tx.pair]

    return LedgerView(
        evidence=ResourceEvidence(
            status="AVAILABLE", source=SOURCE, source_revision=str(len(transactions)), as_of=now,
            source_updated_at=now, freshness="FRESH",
        ),
        currency=ledger.valuation_currency.lower(),
        initial_cash=ledger.initial_cash,
        deposits=ledger.total_deposits,
        cash=cash,
        bot_equity=bot_equity,
        gross_pnl=gross,
        fees=fees,
        net_pnl=net,
        closed_trades=len(trades),
        winning_trades=sum(t.net_pnl > 0 for t in trades),
        entries_total=len(entries),
        trades=tuple(reversed(trades[-MAX_ROWS:])),
        entries=tuple(reversed(entries[-MAX_ROWS:])),
    )
