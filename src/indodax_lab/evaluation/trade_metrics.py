"""Gross performance metrics derived from a finished experiment's closed trades.

Only what the trade report can honestly support is computed. Fees are not bound to trials yet, so
every figure is gross and says so; Sharpe needs a timestamped equity series the report does not
carry, so it is UNAVAILABLE rather than estimated. All arithmetic is Decimal.
"""

from __future__ import annotations

import math
from collections.abc import Mapping, Sequence
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from typing import Any

ZERO = Decimal("0")


def _unavailable(reason: str) -> dict[str, Any]:
    return {"value": None, "status": "UNAVAILABLE", "reason": reason}


def _available(value: Decimal | int) -> dict[str, Any]:
    return {"value": str(value), "status": "AVAILABLE", "reason": None}


MIN_SHARPE_DAYS = 30
ANNUALIZATION_DAYS = 365


def _utc_day(value: Any) -> date | None:
    try:
        parsed = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except ValueError:
        return None
    if parsed.tzinfo is None or parsed.utcoffset() != timedelta(0):
        return None
    return parsed.astimezone(UTC).date()


def _trade_fees(trade: Mapping[str, Any], buy_rate: Decimal, sell_rate: Decimal) -> Decimal:
    qty = Decimal(str(trade["qty"]))
    return (
        qty * Decimal(str(trade["buy_price"])) * buy_rate
        + qty * Decimal(str(trade["sell_price"])) * sell_rate
    )


def _sharpe(
    closed_trades: Sequence[Mapping[str, Any]],
    capital: Decimal,
    window: Mapping[str, Any] | None,
    fee_rates: tuple[Decimal, Decimal] | None = None,
    fee_note: str | None = None,
) -> dict[str, Any]:
    """Annualized Sharpe of daily realized returns over the experiment window.

    Gross of fees by default; with ``fee_rates`` (verified schedule only) each trade's fees are
    subtracted first and the result is an ESTIMATE, not point-in-time.

    Equity compounds with realized PnL only (no mark-to-market), one return per UTC calendar day of
    the window, zero on days without a close. Anything missing makes it UNAVAILABLE with the reason.
    """
    if window is None or not window.get("start") or not window.get("end"):
        return _unavailable("the experiment window is not recorded, so no daily series exists")
    start, end = _utc_day(window["start"]), _utc_day(window["end"])
    if start is None or end is None or end < start:
        return _unavailable("the experiment window is not a valid UTC range")
    days = (end - start).days + 1
    if days < MIN_SHARPE_DAYS:
        return _unavailable(
            f"the window covers {days} days; a Sharpe needs at least {MIN_SHARPE_DAYS}"
        )
    pnl_by_day: dict[date, Decimal] = {}
    for trade in closed_trades:
        closed = _utc_day(trade.get("closed_at")) if trade.get("closed_at") else None
        if closed is None:
            return _unavailable("closed trades carry no timestamps, so no equity series exists")
        if not start <= closed <= end:
            return _unavailable("a trade closed outside the experiment window; nothing is clipped")
        pnl = Decimal(str(trade["realized_pnl"]))
        if fee_rates is not None:
            pnl -= _trade_fees(trade, *fee_rates)
        pnl_by_day[closed] = pnl_by_day.get(closed, ZERO) + pnl
    equity = capital
    returns: list[float] = []
    for offset in range(days):
        pnl = pnl_by_day.get(start + timedelta(days=offset), ZERO)
        if equity <= ZERO:
            return _unavailable("realized equity reached zero")
        returns.append(float(pnl / equity))
        equity += pnl
    mean = sum(returns) / len(returns)
    variance = sum((value - mean) ** 2 for value in returns) / (len(returns) - 1)
    if variance <= 0:
        return _unavailable("the daily realized return has zero variance")
    value = mean / math.sqrt(variance) * math.sqrt(ANNUALIZATION_DAYS)
    if fee_rates is not None:
        return {
            "value": repr(value),
            "status": "ESTIMATED",
            "reason": (
                f"net of fees; annualized (x sqrt({ANNUALIZATION_DAYS})) ratio of daily realized "
                f"returns over {days} UTC days; {fee_note}"
            ),
        }
    return {
        "value": repr(value),
        "status": "AVAILABLE",
        "reason": (
            f"gross of fees; annualized (x sqrt({ANNUALIZATION_DAYS})) ratio of daily realized "
            f"returns over {days} UTC days, equity compounding on realized PnL only"
        ),
    }


