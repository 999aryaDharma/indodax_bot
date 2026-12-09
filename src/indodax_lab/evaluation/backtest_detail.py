"""Read-only detail of one finished backtest: its price path, trades and gate calls.

Pure transform over what the run already stored (trade report, result artifact) plus the closed
candles of its immutable dataset. Nothing is re-simulated. Money stays Decimal and travels as text;
anything the run did not record is UNAVAILABLE with the reason, never a guess.
"""

from __future__ import annotations

import math
from collections import Counter
from collections.abc import Mapping, Sequence
from datetime import datetime
from decimal import Decimal
from typing import Any

from indodax_lab.evaluation.trade_metrics import _trade_fees, realized_equity_curve

# A 2-year hourly window is ~17.5k candles; a chart needs a few hundred pixels' worth of points.
MAX_PRICE_POINTS = 1200
EXIT_REASON_UNRECORDED = (
    "this run's result artifact does not record why each exit happened "
    "(stop loss, take profit or strategy signal)"
)

Candle = tuple[datetime, Decimal, Decimal, Decimal]  # close_time, close, low, high


def _moment(value: Any) -> datetime | None:
    try:
        return datetime.fromisoformat(str(value)) if value else None
    except ValueError:
        return None


def price_series(
    candles: Sequence[Candle],
    window: Mapping[str, Any] | None,
    max_points: int = MAX_PRICE_POINTS,
) -> dict[str, Any]:
    """Candles inside the window, bucketed to at most `max_points`.

    Each point keeps its bucket's last close and the bucket's low/high, so a trade price never
    falls outside the drawn range even when many hours share one point.
    """
    start = _moment((window or {}).get("start"))
    end = _moment((window or {}).get("end"))
    rows = [c for c in candles if (start is None or c[0] >= start) and (end is None or c[0] <= end)]
    if not rows:
        return {"status": "UNAVAILABLE", "reason": "no candles inside the run window", "points": []}
    size = max(1, math.ceil(len(rows) / max_points))
    points = []
    for index in range(0, len(rows), size):
        chunk = rows[index : index + size]
        points.append(
            {
                "at": chunk[-1][0].isoformat(),
                "close": str(chunk[-1][1]),
                "low": str(min(c[2] for c in chunk)),
                "high": str(max(c[3] for c in chunk)),
            }
        )
    return {
        "status": "AVAILABLE",
        "reason": None,
        "candles": len(rows),
        "candles_per_point": size,
        "points": points,
    }


def gate_calls(
    pair: str, gate_audit: Sequence[Mapping[str, Any]], candles: Sequence[Candle]
) -> tuple[dict[str, Any], dict[datetime, dict[str, Any]]]:
    """Summary of the model gate's calls and each call keyed by its decision bar's close time.

    The audit's own `decision_ts` is when a dataset candle was collected, not market time; the
    event id `evt_<pair>_<n>` is the n-th candle of the dataset replay, which gives the bar.
    """
    prefix = f"evt_{pair}_"
    by_bar: dict[datetime, dict[str, Any]] = {}
    outcomes: Counter[str] = Counter()
    unmapped = 0
    threshold = None
    for call in gate_audit:
        outcome = "PASSED" if call.get("passed") else str(call.get("reason") or "VETOED")
        outcomes[outcome] += 1
        threshold = call.get("threshold", threshold)
        event_id = str(call.get("event_id", ""))
        sequence = event_id[len(prefix) :] if event_id.startswith(prefix) else ""
        if not sequence.isdigit() or not 1 <= int(sequence) <= len(candles):
            unmapped += 1
            continue
        by_bar[candles[int(sequence) - 1][0]] = {
            "passed": bool(call.get("passed")),
            "probability": None if call.get("probability") is None else str(call["probability"]),
            "threshold": None if call.get("threshold") is None else str(call["threshold"]),
            "reason": call.get("reason"),
        }
    summary = {
        "entry_signals": sum(outcomes.values()),
        "outcomes": dict(sorted(outcomes.items())),
        "threshold": None if threshold is None else str(threshold),
        "unmapped": unmapped,
    }
    return summary, by_bar


