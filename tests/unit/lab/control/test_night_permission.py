"""One-night entry permission (CR-20261219): window, limits, durability, Telegram buttons."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from decimal import Decimal
from pathlib import Path

import pytest

from indodax_lab.control.approval import ManualApprovalStore
from indodax_lab.control.approval_telegram import ApprovalTelegramBridge
from indodax_lab.control.night_permission import NightPermissionStore, night_view

EVENING = datetime(2026, 12, 19, 14, 5, tzinfo=UTC)  # 22:05 WITA
START = datetime(2026, 12, 19, 15, 0, tzinfo=UTC)  # 23:00 WITA
END = datetime(2026, 12, 20, 0, 0, tzinfo=UTC)  # 08:00 WITA, 20 Dec
NIGHT = "2026-12-19"


def _store(tmp_path: Path) -> NightPermissionStore:
    return NightPermissionStore(tmp_path / "night_permission.json")


def _reserve(store, now, pid, risk="3000", unsent=frozenset()):
    return store.reserve(now, proposal_id=pid, pair="btc_idr", risk_idr=Decimal(risk),
                         unsent=unsent)


def test_activation_covers_only_tonight(tmp_path: Path) -> None:
    store = _store(tmp_path)
    night = store.activate(EVENING, "telegram:7")
    assert (night.night, night.starts_at, night.ends_at) == (NIGHT, START, END)
    assert (night.max_entries, night.max_risk_idr) == (2, Decimal("8000"))
    assert _reserve(store, EVENING, "early") == "OUTSIDE_WINDOW"
    assert _reserve(store, START, "p1") is None
    assert _reserve(store, END, "late") == "OUTSIDE_WINDOW"
    assert store.current(END) is None  # the next night starts switched off


def test_after_midnight_and_in_the_day_the_night_is_the_one_ending_at_the_next_eight(
    tmp_path: Path,
) -> None:
    store = _store(tmp_path)
    assert store.activate(END - timedelta(minutes=1), "a").night == NIGHT
    assert store.activate(END, "a").night == "2026-12-20"  # 08:00 sharp belongs to tonight


def test_limits_hold_across_off_on_and_a_reload(tmp_path: Path) -> None:
    store = _store(tmp_path)
    store.activate(EVENING, "a")
    assert _reserve(store, START, "p1", "4000") is None
    store.end(START, "OFF", "OWNER_OFF")
    assert _reserve(store, START, "p2") == "NOT_ACTIVE"
    store = _store(tmp_path)
    store.activate(START, "a")  # switching on again never resets what the night already used
    assert _reserve(store, START, "p2", "4001") == "NIGHT_RISK_LIMIT"
    assert _reserve(store, START, "p3", "4000") is None
    assert _reserve(store, START, "p4", "1") == "NIGHT_ENTRY_LIMIT"


def test_an_entry_that_never_reached_the_venue_frees_its_slot(tmp_path: Path) -> None:
    store = _store(tmp_path)
    store.activate(EVENING, "a")
    assert _reserve(store, START, "p1") is None
    assert _reserve(store, START, "p2") is None
    assert _reserve(store, START, "p3") == "NIGHT_ENTRY_LIMIT"
    assert _reserve(store, START, "p3", unsent=frozenset({"p1"})) is None


def test_unknown_risk_is_refused(tmp_path: Path) -> None:
    store = _store(tmp_path)
    store.activate(EVENING, "a")
    assert store.reserve(START, proposal_id="p", pair="btc_idr", risk_idr=None,
                         unsent=frozenset()) == "RISK_UNKNOWN"


@pytest.mark.parametrize("content", ["{broken", '{"nights": {"x": 1}}', "[]"])
def test_an_unreadable_file_refuses_activation_instead_of_forgetting_the_limits(
    tmp_path: Path, content: str,
) -> None:
    (tmp_path / "night_permission.json").write_text(content, encoding="utf-8")
    store = _store(tmp_path)  # never crashes: the trader still has exits to run
    assert store.unreadable and store.active() is None
    with pytest.raises(ValueError, match="NIGHT_PERMISSION_FILE_UNREADABLE"):
        store.activate(EVENING, "a")
    assert (tmp_path / "night_permission.json").read_text(encoding="utf-8") == content


def test_the_reminder_is_due_once_per_evening_and_not_when_already_on(tmp_path: Path) -> None:
    store = _store(tmp_path)
    assert not store.prompt_due(EVENING - timedelta(minutes=6))  # 21:59 WITA
    assert store.prompt_due(EVENING)
    store.mark_prompted(EVENING)
    assert not _store(tmp_path).prompt_due(EVENING + timedelta(minutes=30))
    assert store.prompt_due(EVENING + timedelta(days=1))
    store.activate(EVENING + timedelta(days=1), "a")
    assert not store.prompt_due(EVENING + timedelta(days=1))
    assert not store.prompt_due(datetime(2026, 12, 21, 19, 0, tzinfo=UTC))  # 03:00 WITA


# ---- Telegram -----------------------------------------------------------------------------


class Transport:
    def __init__(self) -> None:
        self.sent: list[dict] = []
        self.answers: list[str] = []
        self.edits: list[dict] = []
        self.fail = False

    def send_message(self, chat_id, text, reply_markup=None, parse_mode="HTML"):
        if self.fail:
            raise RuntimeError("down")
        self.sent.append({"chat": chat_id, "text": text, "buttons": _buttons(reply_markup)})
        return {"message_id": len(self.sent)}

    def answer_callback(self, callback_id, text):
        self.answers.append(text)

    def edit_message(self, chat_id, message_id, text, reply_markup=None):
        self.edits.append({"text": text, "buttons": _buttons(reply_markup)})


def _buttons(markup) -> dict[str, str]:
    rows = (markup or {}).get("inline_keyboard", [])
    return {b["text"]: b["callback_data"] for row in rows for b in row}


class Night:
    """The trader's side of the buttons."""

    def __init__(self, store: NightPermissionStore, clock) -> None:
        self.store, self.clock, self.blocked = store, clock, None

    def night_prompt_due(self) -> bool:
        return self.store.prompt_due(self.clock())

    def night_prompted(self) -> None:
        self.store.mark_prompted(self.clock())

    def night_view(self):
        return night_view(self.store, self.clock(), blocked_reason=self.blocked)

    def set_night(self, active: bool, *, actor: str) -> str | None:
        if active and self.blocked:
            return self.blocked
        if active:
            self.store.activate(self.clock(), actor)
        else:
            self.store.end(self.clock(), "OFF", "OWNER_OFF")
        return None


