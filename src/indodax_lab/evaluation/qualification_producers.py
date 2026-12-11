"""Qualification evidence producers (Task 2.4, D2/G3).

Builds per-candidate qualification evidence ONLY from real forward data:

- fee/slippage samples from closed forward trades (fee fields recorded at
  execution time by the forward shadow engine);
- regime coverage from regime labels carried by forward trades;
- per-candidate incident history from ``IncidentStore``.

Fail-closed contract (shared with the rest of the qualification path):

- no data -> ``{"status": "UNAVAILABLE", "reason": <named>}``; never zeros,
  never guessed fees, never seeded evidence.
- ``check_qualification_with_evidence`` reuses the existing qualification
  reader (``paper.promotion.check_qualification_decision``) and only adds a
  cross-check: unresolved linked incidents the decision omits block
  qualification. It never invents a passing verdict.

Only the standard library plus existing stores are used; no network, no live
keys. Amounts stay ``Decimal`` (text on the wire).
"""

from __future__ import annotations

import json
from collections.abc import Mapping, Sequence
from datetime import UTC, datetime, timedelta
from decimal import Decimal, InvalidOperation
from pathlib import Path
from types import SimpleNamespace
from typing import Any

from indodax_lab.paper.promotion import check_qualification_decision

__all__ = [
    "AGENT_FEE_SOURCE",
    "agent_forward_trades",
    "agent_qualification_evidence",
    "build_qualification_evidence",
    "candidate_incident_history",
    "check_qualification_with_evidence",
    "fee_slippage_samples",
    "forward_window_stats",
    "load_forward_trades",
    "regime_coverage",
    "slippage_samples",
]

_CANDIDATE_KEYS = ("candidate_id", "strategy_id", "candidate")


def _unavailable(reason: str) -> dict[str, Any]:
    return {"status": "UNAVAILABLE", "reason": reason}


def _trades_for(candidate_id: str, trades: Sequence[Mapping[str, Any]]) -> list[Mapping[str, Any]]:
    wanted = str(candidate_id)
    return [t for t in trades if str(_candidate_of(t) or "") == wanted]


def _candidate_of(trade: Mapping[str, Any]) -> str | None:
    for key in _CANDIDATE_KEYS:
        value = trade.get(key)
        if value is not None and str(value).strip():
            return str(value)
    return None


def _dec(value: Any) -> Decimal | None:
    try:
        parsed = Decimal(str(value))
    except (InvalidOperation, ValueError, TypeError, AttributeError):
        return None
    return parsed if parsed.is_finite() else None


def _moment(value: Any) -> datetime | None:
    if value is None:
        return None
    try:
        parsed = datetime.fromisoformat(str(value))
    except ValueError:
        return None
    # Naive timestamps are REFUSED, never silently assumed UTC: an unknown
    # zone makes elapsed-day arithmetic meaningless (review 2.2/2.4 #2).
    if parsed.tzinfo is None:
        return None
    return parsed.astimezone(UTC)


def forward_window_stats(
    candidate_id: str, trades: Sequence[Mapping[str, Any]]
) -> dict[str, Any]:
    """Elapsed forward days and closed-trade count from real forward trades."""
    mine = _trades_for(candidate_id, trades)
    if not mine:
        return _unavailable("FORWARD_WINDOW_UNKNOWN:no_closed_trades")
    starts = [_moment(t.get("entry_ts", t.get("opened_at"))) for t in mine]
    ends = [_moment(t.get("exit_ts", t.get("closed_at"))) for t in mine]
    if not any(starts) or not any(ends):
        return _unavailable("FORWARD_WINDOW_UNKNOWN:no_timestamps")
    elapsed = (max(e for e in ends if e) - min(s for s in starts if s)).days
    return {
        "status": "AVAILABLE",
        "candidate_id": candidate_id,
        "closed_forward_trades": len(mine),
        "elapsed_days": max(elapsed, 0),
    }


def fee_slippage_samples(
    candidate_id: str, trades: Sequence[Mapping[str, Any]]
) -> dict[str, Any]:
    """Per-trade fee samples (buy_fee + sell_fee) from real forward trades."""
    mine = _trades_for(candidate_id, trades)
    if not mine:
        return _unavailable("FEE_SAMPLES_UNKNOWN:no_closed_trades")
    samples: list[dict[str, str]] = []
    for trade in mine:
        buy, sell = _dec(trade.get("buy_fee")), _dec(trade.get("sell_fee"))
        if buy is None or sell is None:
            return _unavailable(
                "FEE_SAMPLES_UNKNOWN:"
                f"fee_fields_missing:{trade.get('trade_id', 'unknown_trade')}"
            )
        samples.append(
            {
                "trade_id": str(trade.get("trade_id", "unknown_trade")),
                "pair": str(trade.get("pair", "unknown_pair")),
                "buy_fee": str(buy),
                "sell_fee": str(sell),
                "total_fee": str(buy + sell),
            }
        )
    return {
        "status": "AVAILABLE",
        "candidate_id": candidate_id,
        "count": len(samples),
        "samples": samples,
    }


