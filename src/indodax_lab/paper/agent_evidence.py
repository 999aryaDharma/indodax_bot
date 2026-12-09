"""Forward shadow evidence of one agent, read from its own store without writing to it.

Forward means bars that closed after the agent processed its first event. The feed's warmup
replays older closed bars through the agent (the model gate needs them), and any virtual trade
on them is history replayed, not a forward decision: it is left out of return, drawdown and
trade count. The forward return starts from the equity at the last warmup bar, marked at its
close. Equity = cash + held quantity marked at each bar's close.
"""

from __future__ import annotations

import copy
import functools
import json
import sqlite3
import threading
from collections.abc import Callable
from contextlib import closing
from datetime import datetime
from decimal import Decimal
from pathlib import Path
from typing import Any


def _ts(text: str) -> datetime:
    return datetime.fromisoformat(text.replace("Z", "+00:00"))


def _stamp(store_path: Path) -> tuple[tuple[int, int] | None, ...]:
    """The store as of now: the database and its WAL (the feed writes there first)."""
    out = []
    for path in (Path(store_path), Path(f"{store_path}-wal")):
        try:
            stat = path.stat()
            out.append((stat.st_mtime_ns, stat.st_size))
        except OSError:
            out.append(None)
    return tuple(out)


def _until_store_changes(read: Callable[..., Any]) -> Callable[..., Any]:
    """Serve a store's derived view again until the feed writes to that store (about hourly).

    Pages read every agent at once; recomputing from SQLite on each request made them slow. One
    entry per (store, arguments); any write changes the stamp, so a view is never stale.
    """
    cache: dict[tuple[Any, ...], tuple[Any, Any]] = {}
    lock = threading.Lock()

    @functools.wraps(read)
    def cached(store_path: Path, *args: Any, **kwargs: Any) -> Any:
        key = (str(store_path), args, tuple(sorted(kwargs.items())))
        stamp = _stamp(store_path)
        with lock:
            hit = cache.get(key)
        if hit is not None and hit[0] == stamp and stamp[0] is not None:
            return copy.deepcopy(hit[1])
        value = read(store_path, *args, **kwargs)
        if _stamp(store_path) == stamp:  # unchanged while reading: safe to keep
            with lock:
                cache[key] = (stamp, value)
        return copy.deepcopy(value)

    return cached


@_until_store_changes
def forward_evidence(store_path: Path, initial_cash: Decimal | str) -> dict[str, Any] | None:
    """Evidence in the shape TournamentService.record_agent_evidence stores, or None if empty."""
    initial_cash = Decimal(str(initial_cash))  # agent records keep money as text
    if not store_path.exists():
        return None
    try:
        with closing(sqlite3.connect(f"file:{store_path.as_posix()}?mode=ro", uri=True)) as db:
            inbox = db.execute(
                "SELECT event_data_json, created_at_utc FROM events_inbox ORDER BY sequence_num"
            ).fetchall()
            txs = db.execute(
                "SELECT timestamp_utc, base_qty_delta, postings_json "
                "FROM ledger_transactions ORDER BY sequence_num"
            ).fetchall()
    except sqlite3.Error as exc:
        reason = f"AGENT_STORE_UNREADABLE:{type(exc).__name__}"
        return {"marks_available": False, "missing_marks_reason": reason}
    if not inbox:
        return None

    started = _ts(inbox[0][1])
    bars = []
    for data, _ in inbox:
        observation = json.loads(data)["observation"]
        bars.append((_ts(observation["close_time"]), Decimal(observation["close"])))
    fills = []
    for at, qty, postings in txs:
        entries = json.loads(postings)
        cash = sum((Decimal(p["amount"]) for p in entries if p["account"] == "cash"), Decimal(0))
        pnl = sum((Decimal(p["amount"]) for p in entries if p["account"] == "pnl"), Decimal(0))
        fills.append((_ts(at), Decimal(qty), cash, pnl))

    def equity(at: datetime, close: Decimal) -> Decimal:
        done = [f for f in fills if f[0] <= at]
        return initial_cash + sum((f[2] for f in done), Decimal(0)) + close * sum(
            (f[1] for f in done), Decimal(0)
        )

    warmup = [b for b in bars if b[0] < started]
    forward = [b for b in bars if b[0] >= started]
    base = equity(*warmup[-1]) if warmup else initial_cash
    peak, drawdown, last = base, Decimal(0), base
    for at, close in forward:
        last = equity(at, close)
        peak = max(peak, last)
        drawdown = max(drawdown, (peak - last) / peak)
    # A trade counts only when its entry was forward too; a replayed entry closed later is history.
    closes, held, opened = [], Decimal(0), None
    for fill in fills:
        if held == 0 and fill[1] > 0:
            opened = fill[0]
        held += fill[1]
        if fill[1] < 0 and opened is not None and opened >= started:
            closes.append(fill)
    wins = sum(1 for f in closes if f[3] < 0)  # the ledger posts pnl as -gross_pnl: a gain is < 0
    return {
        "forward_days": (forward[-1][0] - started).days if forward else 0,
        "closed_trades_count": len(closes),
        "net_return": last / base - 1,
        "max_drawdown": drawdown,
        "win_rate": Decimal(wins) / len(closes) if closes else None,
        "marks_available": True,
        "missing_marks_reason": None,
        "candidate_digest": None,
        "incident_refs": (),
        "recovery_evidence_refs": (),
    }


