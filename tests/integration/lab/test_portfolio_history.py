"""H3: the exact candidate set replayed on history through one shared-capital Portfolio Shadow.

Candidate runtimes only emit intents; the Portfolio Shadow sizes and fills them against one pool.
An exit needs exit state that only a fill can open, so the evaluator arms it from the shared book.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from decimal import Decimal
from pathlib import Path

from indodax_lab.backtest.costs import OrderSide
from indodax_lab.backtest.events import MarketBar
from indodax_lab.contracts.decision import SignalIntent
from indodax_lab.contracts.identity import ArtifactRef
from indodax_lab.paper.portfolio_history import (
    ExitArmedEvaluator,
    owner_policy,
    replay_portfolio,
)
from indodax_lab.paper.portfolio_shadow import PortfolioShadowManifest, PortfolioShadowService
from indodax_lab.runtime.candidate import CanonicalMarketEvent
from indodax_lab.runtime.exits import exit_decisions

T0 = datetime(2025, 1, 1, tzinfo=UTC)


def _event(pair: str, seq: int, close: str, low: str | None = None) -> CanonicalMarketEvent:
    end = T0 + timedelta(hours=seq)
    price = Decimal(close)
    return CanonicalMarketEvent(
        event_id=f"{pair}:{seq}",
        feed_id=f"feed:{pair}",
        sequence=seq,
        pair=pair,
        event_time=end,
        available_at=end,
        observation=MarketBar(
            pair=pair,
            open_time=end - timedelta(hours=1),
            close_time=end,
            open=price,
            high=price + 50,
            low=Decimal(low) if low else price - 50,
            close=price,
            base_volume=Decimal("1"),
            quote_volume=price,
        ),
    )


class _Runtime:
    """Buys once at `buy_on` (stop 200 below close); sells only what its exit state says."""

    plan_digest = "p" * 64
    candidate_digest = None

    def __init__(self, buy_on: int) -> None:
        self._buy_on = buy_on
        self.seen_exit_states = []

    def evaluate(self, event, state):
        bar = event.observation
        self.seen_exit_states.append(state.exit_state)
        intents = []
        if event.sequence == self._buy_on:
            intents.append(
                SignalIntent(
                    intent_id=f"buy-{bar.pair}-{event.sequence}",
                    decision_ts=event.event_time,
                    pair=bar.pair,
                    side=OrderSide.BUY,
                    desired_qty=Decimal("100"),
                    limit_price=bar.close,
                    stop_loss=bar.close - 200,
                    strategy_id="c02",
                )
            )
        for decision in exit_decisions(state.exit_state, bar):
            intents.append(
                SignalIntent(
                    intent_id=f"exit-{bar.pair}-{event.sequence}",
                    decision_ts=event.event_time,
                    pair=decision.pair,
                    side=OrderSide.SELL,
                    desired_qty=decision.qty,
                    limit_price=decision.price,
                    strategy_id=decision.strategy_id,
                )
            )
        return tuple(intents)


def test_the_candidate_set_trades_round_trips_on_one_shared_pool(tmp_path: Path) -> None:
    owners = {"eth_idr": "ETH-C02", "sol_idr": "SOL-C02"}
    eth, sol = _Runtime(buy_on=20), _Runtime(buy_on=20)
    evaluators = {
        "ETH-C02": ExitArmedEvaluator(eth, pair="eth_idr", owner_id="ETH-C02"),
        "SOL-C02": ExitArmedEvaluator(sol, pair="sol_idr", owner_id="SOL-C02"),
    }
    service = PortfolioShadowService(root=tmp_path / "ps", candidate_evaluators=evaluators)
    run = service.create(
        PortfolioShadowManifest(
            manifest_id="h3-test",
            candidate_refs=tuple(
                ArtifactRef(kind="candidate", id=owner, version="1", sha256=str(i) * 64)
                for i, owner in enumerate(sorted(owners.values()), start=1)
            ),
            initial_shared_cash=Decimal("500000"),
            allocation_policy=owner_policy(owners),
            namespace_id="ns-h3-test",
            max_mark_age_seconds=3600,
        )
    )
    events = [_event("eth_idr", s, "10000") for s in range(1, 22)]
    events += [_event("sol_idr", s, "20000") for s in range(1, 21)]
    events.append(_event("sol_idr", 21, "19750", low="19700"))  # SOL stop is hit

    # Collected long after the fact, SOL before ETH: replay must still follow market time.
    events = [
        e.model_copy(
            update={
                "event_time": e.event_time + timedelta(days=600 if e.pair == "eth_idr" else 300),
                "available_at": e.event_time + timedelta(days=600 if e.pair == "eth_idr" else 300),
            }
        )
        for e in events
    ]

    summary = replay_portfolio(service, run.run_id, events)
    assert summary["first_event"] == (T0 + timedelta(hours=1)).isoformat()
    assert summary["last_event"] == (T0 + timedelta(hours=21)).isoformat()

    report = service.reconcile(run.run_id)
    assert report.reconciled, report.findings
    held = {p["pair"]: Decimal(str(p["base_qty"])) for p in report.positions}
    assert held.get("eth_idr", Decimal("0")) > 0  # ETH entry filled, still open
    assert held.get("sol_idr", Decimal("0")) == 0  # SOL bought, then stopped out
    assert summary["fills"] == 3
    assert report.realized_pnl < 0  # the SOL round trip lost the stop distance plus fees
    # The ETH exit was armed from the fill: the runtime saw it on the next bar.
    armed = eth.seen_exit_states[-1].for_pair("eth_idr")
    assert armed is not None and armed.stop_loss == Decimal("9800")
    assert armed.strategy_id == "ETH-C02"