def slippage_samples(
    candidate_id: str, trades: Sequence[Mapping[str, Any]]
) -> dict[str, Any]:
    """Per-trade slippage samples; needs an intended price to compare against.

    Forward trades record executed prices; without an intended (signal/limit)
    price there is nothing to compare, so the result is UNAVAILABLE, never 0.
    """
    mine = _trades_for(candidate_id, trades)
    if not mine:
        return _unavailable("SLIPPAGE_UNKNOWN:no_closed_trades")
    samples: list[dict[str, str]] = []
    for trade in mine:
        intended = _dec(trade.get("intended_entry_price", trade.get("limit_price")))
        executed = _dec(trade.get("entry_price"))
        if intended is None or executed is None or intended <= 0:
            return _unavailable(
                "SLIPPAGE_UNKNOWN:"
                f"no_intended_price:{trade.get('trade_id', 'unknown_trade')}"
            )
        samples.append(
            {
                "trade_id": str(trade.get("trade_id", "unknown_trade")),
                "pair": str(trade.get("pair", "unknown_pair")),
                "intended_entry_price": str(intended),
                "executed_entry_price": str(executed),
                "slippage_rate": str((executed - intended) / intended),
            }
        )
    return {
        "status": "AVAILABLE",
        "candidate_id": candidate_id,
        "count": len(samples),
        "samples": samples,
    }


def regime_coverage(
    candidate_id: str, trades: Sequence[Mapping[str, Any]]
) -> dict[str, Any]:
    """Regime coverage from regime labels carried by forward trades."""
    mine = _trades_for(candidate_id, trades)
    if not mine:
        return _unavailable("REGIME_COVERAGE_UNKNOWN:no_closed_trades")
    coverage: dict[str, int] = {}
    unlabeled = 0
    for trade in mine:
        label = trade.get("regime", trade.get("regime_label"))
        if label is None or not str(label).strip():
            unlabeled += 1
            continue
        key = str(label).strip().lower()
        coverage[key] = coverage.get(key, 0) + 1
    if not coverage:
        return _unavailable("REGIME_COVERAGE_UNKNOWN:no_regime_labels")
    return {
        "status": "AVAILABLE",
        "candidate_id": candidate_id,
        "coverage": coverage,
        "labeled_count": sum(coverage.values()),
        "unlabeled_count": unlabeled,
    }


def _mentions_candidate(payload: Mapping[str, Any], candidate_id: str) -> bool:
    for key in _CANDIDATE_KEYS:
        if str(payload.get(key, "")).strip() == candidate_id:
            return True
    return False


def candidate_incident_history(candidate_id: str, store: Any) -> dict[str, Any]:
    """Per-candidate incident history read from ``IncidentStore``.

    Links an incident when any of its event payloads names the candidate
    (``candidate_id`` / ``strategy_id`` / ``candidate``). Unresolved means
    ``resolved_at`` is NULL; only those block qualification downstream.
    """
    candidate_id = str(candidate_id)
    observed_since = store.first_observation()
    if observed_since is None:
        return _unavailable("INCIDENT_HISTORY_UNKNOWN:no_observations")
    linked: list[dict[str, Any]] = []
    for item in store.incidents(observed_since - timedelta(seconds=1)):
        row = item["row"]
        hit = _mentions_candidate(row, candidate_id)
        payloads: list[dict[str, Any]] = []
        for event in item["events"]:
            try:
                payload = json.loads(event["payload_json"])
            except (json.JSONDecodeError, TypeError):
                payload = {}
            if isinstance(payload, dict):
                payloads.append(payload)
                hit = hit or _mentions_candidate(payload, candidate_id)
        if not hit:
            continue
        resolved = row["resolved_at"]
        linked.append(
            {
                "id": int(row["id"]),
                "key": row["key"],
                "severity": row["severity"],
                "subsystem": row["subsystem"],
                "started_at": row["started_at"],
                "resolved_at": resolved,
                "unresolved": resolved is None,
            }
        )
    linked.sort(key=lambda r: r["id"])
    refs = tuple(f"INC-{r['id']:04d}" for r in linked if r["unresolved"])
    return {
        "status": "AVAILABLE",
        "candidate_id": candidate_id,
        "observed_since": observed_since.isoformat(),
        "linked": linked,
        "linked_count": len(linked),
        "unresolved_count": len(refs),
        "incident_refs": refs,
    }