@pytest.fixture
def telegram(tmp_path: Path):
    now = {"value": EVENING}
    transport = Transport()
    bridge = ApprovalTelegramBridge(
        ManualApprovalStore(), transport, allowed_chat_ids=["7"], allowed_user_ids=["7"],
        bot_token="tok", clock=lambda: now["value"],
    )
    bridge.night = Night(_store(tmp_path), lambda: now["value"])

    def press(data: str, user: int = 7) -> None:
        bridge.handle_update({"callback_query": {
            "id": f"cb-{len(transport.answers)}-{data}", "from": {"id": user}, "data": data,
            "message": {"message_id": 1, "chat": {"id": 7}}}})

    return bridge, transport, press, now


def test_the_reminder_asks_once_and_retries_only_while_undelivered(telegram) -> None:
    bridge, transport, _press, _now = telegram
    transport.fail = True
    bridge.prompt_night()
    transport.fail = False
    bridge.prompt_night()
    bridge.prompt_night()
    [message] = transport.sent
    for needle in ("23:00", "08:00", "2 order", "Rp 8.000"):
        assert needle in message["text"]
    assert list(message["buttons"]) == ["✅ Aktifkan", "Lewati"]


def test_the_buttons_switch_the_permission_on_and_off(telegram) -> None:
    bridge, transport, press, _now = telegram
    press(f"ngt:{NIGHT}:on")
    assert bridge.night.store.active().activated_by == "telegram:7"
    assert "AKTIF" in transport.edits[-1]["text"]
    assert transport.edits[-1]["buttons"] == {"Matikan": f"ngt:{NIGHT}:off"}
    press(f"ngt:{NIGHT}:off")
    assert bridge.night.store.active() is None
    assert transport.edits[-1]["buttons"] == {"✅ Aktifkan": f"ngt:{NIGHT}:on"}


def test_skip_leaves_it_off_and_can_still_be_changed(telegram) -> None:
    bridge, transport, press, _now = telegram
    press(f"ngt:{NIGHT}:skip")
    assert bridge.night.store.active() is None
    assert transport.edits[-1]["buttons"] == {"✅ Aktifkan": f"ngt:{NIGHT}:on"}


def test_strangers_and_yesterdays_buttons_change_nothing(telegram) -> None:
    bridge, transport, press, now = telegram
    press(f"ngt:{NIGHT}:on", user=666)
    assert transport.answers == [] and bridge.night.store.active() is None
    now["value"] = EVENING + timedelta(days=1)
    press(f"ngt:{NIGHT}:on")
    assert "malam lain" in transport.answers[-1] and bridge.night.store.active() is None


def test_a_blocked_trader_refuses_and_says_why(telegram) -> None:
    bridge, transport, press, _now = telegram
    bridge.night.blocked = "ENTRIES_PAUSED"
    bridge.prompt_night()
    assert "entry sedang di-pause" in transport.sent[-1]["text"]
    press(f"ngt:{NIGHT}:on")
    assert "entry sedang di-pause" in transport.answers[-1]
    assert bridge.night.store.active() is None
