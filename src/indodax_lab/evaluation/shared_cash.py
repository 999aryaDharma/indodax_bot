"""Shared-cash multi-pair runs of the cross-pair strategies C04 / C11 / C12 (ADR-016 slices 2-4).

Slice 1 (`runtime/multi_pair.py`) builds the causal cross-pair frame. This module executes it:

- **Slice 2, execution.** One pool and one ledger per run: the RW6-01 Portfolio Shadow under the
  Production allocation policy v1.2 (2 pair slots, 25% per pair, 50% deployed, IDR 4,000 risk
  per trade, daily brake, drawdown allowance). Same-timestamp intents are reserved atomically in
  the policy's stable order (priority, strategy id, intent id), exits before entries; one position
  per pair. Exits are the RP-02 trailing/breakeven state armed by the book's own fills.
- **Slice 3, manifest.** `SharedCashManifest(mode="shared_cash")` takes only a cross-pair
  strategy and at least two distinct IDR pairs; its identity is the canonical manifest (sorted
  pairs, strategy, capital, window, policy). Independent per-pair experiments are untouched.
- **Slice 4, evidence.** Per-pair counts and the aggregate are reported apart. All pairs are
  IDR-quoted (USDT pairs are refused, B5), so the aggregate is one unit; a metric with nothing to
  measure is UNAVAILABLE with a reason, never zero.

Strategies stay pure (frame in, intents out). Research only: no venue, no credentials.
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Callable, Mapping, Sequence
from datetime import datetime
from decimal import Decimal
from pathlib import Path
from types import SimpleNamespace
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, field_validator, model_validator

from indodax_lab.backtest.events import MarketBar
from indodax_lab.contracts.identity import ArtifactRef
from indodax_lab.paper.portfolio_history import ExitBook, owner_policy
from indodax_lab.paper.portfolio_shadow import PortfolioShadowManifest, PortfolioShadowService
from indodax_lab.runtime.multi_pair import DEFAULT_WINDOW_BARS, build_multi_pair_frame

POLICY = owner_policy({})
POLICY_ID = f"{POLICY.policy_id}@{POLICY.version}"


def _decide(strategy: str) -> Callable[[Any], list[Any]]:
    from indodax_lab.strategies.c04 import c04_decide
    from indodax_lab.strategies.c11 import c11_decide
    from indodax_lab.strategies.c12 import c12_decide

    return {"c04": c04_decide, "c11": c11_decide, "c12": c12_decide}[strategy]


class SharedCashManifest(BaseModel):
    """Slice 3: a multi-pair run on one shared pool (not N independent children)."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    mode: Literal["shared_cash"] = "shared_cash"
    name: str
    strategy: str
    datasets: tuple[tuple[str, ArtifactRef], ...]
    capital: Decimal = Decimal("500000")
    start: datetime | None = None
    policy_id: str = POLICY_ID

    @field_validator("strategy")
    @classmethod
    def _cross_pair(cls, value: str) -> str:
        if value not in ("c04", "c11", "c12"):
            raise ValueError(f"NOT_A_CROSS_PAIR_STRATEGY:{value}")
        return value

    @field_validator("capital", mode="before")
    @classmethod
    def _capital(cls, value: Any) -> Decimal:
        dec = Decimal(str(value))
        if not dec.is_finite() or dec <= 0:
            raise ValueError("CAPITAL_MUST_BE_POSITIVE")
        return dec

    @model_validator(mode="after")
    def _pairs(self) -> SharedCashManifest:
        pairs = [pair for pair, _ in self.datasets]
        if len(pairs) != len(set(pairs)):
            raise ValueError("DUPLICATE_PAIR")
        if len(pairs) < 2:
            raise ValueError("AT_LEAST_TWO_PAIRS: a cross-pair strategy ranks several pairs")
        if any(not pair.endswith("_idr") for pair in pairs):
            raise ValueError("IDR_PAIRS_ONLY: no time-valid FX valuation exists (B5)")
        if self.policy_id != POLICY_ID:
            raise ValueError(f"UNKNOWN_POLICY:{self.policy_id}")
        # Canonical order: the identity never depends on how the caller listed the pairs.
        object.__setattr__(self, "datasets", tuple(sorted(self.datasets, key=lambda d: d[0])))
        return self

    @property
    def pairs(self) -> tuple[str, ...]:
        return tuple(pair for pair, _ in self.datasets)

    @property
    def digest(self) -> str:
        canon = json.dumps(self.model_dump(mode="json"), sort_keys=True, separators=(",", ":"))
        return hashlib.sha256(canon.encode("utf-8")).hexdigest()

    @property
    def run_id(self) -> str:
        return "sc_" + self.digest[:16]