def load_forward_trades(store_path: str | Path, candidate_id: str) -> dict[str, Any]:
    """Reuse the forward shadow checkpoint as the real-forward-trade source.

    Reads via ``ShadowStateStore`` (hash-verified; corruption raises fail-closed
    instead of returning guessed trades). A missing checkpoint is UNAVAILABLE.
    """
    from indodax_lab.paper.shadow_store import ShadowStateStore

    checkpoint = ShadowStateStore(Path(store_path)).load_checkpoint()
    if checkpoint is None:
        return _unavailable("FORWARD_TRADES_UNKNOWN:shadow_checkpoint_missing")
    raw = checkpoint.get("closed_trades", [])
    if not isinstance(raw, list):
        return _unavailable("FORWARD_TRADES_UNKNOWN:closed_trades_not_a_list")
    trades = [dict(t) for t in raw if isinstance(t, dict)]
    mine = _trades_for(str(candidate_id), trades)
    if not mine:
        return _unavailable("FORWARD_TRADES_UNKNOWN:no_closed_trades_for_candidate")
    return {"status": "AVAILABLE", "candidate_id": str(candidate_id), "trades": mine}


#: Fees in an agent store are what its virtual wallet paid under the simulated cost schedule
#: (configs/costs, `evidence_verified: false`), never venue fee evidence.
AGENT_FEE_SOURCE = "SHADOW_SIMULATED_SCHEDULE"


def agent_forward_trades(store_path: str | Path, candidate_id: str) -> dict[str, Any]:
    """Closed FORWARD round trips of one AgentFactory store, in the producers' trade shape.

    Read-only. A trade is a position opened (from flat) at or after the agent's first event and
    back to flat, one trade per closing sell; fees are the ledger's ``fee`` postings (the entry
    fee shared pro rata). As in ``paper.agent_evidence.forward_evidence`` (the Tournament's G3
    count), a trade whose entry or exit is on a catch-up bar (processed more than ``LIVE_BAR_AGE``
    after it closed, priced at the bar and not the live book) is left out and counted in
    ``catch_up_trades``. The store records neither a
    regime label nor an intended price, so those sections stay UNAVAILABLE downstream.
    """
    import sqlite3
    from contextlib import closing

    from indodax_lab.execution.simulator_venue import LIVE_BAR_AGE

    path = Path(store_path)
    if not path.exists():
        return _unavailable("FORWARD_TRADES_UNKNOWN:agent_store_missing")
    try:
        with closing(sqlite3.connect(f"file:{path.as_posix()}?mode=ro", uri=True)) as db:
            inbox = db.execute(
                "SELECT event_data_json, created_at_utc FROM events_inbox ORDER BY sequence_num"
            ).fetchall()
            txs = db.execute(
                "SELECT timestamp_utc, pair, base_qty_delta, postings_json "
                "FROM ledger_transactions ORDER BY sequence_num"
            ).fetchall()
    except sqlite3.Error as exc:
        return _unavailable(f"FORWARD_TRADES_UNKNOWN:agent_store_unreadable:{type(exc).__name__}")

    def at(text: Any) -> datetime | None:
        return _moment(str(text).replace("Z", "+00:00"))

    started = at(inbox[0][1]) if inbox else None
    if started is None:
        return _unavailable("FORWARD_TRADES_UNKNOWN:no_events")
    late = set()
    for data, processed in inbox:
        close_time = at(json.loads(data)["observation"]["close_time"])
        processed_at = at(processed)
        if close_time is None or processed_at is None:
            return _unavailable("FORWARD_TRADES_UNKNOWN:event_time_unreadable")
        if close_time >= started and processed_at - close_time > LIVE_BAR_AGE:
            late.add(close_time)
    trades: list[dict[str, Any]] = []
    catch_up = 0
    held, opened = Decimal(0), None
    for at_text, pair, qty_text, postings in txs:
        moment, qty = at(at_text), Decimal(qty_text)
        fee = sum(
            (Decimal(p["amount"]) for p in json.loads(postings) if p["account"] == "fee"),
            Decimal(0),
        )
        if held == 0 and qty > 0:
            opened = {"entry_ts": moment, "bought": Decimal(0), "buy_fee": Decimal(0)}
        held += qty
        if opened is None:
            continue
        if qty > 0:
            opened["bought"] += qty
            opened["buy_fee"] += fee
            continue
        # One trade per closing sell, as the Tournament counts them; the entry fee is shared
        # pro rata by the quantity each sell closes.
        entry = opened["entry_ts"]
        if entry is not None and entry >= started and qty < 0:
            if entry in late or moment in late:
                catch_up += 1
            else:
                trades.append({
                    "trade_id": f"{pair}:{entry.isoformat()}:{moment.isoformat()}",
                    "candidate_id": str(candidate_id),
                    "pair": pair,
                    "entry_ts": entry.isoformat(),
                    "exit_ts": moment.isoformat() if moment else None,
                    "buy_fee": str(opened["buy_fee"] * -qty / opened["bought"]),
                    "sell_fee": str(fee),
                })
        if held <= 0:
            held, opened = Decimal(0), None
    if not trades:
        out = _unavailable("FORWARD_TRADES_UNKNOWN:no_closed_forward_trades")
        out["catch_up_trades"] = catch_up
        return out
    return {
        "status": "AVAILABLE",
        "candidate_id": str(candidate_id),
        "trades": trades,
        "catch_up_trades": catch_up,
    }


