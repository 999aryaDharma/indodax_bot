"""Observed incidents are escalated through the approvals Telegram bot, with evidence."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from indodax_lab.api.services.incidents import Condition, IncidentStore
from indodax_lab.control.approval import ManualApprovalStore
from indodax_lab.control.approval_telegram import (
    ApprovalTelegramBridge,
    ApprovalTelegramRunner,
    attach_incident_escalation,
)
from indodax_lab.control.incident_escalation import (
    EscalationPolicy,
    IncidentEscalator,
    notification_status,
    policy_from_env,
)

T0 = datetime(2026, 10, 3, 12, 0, tzinfo=UTC)
CHATS = ("11", "22")


class FakeApi:
    def __init__(self, fail: bool = False) -> None:
        self.sent: list[dict] = []
        self.answers: list[tuple[str, str]] = []
        self.edits: list[str] = []
        self.fail = fail

    def send_message(self, chat_id, text, reply_markup=None, parse_mode="HTML"):
        if self.fail:
            raise RuntimeError("TELEGRAM_SENDMESSAGE_FAILED")
        self.sent.append({"chat_id": str(chat_id), "text": text, "markup": reply_markup})
        return {"message_id": len(self.sent)}

    def answer_callback(self, callback_id, text):
        self.answers.append((callback_id, text))

    def edit_message(self, chat_id, message_id, text):
        self.edits.append(text)

    def get_updates(self, offset, timeout=20):
        return []


class Clock:
    def __init__(self) -> None:
        self.now = T0

    def __call__(self) -> datetime:
        return self.now


@pytest.fixture()
def rig(tmp_path: Path):
    store = IncidentStore(tmp_path / "incidents.sqlite3")
    api = FakeApi()
    clock = Clock()
    escalator = IncidentEscalator(
        store,
        api,
        chat_ids=CHATS,
        policy=EscalationPolicy(escalate_after=timedelta(minutes=10), max_escalations=2),
        bot_token="123:secret-token",
        clock=clock,
        pass_interval=timedelta(0),
    )
    return store, api, clock, escalator


def _open(store: IncidentStore, severity: str = "CRITICAL", key: str = "recon") -> int:
    return store.open_incident(
        Condition(key, severity, "Reconciliation mismatch", "reconciler", {"mismatches": 3}), T0
    )


def test_a_critical_incident_is_sent_once_to_every_chat_with_an_ack_button(rig) -> None:
    store, api, _clock, escalator = rig
    incident = _open(store)
    assert [d["kind"] for d in escalator.run_once()] == ["FIRST"]
    assert [m["chat_id"] for m in api.sent] == ["11", "22"]
    assert "INC-" in api.sent[0]["text"] and "mismatches=3" in api.sent[0]["text"]
    assert api.sent[0]["markup"]["inline_keyboard"][0][0]["callback_data"] == f"inc:{incident}:ack"
    assert escalator.run_once() == []  # nothing before the escalation interval
    assert len(api.sent) == 2


def test_incidents_below_the_minimum_severity_are_not_sent(rig) -> None:
    store, api, _clock, escalator = rig
    _open(store, severity="WARN", key="venue")
    assert escalator.run_once() == [] and api.sent == []


def test_an_unacknowledged_incident_escalates_on_the_interval_up_to_the_cap(rig) -> None:
    store, api, clock, escalator = rig
    incident = _open(store)
    escalator.run_once()
    clock.now = T0 + timedelta(minutes=11)
    assert [d["kind"] for d in escalator.run_once()] == ["ESCALATION"]
    assert "ESKALASI 1/2" in api.sent[-1]["text"]
    clock.now = T0 + timedelta(minutes=22)
    assert [d.get("number") for d in escalator.run_once()] == [2]
    clock.now = T0 + timedelta(minutes=60)
    assert escalator.run_once() == []  # capped
    status = escalator.status(incident)
    assert status["state"] == "ESCALATED" and status["escalations"] == 2


def test_an_authorized_acknowledgement_stops_escalation_and_the_first_one_wins(rig) -> None:
    store, api, clock, escalator = rig
    incident = _open(store)
    escalator.run_once()
    bridge = ApprovalTelegramBridge(
        ManualApprovalStore(), api, allowed_chat_ids=CHATS, allowed_user_ids=("11",), clock=clock
    )
    bridge.incident_escalator = escalator

    def press(user: str, chat: str, cid: str) -> None:
        bridge.handle_update(
            {
                "callback_query": {
                    "id": cid,
                    "from": {"id": user},
                    "data": f"inc:{incident}:ack",
                    "message": {"chat": {"id": chat}, "message_id": 5},
                }
            }
        )

    press("999", "11", "c0")  # not on the allow-list: nothing happens, nothing is revealed
    assert store.acknowledgement(incident) is None and api.answers == []
    press("11", "11", "c1")
    assert store.acknowledgement(incident)["acked_by"] == "telegram:11"
    assert "di-ack" in api.edits[-1]
    press("11", "11", "c2")
    assert "Sudah di-ack" in api.answers[-1][1]
    clock.now = T0 + timedelta(minutes=30)
    assert escalator.run_once() == []
    assert escalator.status(incident)["state"] == "ACKED"


def test_a_cleared_incident_gets_one_closing_message_only_if_it_was_announced(rig) -> None:
    store, api, clock, escalator = rig
    announced = _open(store)
    never = _open(store, key="halt")
    escalator.run_once()
    store.close_incident(announced, T0 + timedelta(minutes=5), {})
    # `never` is also announced above, so close a third one that was never sent
    quiet = store.open_incident(Condition("x", "CRITICAL", "Quiet", "oms", {}), T0)
    store.close_incident(quiet, T0, {})
    clock.now = T0 + timedelta(minutes=6)
    kinds = [(d["incident"], d["kind"]) for d in escalator.run_once()]
    assert kinds == [(announced, "RESOLVED")]
    assert escalator.run_once() == []
    assert never not in [d for d, _ in kinds]  # still open: it has no closing message yet
    store.close_incident(never, T0 + timedelta(minutes=7), {})
    assert [(d["incident"], d["kind"]) for d in escalator.run_once()] == [(never, "RESOLVED")]


def test_a_failed_send_records_nothing_and_is_retried(rig) -> None:
    store, api, clock, escalator = rig
    incident = _open(store)
    api.fail = True
    assert escalator.run_once() == [] and store.notifications(incident) == []
    api.fail = False
    assert escalator.run_once() == []  # still inside the backoff after the failure
    clock.now = T0 + timedelta(seconds=31)
    assert [d["kind"] for d in escalator.run_once()] == ["FIRST"]


def test_the_bot_token_never_appears_in_a_message(rig) -> None:
    store, api, _clock, escalator = rig
    store.open_incident(
        Condition(
            "leak", "HALT", "Token 123:secret-token leaked", "control", {"x": "123:secret-token"}
        ),
        T0,
    )
    escalator.run_once()
    assert all("secret-token" not in m["text"] for m in api.sent)


def test_policy_comes_from_the_environment_and_can_be_switched_off() -> None:
    assert policy_from_env({}) == EscalationPolicy()
    assert policy_from_env({"INDODAX_INCIDENT_ESCALATION": "off"}) is None
    custom = policy_from_env(
        {
            "INDODAX_INCIDENT_MIN_SEVERITY": "warn",
            "INDODAX_INCIDENT_ESCALATE_AFTER_MIN": "5",
            "INDODAX_INCIDENT_MAX_ESCALATIONS": "1",
        }
    )
    assert custom == EscalationPolicy("WARN", timedelta(minutes=5), 1)
    assert policy_from_env({"INDODAX_INCIDENT_MIN_SEVERITY": "bogus"}) == EscalationPolicy()


def test_attaching_needs_a_bot_an_incident_store_and_escalation_on(tmp_path: Path) -> None:
    store = IncidentStore(tmp_path / "i.sqlite3")
    api = FakeApi()
    bridge = ApprovalTelegramBridge(
        ManualApprovalStore(), api, allowed_chat_ids=CHATS, allowed_user_ids=CHATS
    )
    runner = ApprovalTelegramRunner(bridge, api)
    assert attach_incident_escalation(None, store, {}) is None
    assert attach_incident_escalation(runner, None, {}) is None
    assert attach_incident_escalation(runner, store, {"INDODAX_INCIDENT_ESCALATION": "off"}) is None
    assert bridge.incident_escalator is None
    assert attach_incident_escalation(runner, store, {}) is bridge.incident_escalator is not None
    store.open_incident(Condition("k", "CRITICAL", "T", "s", {}), datetime.now(UTC))
    runner.run_once()
    assert len(api.sent) == 2  # the runner's pass delivered the incident to both chats


def test_notification_status_reads_only_stored_evidence() -> None:
    assert notification_status([], None)["state"] == "NOT_SENT"
    sent = [{"kind": "FIRST", "sent_at": "2026-10-03T12:00:00+00:00"}]
    assert notification_status(sent, None)["state"] == "SENT"
    assert notification_status(sent, {"acked_by": "telegram:11"})["acked_by"] == "telegram:11"


def test_the_incidents_read_model_carries_the_telegram_evidence(rig) -> None:
    from indodax_lab.api.contracts.production import IncidentView
    from indodax_lab.api.services.incidents import build_incidents_view

    store, _api, _clock, escalator = rig
    incident = _open(store)
    quiet = _open(store, severity="WARN", key="venue")
    escalator.run_once()
    escalator.handle_ack(incident, "telegram:11")
    view = build_incidents_view(store, 7, T0 + timedelta(hours=1))
    by_title = {i["id"]: IncidentView.model_validate(i) for i in view["incidents"]}
    assert by_title[f"INC-{incident:04d}"].telegram.state == "ACKED"
    assert by_title[f"INC-{quiet:04d}"].telegram.state == "NOT_SENT"


class FlakyApi(FakeApi):
    """Fails for the listed chats only."""

    def __init__(self, failing: set[str]) -> None:
        super().__init__()
        self.failing = failing

    def send_message(self, chat_id, text, reply_markup=None, parse_mode="HTML"):
        if str(chat_id) in self.failing:
            raise RuntimeError("TELEGRAM_SENDMESSAGE_FAILED")
        return super().send_message(chat_id, text, reply_markup, parse_mode)


def test_a_chat_that_missed_a_message_gets_exactly_that_message_later(tmp_path: Path) -> None:
    store = IncidentStore(tmp_path / "i.sqlite3")
    api = FlakyApi({"22"})
    clock = Clock()
    escalator = IncidentEscalator(
        store,
        api,
        chat_ids=CHATS,
        clock=clock,
        pass_interval=timedelta(0),
        policy=EscalationPolicy(escalate_after=timedelta(minutes=10), max_escalations=2),
    )
    incident = _open(store)
    escalator.run_once()
    assert [m["chat_id"] for m in api.sent] == ["11"]  # 22 failed, 11 has the first message
    api.failing = set()
    clock.now = T0 + timedelta(seconds=31)  # past the backoff, far inside the escalation interval
    escalator.run_once()
    assert [m["chat_id"] for m in api.sent] == [
        "11",
        "22",
    ]  # 22 gets FIRST now, 11 is not sent a duplicate
    clock.now = T0 + timedelta(minutes=11)
    assert [d["number"] for d in escalator.run_once() if d["kind"] == "ESCALATION"] == [1]
    assert {
        n["chat_ref"] for n in store.notifications(incident) if n["kind"] == "ESCALATION:1"
    } == {"11", "22"}


def test_one_failed_chat_ends_the_pass_and_backs_off_exponentially(tmp_path: Path) -> None:
    store = IncidentStore(tmp_path / "i.sqlite3")
    api = FlakyApi({"11", "22"})
    clock = Clock()
    escalator = IncidentEscalator(
        store, api, chat_ids=CHATS, clock=clock, pass_interval=timedelta(0)
    )
    _open(store, key="a")
    _open(store, key="b")
    attempts = []
    api_send = api.send_message

    def counting(chat_id, *args, **kwargs):
        attempts.append(chat_id)
        return api_send(chat_id, *args, **kwargs)

    api.send_message = counting
    escalator.run_once()
    assert attempts == ["11"]  # not incidents x chats attempts: the first failure stops the pass
    clock.now = T0 + timedelta(seconds=10)
    escalator.run_once()
    assert attempts == ["11"]  # inside the backoff nothing is attempted
    clock.now = T0 + timedelta(seconds=31)
    escalator.run_once()
    assert len(attempts) == 2
    clock.now = T0 + timedelta(seconds=31 + 59)
    escalator.run_once()
    assert len(attempts) == 2  # the backoff doubled to 60 s


def test_a_long_or_hostile_incident_is_truncated_and_escaped(rig) -> None:
    store, api, _clock, escalator = rig
    store.open_incident(
        Condition(
            "x", "CRITICAL", "<b>bold</b> & <script>", "oms", {"blob": "y" * 5000, "t": "<i>"}
        ),
        T0,
    )
    escalator.run_once()
    text = api.sent[0]["text"]
    assert len(text) < 4096
    assert (
        "<b>bold</b>" not in text and "&lt;b&gt;bold&lt;/b&gt;" in text and "<script>" not in text
    )
    assert "&lt;i&gt;" in text or "…" in text


def test_a_policy_override_that_overflows_falls_back_instead_of_crashing() -> None:
    assert policy_from_env({"INDODAX_INCIDENT_ESCALATE_AFTER_MIN": "inf"}) == EscalationPolicy()