@_until_store_changes
def agent_activity(
    store_path: Path, *, limit: int = 50, chart_bars: int = 168
) -> dict[str, Any] | None:
    """What an agent did, for its detail page: newest virtual fills, held quantity, gate calls.

    Read-only. Prices and fees are derived from the ledger postings (cash and fee accounts), so
    they show exactly what the agent's wallet paid. A fill before the agent's first event is
    warmup replay, marked so (it never counts as forward evidence).
    """
    if not store_path.exists():
        return None
    try:
        with closing(sqlite3.connect(f"file:{store_path.as_posix()}?mode=ro", uri=True)) as db:
            first = db.execute(
                "SELECT created_at_utc FROM events_inbox ORDER BY sequence_num LIMIT 1"
            ).fetchone()
            txs = db.execute(
                "SELECT timestamp_utc, pair, base_qty_delta, postings_json "
                "FROM ledger_transactions ORDER BY sequence_num"
            ).fetchall()
            inbox = db.execute(
                "SELECT event_data_json FROM events_inbox ORDER BY sequence_num"
            ).fetchall()
            latest = db.execute(
                "SELECT state_json FROM state_snapshots ORDER BY rowid DESC LIMIT 1"
            ).fetchone()
            snapshots = db.execute(
                "SELECT state_json FROM state_snapshots WHERE state_json LIKE '%\"gate\"%' "
                "ORDER BY rowid DESC LIMIT ?",
                (limit,),
            ).fetchall()
    except sqlite3.Error as exc:
        return {"status": "UNAVAILABLE", "reason": f"AGENT_STORE_UNREADABLE:{type(exc).__name__}"}
    started = _ts(first[0]) if first else None
    fills, held, ledger, cost = [], Decimal(0), [], Decimal(0)
    for at, pair, qty_text, postings in txs:
        qty = Decimal(qty_text)
        amounts: dict[str, Decimal] = {}
        for posting in json.loads(postings):
            amounts[posting["account"]] = amounts.get(posting["account"], Decimal(0)) + Decimal(
                posting["amount"]
            )
        cash, fee = amounts.get("cash", Decimal(0)), amounts.get("fee", Decimal(0))
        notional = -cash - fee if qty > 0 else cash + fee  # buy pays notional + fee
        held += qty
        cost = cost - cash if held > 0 else Decimal(0)  # what the open position cost, fees in
        moment = _ts(at)
        ledger.append((moment, qty, cash))
        fills.append(
            {
                "at": moment.isoformat(),
                "pair": pair,
                "side": "BUY" if qty > 0 else "SELL",
                "qty": str(abs(qty)),
                "price": str(notional / abs(qty)) if qty else None,
                "fee": str(fee),
                # The ledger posts pnl as -gross_pnl; shown with its natural sign, SELL only.
                "gross_pnl": str(-amounts["pnl"]) if "pnl" in amounts else None,
                "phase": "WARMUP" if started is None or moment < started else "FORWARD",
            }
        )
    gates = []
    for (state,) in snapshots:
        gates.extend(json.loads(state).get("gate") or ())
    # Price and wallet value per bar, oldest first, for the charts. `base` is the wallet at the
    # last warmup bar: forward returns start there (the Tournament's rule), whatever the window.
    def wallet(observation: dict[str, Any]) -> dict[str, str]:
        at, close = _ts(observation["close_time"]), Decimal(observation["close"])
        done = [f for f in ledger if f[0] <= at]
        cash = sum((f[2] for f in done), Decimal(0))
        qty = sum((f[1] for f in done), Decimal(0))
        return {"at": at.isoformat(), "close": str(close), "cash_delta": str(cash),
                "qty": str(qty)}

    observations = [json.loads(data)["observation"] for (data,) in inbox]
    pair = next((o.get("pair") for o in reversed(observations) if o.get("pair")), None)
    bars = [wallet(o) for o in observations[-chart_bars:]] if chart_bars else []
    warmup = [o for o in observations if started is not None and _ts(o["close_time"]) < started]
    base = wallet(warmup[-1]) if warmup else (wallet(observations[0]) if observations else None)
    position = None
    exits = (json.loads(latest[0]).get("exit_state") or {}).get("positions") if latest else None
    if held > 0 and bars:
        last = Decimal(bars[-1]["close"])
        position = {
            "qty": str(held), "cost": str(cost), "last_price": str(last),
            "value": str(held * last), "unrealized_pnl": str(held * last - cost),
            **({k: exits[0].get(k) for k in ("entry_price", "stop_loss", "take_profit",
                                              "bars_held")} if exits else {}),
        }
    return {
        "pair": pair,
        "base": base,
        "bars": bars,
        "position": position,
        "status": "AVAILABLE",
        "first_event_at": started.isoformat() if started else None,
        "held_qty": str(held),
        "fills_total": len(fills),
        "fills": fills[-limit:][::-1],  # newest first
        "gate_decisions": gates[:limit],
    }
