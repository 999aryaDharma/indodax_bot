"""Trade plans on approval proposals and the Telegram approval bridge."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from decimal import Decimal
from pathlib import Path

import pytest

from indodax_lab.backtest.costs import OrderSide
from indodax_lab.control.approval import (
    ManualApprovalStore,
    ProposalStatus,
    TradePlan,
)
from indodax_lab.control.approval_telegram import (
    ApprovalTelegramBridge,
    format_approval_message,
)
from indodax_lab.execution.oms import OmsStateMachine

NOW = datetime(2026, 10, 2, 3, 0, tzinfo=UTC)  # 11:00 WITA
SECRET = b"approval-signing-secret"


def _order(side=OrderSide.BUY, price="1000000000", qty="0.01", ident="o1"):
    return OmsStateMachine.create(
        internal_order_id=ident,
        client_order_id=f"c-{ident}",
        pair="btc_idr",
        side=side,
        desired_qty=Decimal(qty),
        limit_price=Decimal(price),
        created_at=NOW,
    )


def _plan(**overrides) -> TradePlan:
    base = {
        "strategy_id": "s-breakout-1",
        "agent_kind": "TA+ML",
        "entry_price": Decimal("1000000000"),
        "stop_loss": Decimal("980000000"),
        "take_profit": Decimal("1040000000"),
        "rationale": ("Breakout above 4h range", "ML p(up)=0.64"),
        "signal_at": NOW,
    }
    return TradePlan(**{**base, **overrides})


class FakeTransport:
    def __init__(self) -> None:
        self.sent: list[dict] = []
        self.answers: list[tuple[str, str]] = []
        self.edits: list[dict] = []

    def send_message(self, chat_id, text, reply_markup=None, parse_mode="HTML"):
        self.sent.append({"chat_id": str(chat_id), "text": text, "reply_markup": reply_markup})
        return {"message_id": 100 + len(self.sent)}

    def answer_callback(self, callback_id, text):
        self.answers.append((callback_id, text))

    def edit_message(self, chat_id, message_id, text):
        self.edits.append({"chat_id": str(chat_id), "message_id": message_id, "text": text})


# ---- trade plan ---------------------------------------------------------------------------


def test_plan_is_stored_with_the_proposal_and_survives_a_reload(tmp_path: Path) -> None:
    path = tmp_path / "approvals.json"
    store = ManualApprovalStore(persistence_path=path)
    proposal = store.propose(_order(), at=NOW, plan=_plan())

    reloaded = ManualApprovalStore(persistence_path=path).get(proposal.proposal_id)
    assert reloaded is not None and reloaded.plan is not None
    assert reloaded.plan.strategy_id == "s-breakout-1"
    assert reloaded.plan.stop_loss == Decimal("980000000")


def test_a_plan_is_optional_so_existing_proposals_still_load(tmp_path: Path) -> None:
    store = ManualApprovalStore(persistence_path=tmp_path / "a.json")
    proposal = store.propose(_order(), at=NOW)
    assert proposal.plan is None


def test_stop_loss_must_sit_on_the_losing_side_of_entry() -> None:
    store = ManualApprovalStore()
    with pytest.raises(ValueError, match="TRADE_PLAN_STOP_ON_WRONG_SIDE"):
        store.propose(_order(), at=NOW, plan=_plan(stop_loss=Decimal("1010000000")))
    with pytest.raises(ValueError, match="TRADE_PLAN_TARGET_ON_WRONG_SIDE"):
        store.propose(_order(), at=NOW, plan=_plan(take_profit=Decimal("990000000")))
    # SELL (short exit) mirrors it
    sell = _order(side=OrderSide.SELL, ident="o2")
    store.propose(
        sell,
        at=NOW,
        plan=_plan(stop_loss=Decimal("1020000000"), take_profit=Decimal("960000000")),
    )


def test_plan_entry_must_match_the_order_limit_price() -> None:
    store = ManualApprovalStore()
    with pytest.raises(ValueError, match="TRADE_PLAN_ENTRY_MISMATCH"):
        store.propose(_order(), at=NOW, plan=_plan(entry_price=Decimal("999000000")))


def test_plan_derives_risk_and_reward_without_storing_them() -> None:
    plan = _plan()
    assert plan.risk_per_unit == Decimal("20000000")
    assert plan.reward_per_unit == Decimal("40000000")
    assert plan.reward_risk == Decimal("2")
    assert _plan(take_profit=None).reward_risk is None


# ---- message ------------------------------------------------------------------------------


def test_message_carries_everything_needed_to_decide() -> None:
    store = ManualApprovalStore()
    proposal = store.propose(_order(), at=NOW, plan=_plan(), ttl_seconds=600)
    text = format_approval_message(proposal, now=NOW)

    for needle in (
        "BTC/IDR",
        "BELI",
        "s-breakout-1",
        "TA+ML",
        "1.000.000.000",  # entry
        "980.000.000",  # stop loss
        "1.040.000.000",  # take profit
        "-2,00%",  # stop distance
        "+4,00%",  # target distance
        "200.000",  # risk in IDR: 20,000,000 x 0.01
        "1 : 2",  # reward:risk
        "Breakout above 4h range",
        "ML p(up)=0.64",
        "11:10 WITA",  # expiry, shown in the operator's timezone
        proposal.proposal_id,
    ):
        assert needle in text, needle


def test_message_escapes_untrusted_text_and_flags_sandbox() -> None:
    store = ManualApprovalStore()
    plan = _plan(rationale=("<b>owned</b> & <script>",))
    proposal = store.propose(_order(), at=NOW, plan=plan)
    text = format_approval_message(proposal, now=NOW, sandbox=True)
    assert "<b>owned</b>" not in text and "&lt;b&gt;owned&lt;/b&gt;" in text
    assert "SANDBOX" in text


def test_message_without_a_plan_says_the_plan_is_missing_instead_of_guessing() -> None:
    proposal = ManualApprovalStore().propose(_order(), at=NOW)
    text = format_approval_message(proposal, now=NOW)
    assert "TIDAK TERSEDIA" in text
    assert "Stop loss" in text


# ---- bridge -------------------------------------------------------------------------------


def _bridge(store, transport, **kw):
    return ApprovalTelegramBridge(
        store,
        transport,
        allowed_chat_ids=["111"],
        allowed_user_ids=["111"],
        bot_token="123456789:" + "A" * 35,
        clock=lambda: NOW + timedelta(seconds=30),
        **kw,
    )


def _callback(data: str, *, user="111", chat="111", cid="cb-1", message_id=101) -> dict:
    return {
        "update_id": 1,
        "callback_query": {
            "id": cid,
            "from": {"id": int(user)},
            "data": data,
            "message": {"message_id": message_id, "chat": {"id": int(chat)}},
        },
    }


def test_new_proposals_are_sent_once_with_decision_buttons() -> None:
    store, transport = ManualApprovalStore(), FakeTransport()
    proposal = store.propose(_order(), at=NOW, plan=_plan())
    bridge = _bridge(store, transport)

    bridge.notify_pending()
    bridge.notify_pending()  # no duplicate

    assert len(transport.sent) == 1
    message = transport.sent[0]
    assert message["chat_id"] == "111"
    buttons = [b for row in message["reply_markup"]["inline_keyboard"] for b in row]
    assert {b["callback_data"] for b in buttons} == {
        f"apr:{proposal.proposal_id}:a",
        f"apr:{proposal.proposal_id}:r",
    }


def test_the_bot_token_never_appears_in_a_sent_message() -> None:
    store, transport = ManualApprovalStore(), FakeTransport()
    token = "123456789:" + "A" * 35
    store.propose(_order(), at=NOW, plan=_plan(rationale=(f"leak {token}",)))
    _bridge(store, transport).notify_pending()
    assert token not in transport.sent[0]["text"]


def test_approve_from_an_allowed_user_decides_through_the_store() -> None:
    store, transport = ManualApprovalStore(signing_secret=SECRET), FakeTransport()
    proposal = store.propose(_order(), at=NOW, plan=_plan())
    bridge = _bridge(store, transport, signing_secret=SECRET)

    bridge.handle_update(_callback(f"apr:{proposal.proposal_id}:a"))

    decided = store.get(proposal.proposal_id)
    assert decided is not None
    assert decided.status == ProposalStatus.APPROVED
    assert decided.decided_by == "telegram:111"
    assert transport.answers and "disetujui" in transport.answers[0][1].lower()
    assert transport.edits and "DISETUJUI" in transport.edits[0]["text"]


def test_reject_records_a_rejection() -> None:
    store, transport = ManualApprovalStore(), FakeTransport()
    proposal = store.propose(_order(), at=NOW, plan=_plan())
    _bridge(store, transport).handle_update(_callback(f"apr:{proposal.proposal_id}:r"))
    assert store.get(proposal.proposal_id).status == ProposalStatus.REJECTED


@pytest.mark.parametrize("user,chat", [("999", "111"), ("111", "999"), ("999", "999")])
def test_unknown_users_or_chats_cannot_decide_and_learn_nothing(user, chat) -> None:
    store, transport = ManualApprovalStore(), FakeTransport()
    proposal = store.propose(_order(), at=NOW, plan=_plan())
    _bridge(store, transport).handle_update(
        _callback(f"apr:{proposal.proposal_id}:a", user=user, chat=chat)
    )
    assert store.get(proposal.proposal_id).status == ProposalStatus.PENDING
    assert transport.edits == []
    assert proposal.proposal_id not in " ".join(text for _, text in transport.answers)


def test_replaying_the_same_callback_is_harmless() -> None:
    store, transport = ManualApprovalStore(signing_secret=SECRET), FakeTransport()
    proposal = store.propose(_order(), at=NOW, plan=_plan())
    bridge = _bridge(store, transport, signing_secret=SECRET)
    update = _callback(f"apr:{proposal.proposal_id}:a")
    bridge.handle_update(update)
    bridge.handle_update(update)
    assert store.get(proposal.proposal_id).status == ProposalStatus.APPROVED
    assert "sudah" in transport.answers[-1][1].lower()


def test_an_expired_proposal_cannot_be_approved_late() -> None:
    store, transport = ManualApprovalStore(), FakeTransport()
    proposal = store.propose(_order(), at=NOW, plan=_plan(), ttl_seconds=10)
    _bridge(store, transport).handle_update(_callback(f"apr:{proposal.proposal_id}:a"))
    assert store.get(proposal.proposal_id).status == ProposalStatus.EXPIRED
    assert "kedaluwarsa" in transport.answers[-1][1].lower()


def test_malformed_callback_data_is_ignored() -> None:
    store, transport = ManualApprovalStore(), FakeTransport()
    proposal = store.propose(_order(), at=NOW, plan=_plan())
    bridge = _bridge(store, transport)
    for data in ("", "apr", "apr:x", f"apr:{proposal.proposal_id}:z", "other:thing:a"):
        bridge.handle_update(_callback(data))
    assert store.get(proposal.proposal_id).status == ProposalStatus.PENDING


def test_empty_allow_lists_authorize_nobody() -> None:
    store, transport = ManualApprovalStore(), FakeTransport()
    proposal = store.propose(_order(), at=NOW, plan=_plan())
    bridge = ApprovalTelegramBridge(
        store, transport, allowed_chat_ids=[], allowed_user_ids=[], bot_token="t"
    )
    assert bridge.notify_pending() == []
    bridge.handle_update(_callback(f"apr:{proposal.proposal_id}:a"))
    assert store.get(proposal.proposal_id).status == ProposalStatus.PENDING


def test_a_shared_gate_can_block_approval_from_telegram_but_never_a_rejection() -> None:
    store, transport = ManualApprovalStore(), FakeTransport()
    proposal = store.propose(_order(), at=NOW, plan=_plan())
    bridge = _bridge(store, transport, approval_gate=lambda p: "ENTRIES_PAUSED")

    bridge.handle_update(_callback(f"apr:{proposal.proposal_id}:a", cid="cb-a"))
    assert store.get(proposal.proposal_id).status == ProposalStatus.PENDING
    assert "ENTRIES_PAUSED" in transport.answers[-1][1]

    bridge.handle_update(_callback(f"apr:{proposal.proposal_id}:r", cid="cb-r"))
    assert store.get(proposal.proposal_id).status == ProposalStatus.REJECTED


def test_a_restart_does_not_resend_proposals_already_delivered(tmp_path: Path) -> None:
    store, transport = ManualApprovalStore(), FakeTransport()
    store.propose(_order(), at=NOW, plan=_plan())
    state = tmp_path / "telegram_state.json"
    _bridge(store, transport, state_path=state).notify_pending()
    assert len(transport.sent) == 1

    restarted = _bridge(store, transport, state_path=state)
    restarted.notify_pending()
    assert len(transport.sent) == 1  # not re-sent after the restart


def test_a_corrupt_state_file_resends_rather_than_hiding_a_pending_proposal(
    tmp_path: Path,
) -> None:
    store, transport = ManualApprovalStore(), FakeTransport()
    store.propose(_order(), at=NOW, plan=_plan())
    state = tmp_path / "telegram_state.json"
    state.write_text("{broken", encoding="utf-8")
    _bridge(store, transport, state_path=state).notify_pending()
    assert len(transport.sent) == 1


def test_seen_callbacks_are_bounded() -> None:
    store, transport = ManualApprovalStore(), FakeTransport()
    bridge = _bridge(store, transport, max_seen_callbacks=3)
    for n in range(10):
        bridge.handle_update(_callback("apr:prop_x:a", cid=f"cb-{n}"))
    assert len(bridge._seen_callbacks) <= 3


# ---- audit 2026-12-10: decision context, stale buttons, escaping ---------------------------

CONTEXT = {
    "mode": "MANUAL_APPROVAL",
    "fee_rate": Decimal("0.003"),
    "pool": Decimal("500000"),
    "exposure": Decimal("12500"),
}


def test_message_shows_fees_pool_share_exposure_mode_drift_rule_and_full_expiry() -> None:
    proposal = ManualApprovalStore().propose(_order(), at=NOW, plan=_plan(), ttl_seconds=600)
    text = format_approval_message(proposal, now=NOW, context=CONTEXT)
    for needle in (
        "Mode: MANUAL_APPROVAL",
        "Sinyal bar: 2026-10-02 11:00 WITA",
        "2.000,00% dari pool Rp 500.000",  # notional 10,000,000 vs pool 500,000
        "Eksposur bot saat ini (harga beli): Rp 12.500",
        "Risiko jika SL kena ≈ Rp 200.000 + fee ≈ Rp 259.400",  # fees (1e9+9.8e8)*0.01*0.3%
        "Rp 59.400",
        "ask ≤ Rp 1.003.000.000 (entry +0,3%) sebelum 11:10 WITA",
        "Berlaku sampai 2026-10-02 11:10 WITA",
    ):
        assert needle in text, needle


def test_unknown_fee_pool_and_exposure_are_unavailable_never_zero() -> None:
    proposal = ManualApprovalStore().propose(_order(), at=NOW, plan=_plan(), ttl_seconds=600)
    text = format_approval_message(proposal, now=NOW)
    assert "fee TIDAK TERSEDIA" in text
    assert "% pool TIDAK TERSEDIA" in text
    assert "Eksposur bot saat ini (harga beli): TIDAK TERSEDIA" in text
    assert "Mode: TIDAK TERSEDIA" in text


def test_message_warns_when_the_mode_would_never_execute_the_approval() -> None:
    proposal = ManualApprovalStore().propose(_order(), at=NOW, plan=_plan(), ttl_seconds=600)
    text = format_approval_message(proposal, now=NOW, context={**CONTEXT, "mode": "RECOVERY"})
    assert "Mode: RECOVERY" in text and "TIDAK akan dieksekusi" in text


def test_the_sandbox_does_not_warn_that_the_mode_blocks_execution() -> None:
    proposal = ManualApprovalStore().propose(_order(), at=NOW, plan=_plan(), ttl_seconds=600)
    text = format_approval_message(
        proposal, now=NOW, sandbox=True, context={**CONTEXT, "mode": "SHADOW"}
    )
    assert "Mode: SHADOW" in text and "TIDAK akan dieksekusi" not in text


def test_the_bridge_puts_the_backend_context_in_the_message() -> None:
    store, transport = ManualApprovalStore(), FakeTransport()
    store.propose(_order(), at=NOW, plan=_plan(), ttl_seconds=600)
    bridge = _bridge(store, transport)
    bridge.approval_context = lambda: CONTEXT
    bridge.notify_pending()
    assert "Rp 259.400" in transport.sent[0]["text"]


def test_a_dashboard_decision_edits_the_old_message_and_removes_its_buttons() -> None:
    store, transport = ManualApprovalStore(), FakeTransport()
    proposal = store.propose(_order(), at=NOW, plan=_plan(), ttl_seconds=600)
    bridge = _bridge(store, transport)
    bridge.notify_pending()
    store.approve(proposal.proposal_id, operator_id="dashboard:owner", at=NOW, reason="ok")

    bridge.notify_pending()
    bridge.notify_pending()  # edited once only

    [edit] = transport.edits
    assert edit["message_id"] == 101 and edit["chat_id"] == "111"
    assert "disetujui via dashboard" in edit["text"]


def test_an_expired_proposal_message_is_edited_to_expired(tmp_path: Path) -> None:
    store, transport = ManualApprovalStore(), FakeTransport()
    store.propose(_order(), at=NOW, plan=_plan(), ttl_seconds=60)
    _bridge(store, transport, state_path=tmp_path / "tg.json").notify_pending()

    later = ApprovalTelegramBridge(  # a restart: the message id comes from the state file
        store, transport, allowed_chat_ids=["111"], allowed_user_ids=["111"],
        state_path=tmp_path / "tg.json", clock=lambda: NOW + timedelta(minutes=5),
    )
    later.notify_pending()
    [edit] = transport.edits
    assert edit["message_id"] == 101 and "kedaluwarsa" in edit["text"]
    assert len(transport.sent) == 1  # not re-sent


def test_saved_message_ids_survive_a_restart_and_a_dashboard_decision_edits_them(
    tmp_path: Path,
) -> None:
    store, transport = ManualApprovalStore(), FakeTransport()
    proposal = store.propose(_order(), at=NOW, plan=_plan(), ttl_seconds=600)
    _bridge(store, transport, state_path=tmp_path / "tg.json").notify_pending()

    restarted = _bridge(store, transport, state_path=tmp_path / "tg.json")
    store.approve(proposal.proposal_id, operator_id="dashboard:owner", at=NOW, reason="ok")
    restarted.notify_pending()
    [edit] = transport.edits
    assert edit["message_id"] == 101 and "disetujui via dashboard" in edit["text"]
    assert len(transport.sent) == 1


def test_a_message_that_cannot_be_edited_is_dropped_after_bounded_retries(
    tmp_path: Path,
) -> None:
    from indodax_lab.control.approval_telegram import MAX_EDIT_ATTEMPTS

    class GoneMessage(FakeTransport):
        def edit_message(self, chat_id, message_id, text):
            self.edits.append({"chat_id": str(chat_id), "message_id": message_id})
            raise RuntimeError("TELEGRAM_EDITMESSAGETEXT_FAILED:HTTPError")  # 400: deleted

    store, transport = ManualApprovalStore(), GoneMessage()
    proposal = store.propose(_order(), at=NOW, plan=_plan(), ttl_seconds=600)
    bridge = _bridge(store, transport, state_path=tmp_path / "tg.json")
    bridge.notify_pending()
    store.reject(proposal.proposal_id, operator_id="dashboard:owner", at=NOW, reason="no")
    for _ in range(MAX_EDIT_ATTEMPTS + 3):
        bridge.finalize_messages()
    assert len(transport.edits) == MAX_EDIT_ATTEMPTS
    assert bridge._sent == {}
    assert _bridge(store, transport, state_path=tmp_path / "tg.json")._sent == {}


def test_a_telegram_decision_is_not_edited_twice() -> None:
    store, transport = ManualApprovalStore(), FakeTransport()
    proposal = store.propose(_order(), at=NOW, plan=_plan(), ttl_seconds=600)
    bridge = _bridge(store, transport)
    bridge.notify_pending()
    bridge.handle_update(_callback(f"apr:{proposal.proposal_id}:a"))
    bridge.notify_pending()
    assert len(transport.edits) == 1 and "DISETUJUI" in transport.edits[0]["text"]


def test_broadcast_escapes_html_and_redacts_the_token() -> None:
    store, transport = ManualApprovalStore(), FakeTransport()
    token = "123456789:" + "A" * 35
    _bridge(store, transport).broadcast(f"Order <b>{token}</b> & x")
    text = transport.sent[0]["text"]
    assert "<b>" not in text and "&lt;b&gt;" in text and "&amp;" in text and token not in text
