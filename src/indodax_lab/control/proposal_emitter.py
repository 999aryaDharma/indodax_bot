"""Strategy entry intents -> approval proposals that carry the agent's own trade plan.

Only *entries* with a stop loss are proposed. Exits are governed by the candidate's exit rules, and
an entry without a stop is skipped (and reported), never proposed with an invented one. The
proposal's order id is derived from the intent id, so re-emitting an intent (or restarting) cannot
create a second proposal.
"""

from __future__ import annotations

from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from decimal import Decimal
from typing import Any, get_args

from indodax_lab.backtest.costs import OrderSide
from indodax_lab.contracts.decision import SignalIntent
from indodax_lab.control.approval import (
    AgentKind,
    ManualApprovalStore,
    PendingProposal,
    TradePlan,
)
from indodax_lab.execution.oms import OmsStateMachine

DEFAULT_TTL_SECONDS = 600


@dataclass(frozen=True)
class EmitResult:
    proposals: tuple[PendingProposal, ...]
    skipped: tuple[tuple[str, str], ...]


def agent_kind_for_pipeline(pipeline: Any) -> AgentKind | None:
    """TA / TA+ML / TA+DL / TA+ML+DL from the pipeline's node kinds; None if there is no TA node."""
    kinds = {node.kind for node in pipeline.nodes}
    if "ta" not in kinds:
        return None
    suffix = "".join(f"+{name.upper()}" for name in ("ml", "dl") if name in kinds)
    kind = f"TA{suffix}"
    return kind if kind in get_args(AgentKind) else None  # type: ignore[return-value]


def _order_id(intent_id: str) -> str:
    return f"intent-{intent_id}"


class ProposalEmitter:
    def __init__(
        self,
        store: ManualApprovalStore,
        *,
        clock: Callable[[], datetime] = lambda: datetime.now(UTC),
        ttl_seconds: int = DEFAULT_TTL_SECONDS,
    ) -> None:
        self._store = store
        self._clock = clock
        self._ttl = ttl_seconds

    def _already(self, intent_id: str) -> bool:
        wanted = _order_id(intent_id)
        return any(p.order.internal_order_id == wanted for p in self._store.get_all())

    def emit(
        self,
        intents: Sequence[SignalIntent],
        *,
        agent_kind: AgentKind,
        rationale: Sequence[str],
        reference_price: Decimal | None = None,
    ) -> EmitResult:
        now = self._clock()
        proposals: list[PendingProposal] = []
        skipped: list[tuple[str, str]] = []
        for intent in intents:
            reason = self._skip_reason(intent, reference_price)
            if reason is not None:
                skipped.append((intent.intent_id, reason))
                continue
            entry = intent.limit_price or reference_price
            order = OmsStateMachine.create(
                internal_order_id=_order_id(intent.intent_id),
                client_order_id=f"c-{intent.intent_id}",
                pair=intent.pair,
                side=intent.side,
                desired_qty=intent.desired_qty,
                limit_price=entry,
                created_at=now,
            )
            plan = TradePlan(
                strategy_id=intent.strategy_id,
                agent_kind=agent_kind,
                entry_price=entry,
                stop_loss=intent.stop_loss,
                take_profit=intent.take_profit,
                rationale=tuple(rationale),
                signal_at=intent.decision_ts,
            )
            try:
                proposals.append(
                    self._store.propose(order, at=now, ttl_seconds=self._ttl, plan=plan)
                )
            except ValueError as exc:
                skipped.append((intent.intent_id, str(exc).split(":", 1)[0]))
        return EmitResult(proposals=tuple(proposals), skipped=tuple(skipped))

    def _skip_reason(self, intent: SignalIntent, reference_price: Decimal | None) -> str | None:
        side = str(getattr(intent.side, "value", intent.side)).lower()
        if side != OrderSide.BUY.value.lower():
            return "EXIT_NOT_PROPOSED"
        if self._already(intent.intent_id):
            return "ALREADY_PROPOSED"
        if intent.stop_loss is None:
            return "STOP_LOSS_REQUIRED"
        if intent.limit_price is None and reference_price is None:
            return "ENTRY_PRICE_UNAVAILABLE"
        return None