def realized_equity_curve(
    closed_trades: Sequence[Mapping[str, Any]],
    capital: Decimal | str,
    window: Mapping[str, Any] | None,
) -> dict[str, Any]:
    """Daily realized-equity points over the experiment window (gross of fees).

    One point per UTC calendar day, equity compounding on realized PnL only. Descriptive, not
    statistical, so there is no minimum-window gate; anything missing is UNAVAILABLE with the
    reason, never estimated. All figures are Decimal rendered as strings.
    """
    capital_value = Decimal(str(capital))
    if capital_value <= ZERO:
        return {"points": [], "status": "UNAVAILABLE", "reason": "CAPITAL_NOT_POSITIVE"}
    if window is None or not window.get("start") or not window.get("end"):
        return {"points": [], "status": "UNAVAILABLE",
                "reason": "the experiment window is not recorded, so no daily series exists"}
    start, end = _utc_day(window["start"]), _utc_day(window["end"])
    if start is None or end is None or end < start:
        return {"points": [], "status": "UNAVAILABLE",
                "reason": "the experiment window is not a valid UTC range"}
    pnl_by_day: dict[date, Decimal] = {}
    for trade in closed_trades:
        closed = _utc_day(trade.get("closed_at")) if trade.get("closed_at") else None
        if closed is None:
            return {"points": [], "status": "UNAVAILABLE",
                    "reason": "closed trades carry no timestamps, so no equity series exists"}
        if not start <= closed <= end:
            return {"points": [], "status": "UNAVAILABLE",
                    "reason": "a trade closed outside the experiment window; nothing is clipped"}
        pnl_by_day[closed] = pnl_by_day.get(closed, ZERO) + Decimal(str(trade["realized_pnl"]))
    points: list[dict[str, str]] = []
    equity = capital_value
    days = (end - start).days + 1
    for offset in range(days):
        if equity <= ZERO:
            return {"points": [], "status": "UNAVAILABLE",
                    "reason": "realized equity reached zero"}
        equity += pnl_by_day.get(start + timedelta(days=offset), ZERO)
        points.append({"at": (start + timedelta(days=offset)).isoformat(), "equity": str(equity)})
    return {
        "points": points,
        "status": "AVAILABLE",
        "reason": (
            f"gross of fees; daily realized equity over {days} UTC days, "
            "compounding on realized PnL only"
        ),
    }


def compute_gross_metrics(
    closed_trades: Sequence[Mapping[str, Any]],
    capital: Decimal | str,
    fees: Mapping[str, Any] | None = None,
    window: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    """Gross metrics, plus net-of-fee ones only when a verified fee schedule is supplied.

    `fees` is {"buy_rate", "sell_rate", "schedule_id"} from a verified schedule, or
    {"blocked": reason} when none may be used. Fills now carry bar times, but the schedule is still chosen once per trial, so one schedule
    (the one in force when the read happens) is applied to every fill and says so.
    """
    capital_value = Decimal(str(capital))
    pnls = [Decimal(str(trade["realized_pnl"])) for trade in closed_trades]
    metrics: dict[str, Any] = {
        "basis": "GROSS",
        "fees": _unavailable(
            (fees or {}).get("blocked") or "FEES_UNKNOWN:no fee schedule bound to the trial"
        ),
        "sharpe": _unavailable("closed trades carry no timestamps, so no equity series exists"),
        "sharpe_net": _unavailable(
            (fees or {}).get("blocked") or "FEES_UNKNOWN:no fee schedule bound to the trial"
        ),
        "closed_trades": len(pnls),
    }
    if closed_trades and capital_value > ZERO:
        metrics["sharpe"] = _sharpe(closed_trades, capital_value, window)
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
    if fees and "blocked" not in fees:
        buy_rate = Decimal(str(fees["buy_rate"]))
        sell_rate = Decimal(str(fees["sell_rate"]))
        total_fees = sum(
            (
                Decimal(str(t["qty"])) * Decimal(str(t["buy_price"])) * buy_rate
                + Decimal(str(t["qty"])) * Decimal(str(t["sell_price"])) * sell_rate
                for t in closed_trades
            ),
            ZERO,
        )
        net = gross - total_fees
        note = (
            f"schedule {fees['schedule_id']} applied to every fill; "
            "one schedule per trial, not chosen per fill time, so it is not point-in-time"
        )
        if closed_trades:
            metrics["sharpe_net"] = _sharpe(
                closed_trades, capital_value, window, (buy_rate, sell_rate), note
            )
        metrics = {
            **metrics,
            "basis": "GROSS_AND_NET",
            "fees": {"value": str(total_fees), "status": "ESTIMATED", "reason": note},
            "net_pnl": {"value": str(net), "status": "ESTIMATED", "reason": note},
            "net_return": {
                "value": str(net / capital_value),
                "status": "ESTIMATED",
                "reason": note,
            },
        }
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
