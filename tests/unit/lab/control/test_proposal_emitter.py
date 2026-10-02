"""Turning a strategy's entry intent into a plan-bearing approval proposal."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from decimal import Decimal
from types import SimpleNamespace

from indodax_lab.backtest.costs import OrderSide
from indodax_lab.contracts.decision import SignalIntent
from indodax_lab.control.approval import ManualApprovalStore
from indodax_lab.control.approval_telegram import format_approval_message
from indodax_lab.control.proposal_emitter import ProposalEmitter, agent_kind_for_pipeline

NOW = datetime(2026, 10, 2, 3, 0, tzinfo=UTC)


def intent(**overrides) -> SignalIntent:
    base = {
        "intent_id": "i-1",
        "decision_ts": NOW,
        "pair": "btc_idr",
        "side": OrderSide.BUY,
        "desired_qty": Decimal("0.01"),
        "limit_price": Decimal("1000000000"),
        "stop_loss": Decimal("980000000"),
        "take_profit": Decimal("1040000000"),
        "strategy_id": "C07",
    }
    return SignalIntent(**{**base, **overrides})


def emitter(store=None, **kw) -> tuple[ProposalEmitter, ManualApprovalStore]:
    store = store or ManualApprovalStore()
    return ProposalEmitter(store, clock=lambda: NOW, **kw), store


def test_an_entry_with_a_stop_becomes_a_pending_proposal_with_its_plan() -> None:
    em, store = emitter()
    result = em.emit([intent()], agent_kind="TA+ML", rationale=("RSI 28", "ML p(up)=0.64"))

    [proposal] = result.proposals
    assert proposal.plan is not None
    assert proposal.plan.strategy_id == "C07" and proposal.plan.agent_kind == "TA+ML"
    assert proposal.plan.stop_loss == Decimal("980000000")
    assert proposal.plan.take_profit == Decimal("1040000000")
    assert proposal.plan.rationale == ("RSI 28", "ML p(up)=0.64")
    assert proposal.expires_at == NOW + timedelta(seconds=600)
    assert store.get(proposal.proposal_id) is not None


def test_the_proposal_renders_as_a_complete_telegram_message() -> None:
    em, _ = emitter()
    [proposal] = em.emit([intent()], agent_kind="TA", rationale=("setup",)).proposals
    text = format_approval_message(proposal, now=NOW)
    assert "980.000.000" in text and "1.040.000.000" in text and "C07" in text


def test_an_entry_without_a_stop_loss_is_not_proposed() -> None:
    em, store = emitter()
    result = em.emit([intent(stop_loss=None)], agent_kind="TA", rationale=())
    assert result.proposals == () and store.get_all() == ()
    assert result.skipped == (("i-1", "STOP_LOSS_REQUIRED"),)


def test_a_market_intent_uses_the_reference_price_or_is_skipped() -> None:
    em, _ = emitter()
    market = intent(limit_price=None, stop_loss=Decimal("990000000"))
    skipped = em.emit([market], agent_kind="TA", rationale=())
    assert skipped.skipped == (("i-1", "ENTRY_PRICE_UNAVAILABLE"),)

    em2, _ = emitter()
    [proposal] = em2.emit(
        [market], agent_kind="TA", rationale=(), reference_price=Decimal("1000000000")
    ).proposals
    assert proposal.plan.entry_price == Decimal("1000000000")
    assert proposal.order.limit_price == Decimal("1000000000")


def test_exits_never_enter_the_approval_flow() -> None:
    em, store = emitter()
    result = em.emit(
        [intent(side=OrderSide.SELL, stop_loss=None, take_profit=None)],
        agent_kind="TA",
        rationale=(),
    )
    assert result.skipped == (("i-1", "EXIT_NOT_PROPOSED"),) and store.get_all() == ()


def test_a_stop_on_the_wrong_side_is_skipped_with_the_plan_reason() -> None:
    em, _ = emitter()
    result = em.emit([intent(stop_loss=Decimal("1010000000"))], agent_kind="TA", rationale=())
    assert result.skipped == (("i-1", "TRADE_PLAN_STOP_ON_WRONG_SIDE"),)


def test_emitting_the_same_intent_twice_creates_one_proposal() -> None:
    em, store = emitter()
    em.emit([intent()], agent_kind="TA", rationale=())
    again = em.emit([intent()], agent_kind="TA", rationale=())
    assert len(store.get_all()) == 1
    assert again.skipped == (("i-1", "ALREADY_PROPOSED"),)


def test_a_restart_does_not_duplicate_because_dedupe_reads_the_store() -> None:
    em, store = emitter()
    em.emit([intent()], agent_kind="TA", rationale=())
    fresh, _ = emitter(store)
    assert fresh.emit([intent()], agent_kind="TA", rationale=()).skipped == (
        ("i-1", "ALREADY_PROPOSED"),
    )


def test_agent_kind_is_derived_from_the_pipeline_nodes() -> None:
    def pipeline(*kinds: str):
        return SimpleNamespace(nodes=[SimpleNamespace(kind=k) for k in kinds])

    assert agent_kind_for_pipeline(pipeline("ta", "execution_policy")) == "TA"
    assert agent_kind_for_pipeline(pipeline("ta", "ml")) == "TA+ML"
    assert agent_kind_for_pipeline(pipeline("ta", "dl")) == "TA+DL"
    assert agent_kind_for_pipeline(pipeline("dl", "ta", "ml", "ensemble")) == "TA+ML+DL"
    assert agent_kind_for_pipeline(pipeline("ml")) is None  # no TA node: not one of the four
