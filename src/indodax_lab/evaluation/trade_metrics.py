"""Gross performance metrics derived from a finished experiment's closed trades.

Only what the trade report can honestly support is computed. Fees are not bound to trials yet, so
every figure is gross and says so; Sharpe needs a timestamped equity series the report does not
carry, so it is UNAVAILABLE rather than estimated. All arithmetic is Decimal.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from decimal import Decimal
from typing import Any

ZERO = Decimal("0")


def _unavailable(reason: str) -> dict[str, Any]:
    return {"value": None, "status": "UNAVAILABLE", "reason": reason}


def _available(value: Decimal | int) -> dict[str, Any]:
    return {"value": str(value), "status": "AVAILABLE", "reason": None}


def compute_gross_metrics(
    closed_trades: Sequence[Mapping[str, Any]], capital: Decimal | str
) -> dict[str, Any]:
    capital_value = Decimal(str(capital))
    pnls = [Decimal(str(trade["realized_pnl"])) for trade in closed_trades]
    metrics: dict[str, Any] = {
        "basis": "GROSS",
        "fees": _unavailable("FEES_UNKNOWN:no fee schedule bound to the trial"),
        "sharpe": _unavailable("closed trades carry no timestamps, so no equity series exists"),
        "closed_trades": len(pnls),
    }
    reason = (
        "CAPITAL_NOT_POSITIVE"
        if capital_value <= ZERO
        else "no closed trades"
        if not pnls
        else None
    )
    if reason is not None:
        empty = {key: _unavailable(reason) for key in (*_RATIO_KEYS, "gross_pnl")}
        return {**metrics, **empty}

    gross = sum(pnls, ZERO)
    wins = [value for value in pnls if value > ZERO]
    losses = [value for value in pnls if value < ZERO]
    equity = capital_value
    peak = capital_value
    max_drawdown = ZERO
    for value in pnls:
        equity += value
        peak = max(peak, equity)
        if peak > ZERO:
            max_drawdown = max(max_drawdown, (peak - equity) / peak)
    loss_total = -sum(losses, ZERO)
    return {
        **metrics,
        "gross_pnl": _available(gross),
        "gross_return": _available(gross / capital_value),
        "max_drawdown": _available(max_drawdown),
        "win_rate": _available(Decimal(len(wins)) / Decimal(len(pnls))),
        "avg_win": _available(sum(wins, ZERO) / len(wins))
        if wins
        else _unavailable("no winning trade"),
        "avg_loss": _available(loss_total / len(losses))
        if losses
        else _unavailable("no losing trade"),
        "profit_factor": _available(sum(wins, ZERO) / loss_total)
        if loss_total > ZERO
        else _unavailable("no losing trade"),
    }


_RATIO_KEYS = ("gross_return", "max_drawdown", "win_rate", "avg_win", "avg_loss", "profit_factor")