def agent_qualification_evidence(store_path: str | Path, candidate_id: str) -> dict[str, Any]:
    """``build_qualification_evidence`` over one agent store's forward trades.

    Fee samples are labelled ``AGENT_FEE_SOURCE`` (simulated schedule, not venue evidence).
    """
    loaded = agent_forward_trades(store_path, candidate_id)
    evidence = build_qualification_evidence(candidate_id, closed_trades=loaded.get("trades", []))
    evidence["fee_samples"]["source"] = AGENT_FEE_SOURCE
    evidence["forward_trades_source"] = {
        "status": loaded["status"],
        "reason": loaded.get("reason"),
        "catch_up_trades": loaded.get("catch_up_trades"),
    }
    return evidence


def build_qualification_evidence(
    candidate_id: str,
    *,
    closed_trades: Sequence[Mapping[str, Any]] | None = None,
    forward_store_path: str | Path | None = None,
    incident_store: Any | None = None,
) -> dict[str, Any]:
    """Assemble the three evidence sections for one candidate.

    ``closed_trades`` wins when given; otherwise trades are loaded from the
    forward shadow checkpoint at ``forward_store_path``. Sections without data
    stay UNAVAILABLE with a named reason; nothing is defaulted.
    """
    trades: list[Mapping[str, Any]] = list(closed_trades or [])
    trades_status: dict[str, Any] | None = None
    if closed_trades is None and forward_store_path is not None:
        loaded = load_forward_trades(forward_store_path, candidate_id)
        trades_status = {"status": loaded["status"], "reason": loaded.get("reason")}
        trades = loaded.get("trades", [])
    window = forward_window_stats(candidate_id, trades)
    fees = fee_slippage_samples(candidate_id, trades)
    slippage = slippage_samples(candidate_id, trades)
    regimes = regime_coverage(candidate_id, trades)
    if incident_store is None:
        incidents: dict[str, Any] = _unavailable("INCIDENT_HISTORY_UNKNOWN:no_store")
    else:
        incidents = candidate_incident_history(candidate_id, incident_store)
    evidence = {
        "candidate_id": candidate_id,
        "forward_window": window,
        "fee_samples": fees,
        "slippage_samples": slippage,
        "regime_coverage": regimes,
        "incident_history": incidents,
    }
    if trades_status is not None:
        evidence["forward_trades_source"] = trades_status
    return evidence


def as_qualification_fields(evidence: Mapping[str, Any]) -> SimpleNamespace:
    """Project evidence onto the qualification-reader field shape.

    Unknown stays unknown: an UNAVAILABLE section projects to None, never 0
    (review 2.2/2.4 #1 — zeros would masquerade as measured clean history).
    ``qualified`` is deliberately left unset: evidence alone never declares
    a candidate qualified; the existing verdict owns that.
    """
    window = evidence.get("forward_window", {})
    incidents = evidence.get("incident_history", {})
    window_ok = window.get("status") == "AVAILABLE"
    return SimpleNamespace(
        elapsed_days=window.get("elapsed_days") if window_ok else None,
        closed_forward_trades=(
            window.get("closed_forward_trades") if window_ok else None
        ),
        incident_refs=tuple(incidents.get("incident_refs", ())),
        incidents_unknown=incidents.get("status") != "AVAILABLE",
        rejection_reasons=(),
    )


def check_qualification_with_evidence(decision: Any, evidence: Mapping[str, Any]) -> bool:
    """Qualification verdict with a producer-evidence cross-check.

    Reuses ``check_qualification_decision`` for the verdict, then fails closed
    twice: hidden incidents (observed but undeclared) block, and an UNKNOWN
    incident history blocks too (review 2.2/2.4 #3 — unknown incidents are
    not clean incidents; they never pass silently).
    """
    if not check_qualification_decision(decision):
        return False
    incidents = evidence.get("incident_history", {})
    if incidents.get("status") != "AVAILABLE":
        return False
    observed = set(incidents.get("incident_refs", ()))
    declared = set(getattr(decision, "incident_refs", ()))
    return not (observed - declared)