def build_backtest_detail(
    report: Mapping[str, Any],
    artifact: Mapping[str, Any],
    candles_by_pair: Mapping[str, Sequence[Candle]] | None,
    candles_reason: str | None,
    capital: Decimal | str,
    fees: Mapping[str, Any] | None,
) -> dict[str, Any]:
    window = (
        {"start": report.get("window_start"), "end": report.get("window_end")}
        if report.get("window_start") and report.get("window_end")
        else None
    )
    rates = (
        (Decimal(str(fees["buy_rate"])), Decimal(str(fees["sell_rate"])))
        if fees and "blocked" not in fees
        else None
    )
    fee_basis = (
        {
            "status": "ESTIMATED",
            "reason": f"schedule {fees['schedule_id']} applied to every fill, not point-in-time",
            "buy_rate": str(rates[0]),
            "sell_rate": str(rates[1]),
        }
        if rates is not None and fees is not None
        else {
            "status": "UNAVAILABLE",
            "reason": (fees or {}).get("blocked") or "FEES_UNKNOWN:no fee schedule bound",
            "buy_rate": None,
            "sell_rate": None,
        }
    )

    audits: dict[str, list[Mapping[str, Any]]] = {}
    for child in artifact.get("children", []) or []:
        evidence = child.get("evidence", {}) if isinstance(child, Mapping) else {}
        if evidence.get("gate_audit"):
            audits[str(child.get("pair"))] = evidence["gate_audit"]

    pairs: list[dict[str, Any]] = []
    gate_by_pair: dict[str, dict[datetime, dict[str, Any]]] = {}
    traded = {str(t["pair"]) for t in report.get("closed_trades", [])}
    for pair in sorted(traded | set(audits) | set(candles_by_pair or {})):
        candles = (candles_by_pair or {}).get(pair)
        if candles is None:
            prices = {
                "status": "UNAVAILABLE",
                "reason": candles_reason or "the run's dataset holds no candles for this pair",
                "points": [],
            }
        else:
            prices = price_series(candles, window)
        gate = None
        if pair in audits:
            if candles is None:
                gate = {"status": "UNAVAILABLE", "reason": "gate calls need the dataset candles"}
            else:
                summary, gate_by_pair[pair] = gate_calls(pair, audits[pair], candles)
                gate = {"status": "AVAILABLE", **summary}
        pairs.append({"pair": pair, "prices": prices, "gate": gate})

    trades: list[dict[str, Any]] = []
    net_trades: list[dict[str, Any]] = []
    for trade in report.get("closed_trades", []):
        gross = Decimal(str(trade["realized_pnl"]))
        cost = Decimal(str(trade["qty"])) * Decimal(str(trade["buy_price"]))
        fee = _trade_fees(trade, *rates) if rates is not None else None
        opened = _moment(trade.get("opened_at"))
        gates = gate_by_pair.get(str(trade["pair"]))
        trades.append(
            {
                "pair": trade["pair"],
                "qty": str(trade["qty"]),
                "opened_at": trade.get("opened_at"),
                "closed_at": trade.get("closed_at"),
                "buy_price": str(trade["buy_price"]),
                "sell_price": str(trade["sell_price"]),
                "gross_pnl": str(gross),
                "gross_return": str(gross / cost) if cost > 0 else None,
                "fee": None if fee is None else str(fee),
                "net_pnl": None if fee is None else str(gross - fee),
                "exit_reason": None,
                "entry_gate": None if gates is None or opened is None else gates.get(opened),
            }
        )
        net_trades.append({**trade, "realized_pnl": str(gross - (fee or 0))})

    equity = realized_equity_curve(net_trades, capital, window)
    if rates is not None and equity["status"] == "AVAILABLE":
        equity["reason"] = equity["reason"].replace("gross of fees", "net of estimated fees", 1)
    return {
        "window": window,
        "fees": fee_basis,
        "pairs": pairs,
        "trades": trades,
        "open_lots": list(report.get("open_orders", [])),
        "exit_reason": {"status": "UNAVAILABLE", "reason": EXIT_REASON_UNRECORDED},
        "equity": {
            **equity,
            "basis": "NET_ESTIMATED" if rates is not None else "GROSS",
        },
    }


__all__ = ["MAX_PRICE_POINTS", "build_backtest_detail", "gate_calls", "price_series"]
