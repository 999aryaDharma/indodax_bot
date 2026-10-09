"""Research risk stage for the shared kernel: size entries and admit exits from the real book.

The kernel's default stage denies everything; experiments and shadow agents used to pass every
raw intent through untouched (a strategy's placeholder 0.1 BTC against IDR 500,000). This stage
is the research counterpart of Production Risk Policy v1.2, with the same numbers so that research
evidence and Production limits are comparable:

- one position per pair: a BUY for a pair already held (or already approved this event) is dropped;
- per-trade risk 0.8% of the starting pool (IDR 4,000 of 500,000) measured to the intent's stop;
  an entry without a stop below its price is rejected (``RISK_STOP_REQUIRED``);
- at most 25% of equity per pair, 2 occupied pairs, daily brake 3%, drawdown halt 20%;
- sizes are rounded down, never up, and an order below the minimum notional is skipped.

Sizing and circuit breakers are the SIM-02 ``PortfolioRiskManager``, not a second implementation.
The minimum notional (IDR 10,000) is the research assumption ``run_backtest`` already uses; the
venue's real minimum is an open gate. Fees are not estimated here: the kernel's ledger is gross.
"""

from __future__ import annotations

from collections.abc import Sequence
from decimal import Decimal
from typing import Any

from indodax_lab.backtest.costs import OrderSide
from indodax_lab.backtest.ledger import Position
from indodax_lab.backtest.risk import PortfolioRiskManager, RiskPolicy

RESEARCH_RISK_POLICY = RiskPolicy(
    policy_id="research-risk-policy-v1",
    version="1.0.0",
    max_position_fraction=Decimal("0.25"),
    max_open_positions=2,
    min_order_notional=Decimal("10000"),
    max_daily_loss_fraction=Decimal("0.03"),
    max_weekly_loss_fraction=Decimal("0.10"),
    max_drawdown_halt_fraction=Decimal("0.20"),
)
#: IDR 4,000 per trade on the IDR 500,000 pool (Risk Policy v1.2), as a fraction of starting cash.
RISK_PER_TRADE_FRACTION = Decimal("0.008")
QUANTITY_PRECISION = 8


def research_risk_stage(
    initial_equity: Decimal,
    *,
    policy: RiskPolicy = RESEARCH_RISK_POLICY,
    risk_per_trade_fraction: Decimal = RISK_PER_TRADE_FRACTION,
) -> Any:
    """A kernel risk stage bound to one namespace's starting cash; keeps breaker state in memory."""
    initial = Decimal(str(initial_equity))
    max_risk = initial * risk_per_trade_fraction
    holder: dict[str, PortfolioRiskManager] = {}

    def stage(intents: Sequence[Any], state: Any) -> tuple[Any, ...]:
        portfolio = state.portfolio
        bars = state.feature_state.bars if state.feature_state is not None else ()
        if portfolio is None or not bars:
            return ()  # no book, no admission
        marks = {bar.pair: bar.close for bar in bars}
        now = bars[-1].close_time
        positions = {
            item.pair: Position(pair=item.pair, base_qty=item.qty)
            for item in portfolio.positions
            if item.qty > 0
        }
        if any(pair not in marks for pair in positions):
            return ()  # a held pair without a mark cannot be valued
        equity = portfolio.cash + sum(
            (pos.base_qty * marks[pair] for pair, pos in positions.items()), Decimal("0")
        )
        manager = holder.get("m")
        if manager is None:
            manager = holder["m"] = PortfolioRiskManager(policy, initial, now)
        manager.observe_equity(equity, now)

        cash = portfolio.cash
        pending_buy: dict[str, Decimal] = {}
        pending_sell: dict[str, Decimal] = {}
        approved: list[Any] = []
        # Exits first so an entry can never take the cash or the slot an exit frees later.
        for intent in sorted(intents, key=lambda i: (i.side != OrderSide.SELL, i.intent_id)):
            if intent.side == OrderSide.BUY and (
                intent.pair in positions or intent.pair in pending_buy
            ):
                continue
            result = manager.assess_order(
                intent,
                equity,
                positions,
                marks,
                now,
                cash,
                quantity_precision=QUANTITY_PRECISION,
                pending_exposure_by_pair=pending_buy,
                pending_sell_qty_by_pair=pending_sell,
                max_risk_amount=max_risk if intent.side == OrderSide.BUY else None,
            )
            if not result.approved:
                continue
            approved.append(intent.model_copy(update={"desired_qty": result.approved_qty}))
            if intent.side == OrderSide.BUY:
                pending_buy[intent.pair] = result.approved_notional
                cash -= result.approved_notional
            else:
                pending_sell[intent.pair] = (
                    pending_sell.get(intent.pair, Decimal("0")) + result.approved_qty
                )
        return tuple(approved)

    return stage


__all__ = [
    "QUANTITY_PRECISION",
    "RESEARCH_RISK_POLICY",
    "RISK_PER_TRADE_FRACTION",
    "research_risk_stage",
]
