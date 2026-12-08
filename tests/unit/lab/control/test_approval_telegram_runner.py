"""The polling runner that connects the Telegram bridge to the Bot API."""

from __future__ import annotations

import threading
import time
from datetime import UTC, datetime
from decimal import Decimal

from indodax_lab.backtest.costs import OrderSide
from indodax_lab.control.approval import ManualApprovalStore, ProposalStatus, TradePlan
from indodax_lab.control.approval_telegram import (
    ApprovalTelegramBridge,
    ApprovalTelegramRunner,
    telegram_from_env,
)
from indodax_lab.execution.oms import OmsStateMachine

NOW = datetime.now(UTC)


class FakeApi:
    def __init__(self, updates=None, fail_updates=0) -> None:
        self.updates = list(updates or [])
        self.offsets: list[int | None] = []
        self.sent: list[dict] = []
        self.answers: list[tuple[str, str]] = []
        self.edits: list[dict] = []
        self.fail_updates = fail_updates

    def send_message(self, chat_id, text, reply_markup=None, parse_mode="HTML"):
        self.sent.append({"chat_id": str(chat_id), "text": text})
        return {"message_id": len(self.sent)}

    def answer_callback(self, callback_id, text):
        self.answers.append((callback_id, text))

    def edit_message(self, chat_id, message_id, text):
        self.edits.append({"text": text})

    def get_updates(self, offset, timeout=20):
        self.offsets.append(offset)
        if self.fail_updates:
            self.fail_updates -= 1
            raise RuntimeError("TELEGRAMGETUPDATES_FAILED")
        batch, self.updates = self.updates, []
        return batch


def _store_with_proposal():
    store = ManualApprovalStore()
    order = OmsStateMachine.create(
        internal_order_id="o1",
        client_order_id="c1",
        pair="btc_idr",
        side=OrderSide.BUY,
        desired_qty=Decimal("0.01"),
        limit_price=Decimal("1000000000"),
        created_at=NOW,
    )
    plan = TradePlan(
        strategy_id="s1",
        agent_kind="TA",
        entry_price=Decimal("1000000000"),
        stop_loss=Decimal("980000000"),
        signal_at=NOW,
    )
    return store, store.propose(order, at=NOW, plan=plan, ttl_seconds=600)


def _runner(store, api):
    bridge = ApprovalTelegramBridge(
        store, api, allowed_chat_ids=["7"], allowed_user_ids=["7"], bot_token="tok"
    )
    return ApprovalTelegramRunner(bridge, api, poll_timeout=0)


def _callback(proposal_id, update_id=10):
    return {
        "update_id": update_id,
        "callback_query": {
            "id": f"cb-{update_id}",
            "from": {"id": 7},
            "data": f"apr:{proposal_id}:a",
            "message": {"message_id": 1, "chat": {"id": 7}},
        },
    }


def test_one_pass_sends_new_proposals_then_applies_button_presses() -> None:
    store, proposal = _store_with_proposal()
    api = FakeApi(updates=[_callback(proposal.proposal_id)])
    runner = _runner(store, api)

    runner.run_once()

    assert len(api.sent) == 1
    assert store.get(proposal.proposal_id).status == ProposalStatus.APPROVED


def test_the_update_offset_advances_so_a_press_is_never_replayed() -> None:
    store, proposal = _store_with_proposal()
    api = FakeApi(updates=[_callback(proposal.proposal_id, update_id=41)])
    runner = _runner(store, api)
    runner.run_once()
    runner.run_once()
    assert api.offsets == [None, 42]


def test_a_failing_poll_does_not_stop_the_runner() -> None:
    store, proposal = _store_with_proposal()
    api = FakeApi(updates=[_callback(proposal.proposal_id)], fail_updates=1)
    runner = _runner(store, api)
    runner.run_once()  # poll fails, nothing decided, nothing raised
    assert store.get(proposal.proposal_id).status == ProposalStatus.PENDING
    runner.run_once()
    assert store.get(proposal.proposal_id).status == ProposalStatus.APPROVED


def test_an_outage_backs_the_poll_off_and_logs_without_the_token(caplog) -> None:
    """During an outage the loop polled once a second and logged only the exception type."""
    store, _proposal = _store_with_proposal()
    api = FakeApi(fail_updates=3)
    api.get_updates_error = "https://api.telegram.org/bottok/getUpdates timed out"
    runner = _runner(store, api)

    def failing(offset, timeout=20):
        if api.fail_updates:
            api.fail_updates -= 1
            raise RuntimeError(api.get_updates_error)
        return []

    api.get_updates = failing
    waits = []
    for _ in range(3):
        runner.run_once()
        waits.append(runner.next_wait(1.0))
    assert waits == [2.0, 4.0, 8.0]
    assert "timed out" in caplog.text and "tok" not in caplog.text
    runner.run_once()  # Telegram is back
    assert runner.next_wait(1.0) == 1.0


def test_background_thread_starts_and_stops_cleanly() -> None:
    store, proposal = _store_with_proposal()
    api = FakeApi(updates=[_callback(proposal.proposal_id)])
    runner = _runner(store, api)
    runner.start(interval=0.01)
    deadline = time.time() + 3
    while time.time() < deadline:
        if store.get(proposal.proposal_id).status == ProposalStatus.APPROVED:
            break
        time.sleep(0.01)
    runner.stop()
    assert store.get(proposal.proposal_id).status == ProposalStatus.APPROVED
    assert not any(t.name == "approval-telegram" and t.is_alive() for t in threading.enumerate())


def test_environment_setup_is_all_or_nothing_and_never_guesses() -> None:
    store, _ = _store_with_proposal()
    assert telegram_from_env(store, {}) is None
    assert telegram_from_env(store, {"INDODAX_APPROVAL_BOT_TOKEN": "t"}) is None  # no allow-list
    assert telegram_from_env(store, {"INDODAX_APPROVAL_CHAT_IDS": "7"}) is None  # no token
    runner = telegram_from_env(
        store,
        {"INDODAX_APPROVAL_BOT_TOKEN": "t", "INDODAX_APPROVAL_CHAT_IDS": " 7, ,8 "},
        sandbox=True,
    )
    assert runner is not None
    assert runner.bridge.allowed_chat_ids == ("7", "8")
    assert runner.bridge.sandbox is True


def test_the_legacy_bot_token_is_never_picked_up() -> None:
    """Two pollers on one bot would break the legacy bot, so its variables are ignored."""
    store, _ = _store_with_proposal()
    legacy = {"TELEGRAM_BOT_TOKEN": "legacy", "TELEGRAM_CHAT_ID": "7"}
    assert telegram_from_env(store, legacy) is None