def run_shared_cash(
    manifest: SharedCashManifest,
    bars_by_pair: Mapping[str, Sequence[MarketBar]],
    *,
    root: Path | str,
) -> dict[str, Any]:
    """Slice 2 + 4: replay the strategy on one pool; return per-pair and aggregate evidence."""
    missing = [pair for pair in manifest.pairs if pair not in bars_by_pair]
    if missing:
        raise ValueError(f"PAIR_BARS_MISSING:{','.join(missing)}")
    owner = manifest.strategy.upper()
    run_id = manifest.run_id
    service = PortfolioShadowService(root=Path(root) / run_id)
    run = service.create(
        PortfolioShadowManifest(
            manifest_id=run_id,
            candidate_refs=(
                ArtifactRef(kind="strategy", id=owner, version="1", sha256=manifest.digest),
            ),
            initial_shared_cash=manifest.capital,
            allocation_policy=owner_policy({pair: owner for pair in manifest.pairs}),
            namespace_id=f"ns-{run_id}",
            max_mark_age_seconds=3600,  # hourly bars: a mark is current for one bar interval
        )
    )
    decide = _decide(manifest.strategy)
    book = ExitBook(owner)
    by_time: dict[datetime, dict[str, MarketBar]] = {}
    for pair in manifest.pairs:
        for bar in bars_by_pair[pair]:
            if bar.is_closed and (manifest.start is None or bar.close_time >= manifest.start):
                by_time.setdefault(bar.close_time, {})[pair] = bar
    windows: dict[str, list[MarketBar]] = {pair: [] for pair in manifest.pairs}
    per_pair = {pair: {"entry_fills": 0, "exit_fills": 0, "bars": 0} for pair in manifest.pairs}
    rejections: dict[str, int] = {}
    closed, min_cash, max_slots = 0, manifest.capital, 0
    digest = hashlib.sha256()
    for sequence, moment in enumerate(sorted(by_time), start=1):
        bars = by_time[moment]
        state = service.portfolio_state(run.run_id)
        event_id = f"{run_id}:{moment.isoformat()}"
        intents = []
        for pair, bar in sorted(bars.items()):
            book.reconcile(state, pair)
            intents.extend(book.exit_intents(event_id, moment, bar))
            windows[pair] = [*windows[pair], bar][-(DEFAULT_WINDOW_BARS + 1) :]
            per_pair[pair]["bars"] += 1
        frame = build_multi_pair_frame(
            {pair: windows[pair] for pair in manifest.pairs},
            moment,
            available_cash_idr=state.available_cash,
        ).frame
        if frame.eligible_pairs:
            for raw in decide(frame):
                entry = raw.model_copy(
                    update={"strategy_id": owner, "intent_id": f"{event_id}:{raw.intent_id}"}
                )
                book.remember(entry, windows[entry.pair])
                intents.append(entry)
        before = {p.pair: p.base_qty for p in state.positions}
        assessments, _step = service.process_intents(
            intents,
            event=SimpleNamespace(
                event_id=event_id,
                feed_id=run_id,
                sequence=sequence,
                available_at=moment,
                event_time=moment,
            ),
            mark_prices={pair: bar.close for pair, bar in bars.items()},
            run_id=run.run_id,
        )
        after_state = service.portfolio_state(run.run_id)
        after = {p.pair: p.base_qty for p in after_state.positions}
        for pair in manifest.pairs:
            was, now = before.get(pair, Decimal("0")), after.get(pair, Decimal("0"))
            if now > was:
                per_pair[pair]["entry_fills"] += 1
            elif now < was:
                per_pair[pair]["exit_fills"] += 1
                closed += 1 if now == 0 else 0
        for assessment in assessments:
            if not assessment.approved:
                rejections[assessment.reason_code] = rejections.get(assessment.reason_code, 0) + 1
            digest.update(assessment.model_dump_json().encode("utf-8"))
        for bar in bars.values():
            book.advance(bar)
        min_cash = min(min_cash, after_state.cash_balance)
        max_slots = max(max_slots, sum(1 for qty in after.values() if qty > 0))

    final = service.get_run(run.run_id)
    report = service.reconcile(run.run_id)
    state = service.portfolio_state(run.run_id)
    marks = dict(state.mark_prices)
    held = {p.pair: p.base_qty for p in state.positions if p.base_qty > 0}
    equity = state.cash_balance + sum(
        (qty * marks[pair] for pair, qty in held.items()), Decimal("0")
    )
    aggregate = {
        "currency": "IDR",
        "initial_cash": str(manifest.capital),
        "ending_cash": str(state.cash_balance),
        "ending_equity_marked": str(equity),
        "open_positions": {pair: str(qty) for pair, qty in sorted(held.items())},
        "entry_fills": sum(row["entry_fills"] for row in per_pair.values()),
        "exit_fills": sum(row["exit_fills"] for row in per_pair.values()),
        "closed_round_trips": closed,
        "realized_pnl": (
            {"status": "AVAILABLE", "value": str(final.realized_pnl), "basis": "ESTIMATED_FEES"}
            if closed
            else {"status": "UNAVAILABLE", "reason": "NO_CLOSED_TRADES"}
        ),
        "min_cash": str(min_cash),
        "max_occupied_pairs": max_slots,
        "rejections": dict(sorted(rejections.items())),
        "reconciled": report.reconciled,
        "findings": list(report.findings),
    }
    evidence_digest = hashlib.sha256(
        digest.hexdigest().encode("utf-8")
        + json.dumps(aggregate, sort_keys=True).encode("utf-8")
    ).hexdigest()
    return {
        "run_id": run_id,
        "status": "SUCCESS",
        "manifest": manifest.model_dump(mode="json"),
        "policy": POLICY_ID,
        "fees": "ESTIMATED: Portfolio Shadow reserves 0.3%; the real schedule is unverified (D1)",
        "pairs": per_pair,
        "aggregate": aggregate,
        "evidence_digest": evidence_digest,
    }


__all__ = ["POLICY_ID", "SharedCashManifest", "run_shared_cash"]
