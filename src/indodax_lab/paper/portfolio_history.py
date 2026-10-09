"""H3: replay the exact candidate set through one shared-capital Portfolio Shadow on history.

The Portfolio Shadow (RW6-01) sizes, arbitrates and fills intents against one pool under the
Production allocation policy; a candidate runtime only emits intents. A candidate's exits need
exit state that only a fill can open, so `ExitArmedEvaluator` keeps it the way the kernel does:

- the runtime decides on the event bar with the exit state as of the previous bar;
- an entry the shared book actually filled arms the RP-02 trailing/breakeven state from the
  entry's stop and target and the ATR(14) at its decision bar;
- a position the book no longer holds (or holds less of) shrinks or clears the exit state;
- the exit state advances once per new closed bar of the candidate's pair.

Intents are re-labelled with the candidate's portfolio owner id, because the Portfolio Shadow
arbitrates and attributes by owner; intent ids and prices are untouched. Research only: no venue,
no credentials, no Production state, nothing activated.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from decimal import Decimal
from typing import Any

from indodax_lab.backtest.costs import OrderSide
from indodax_lab.contracts.decision import SignalIntent
from indodax_lab.paper.portfolio_shadow import PortfolioShadowService
from indodax_lab.portfolio.allocation import AllocationPolicy
from indodax_lab.portfolio.constructor import PortfolioState
from indodax_lab.runtime.candidate import FeatureState, RuntimeState, feature_state_digest
from indodax_lab.runtime.exits import ExitState, advance_exit_state, open_position
from indodax_lab.runtime.kernel import entry_atr

#: Closed bars kept per candidate; the same causal window the kernel keeps by default.
WINDOW_BARS = 50


def owner_policy(owners: Mapping[str, str]) -> AllocationPolicy:
    """Production allocation policy (Risk Policy v1.2 defaults) with one owner per pair.

    The limits are the owner-decided Risk Policy v1.2 values (PRODUCTION-RISK-POLICY-V1.md,
    J6-RESOLUTIONS v1.2); the qualified / reviewed flags record those decisions and activate
    nothing: a Portfolio Shadow has no venue.
    """
    return AllocationPolicy(
        policy_id="production-risk-policy-v1",
        version="1.2",
        pair_owners=tuple(sorted(owners.items())),
        strategy_priorities=tuple((owner, 0) for owner in sorted(owners.values())),
        is_qualified=True,
        cash_flow_rule_reviewed=True,
    )


class ExitBook:
    """Exit state of one portfolio owner, armed and shrunk by what the shared book holds."""

    def __init__(self, owner_id: str) -> None:
        self.owner = owner_id
        self.exits = ExitState()
        self._entries: dict[str, tuple[SignalIntent, Decimal | None]] = {}

    def remember(self, intent: SignalIntent, window: Sequence[Any]) -> None:
        """An entry just emitted: arm its exit from this intent if the book fills it."""
        if intent.side == OrderSide.BUY:
            self._entries[intent.pair] = (intent, entry_atr(window))

    def reconcile(self, state: PortfolioState, pair: str) -> None:
        position = state.positions_by_pair.get(pair)
        held = position.base_qty if position is not None else Decimal("0")
        current = self.exits.for_pair(pair)
        others = tuple(p for p in self.exits.positions if p.pair != pair)
        if held <= 0:
            self.exits = ExitState(positions=others)
            self._entries.pop(pair, None)
        elif current is not None:
            if current.qty != held:
                shrunk = current.model_copy(update={"qty": held})
                self.exits = ExitState(positions=(*others, shrunk))
        elif pair in self._entries:
            intent, atr = self._entries[pair]
            if intent.stop_loss is not None and atr is not None and intent.limit_price:
                self.exits = open_position(
                    self.exits,
                    pair=pair,
                    strategy_id=self.owner,
                    entry_price=Decimal(str(intent.limit_price)),
                    entry_atr=atr,
                    stop_loss=intent.stop_loss,
                    take_profit=intent.take_profit,
                    qty=held,
                )

    def exit_intents(self, event_id: str, decision_ts: Any, bar: Any) -> list[SignalIntent]:
        """Stop-first SELL intents for ``bar`` from the exit state as of the previous bar."""
        from indodax_lab.runtime.exits import exit_decisions

        return [
            SignalIntent(
                intent_id=f"exit:{event_id}:{decision.pair}",
                decision_ts=decision_ts,
                pair=decision.pair,
                side=OrderSide.SELL,
                desired_qty=decision.qty,
                limit_price=decision.price,
                strategy_id=self.owner,
            )
            for decision in exit_decisions(self.exits, bar)
        ]

    def advance(self, bar: Any) -> None:
        self.exits = advance_exit_state(self.exits, bar)


class ExitArmedEvaluator:
    """`CandidateEvaluator` for one candidate on one pair, with exit state armed by fills."""

    def __init__(
        self, runtime: Any, *, pair: str, owner_id: str, window_bars: int = WINDOW_BARS
    ) -> None:
        self._runtime = runtime
        self._pair = pair
        self._owner = owner_id
        self._window_bars = window_bars
        self._bars: list[Any] = []
        self._book = ExitBook(owner_id)

    def __call__(self, event: Any, state: PortfolioState) -> list[SignalIntent]:
        if event.pair != self._pair:
            return []
        self._book.reconcile(state, self._pair)
        runtime_state = RuntimeState(
            runtime_plan_digest=self._runtime.plan_digest,
            candidate_digest=self._runtime.candidate_digest,
            feature_state=FeatureState(
                bars=tuple(self._bars), digest=feature_state_digest(self._bars)
            ),
            exit_state=self._book.exits,
        )
        intents = [
            intent.model_copy(update={"strategy_id": self._owner})
            for intent in self._runtime.evaluate(event, runtime_state)
        ]
        bar = event.observation
        self._bars = [*self._bars, bar][-self._window_bars :]
        for intent in intents:
            self._book.remember(intent, self._bars)
        self._book.advance(bar)
        return intents


def replay_portfolio(
    service: PortfolioShadowService, run_id: str, events: Sequence[Any]
) -> dict[str, Any]:
    """Feed closed-bar events in market-time order; each event marks its own pair at its close.

    History is replayed with each candle available at its close (the venue publishes it then): a
    dataset's event_time / available_at is when we collected it, which would put two years of
    bars on one day and order pairs by collection instead of by market time.
    """
    ordered = sorted(
        (
            e.model_copy(
                update={
                    "event_time": e.observation.close_time,
                    "available_at": e.observation.close_time,
                }
            )
            for e in events
        ),
        key=lambda e: (e.event_time, e.pair, e.sequence),
    )
    last_marks: dict[str, Decimal] = {}
    for event in ordered:
        last_marks[event.pair] = event.observation.close
        service.process(event, run_id=run_id, mark_prices={event.pair: event.observation.close})
    with service._lock:  # noqa: SLF001 - read-only count of the run's own journal
        row = service._conn.execute(  # noqa: SLF001
            "SELECT COUNT(*) FROM journal WHERE run_id = ? AND kind = 'FILL'", (run_id,)
        ).fetchone()
        fills = int(row[0])
    return {
        "events": len(ordered),
        "fills": fills,
        "first_event": ordered[0].event_time.isoformat() if ordered else None,
        "last_event": ordered[-1].event_time.isoformat() if ordered else None,
        "last_marks": {pair: str(price) for pair, price in sorted(last_marks.items())},
    }


__all__ = ["WINDOW_BARS", "ExitArmedEvaluator", "ExitBook", "owner_policy", "replay_portfolio"]
