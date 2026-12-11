"""ReadOnlyTelegramReporter idempotency is scoped per chat (REPORT-02-AC3).

Moved from the retired legacy ``telegram_bot`` authorization suite when the flat bot was
removed (2026-12-11). No network: the transport is a fake.
"""

from __future__ import annotations

from typing import Any

from indodax_lab.reporting.telegram import ReadOnlyTelegramReporter


def _reporter(sent: list[dict[str, Any]]) -> ReadOnlyTelegramReporter:
    class _Transport:
        def send_message(self, chat_id: str, text: str, **kwargs: Any) -> dict[str, Any]:
            sent.append({"chat_id": chat_id, "text": text})
            return {"message_id": len(sent)}

    return ReadOnlyTelegramReporter(
        bot_token="test_token_123456",
        allowed_chat_ids=["111", "222"],
        transport=_Transport(),
    )


def test_idempotency_key_is_scoped_per_chat() -> None:
    """One chat's delivered key must not suppress another allowlisted chat."""
    sent: list[dict[str, Any]] = []
    reporter = _reporter(sent)

    first = reporter.send_report(chat_id="111", text="status A", idempotency_key="k1")
    second = reporter.send_report(chat_id="222", text="status B", idempotency_key="k1")

    assert len(sent) == 2, "same key for a different chat must not be deduplicated away"
    assert [entry["chat_id"] for entry in sent] == ["111", "222"]
    assert first.chat_id == "111"
    assert second.chat_id == "222"
    assert second.message_id != first.message_id


def test_same_key_same_chat_is_still_deduplicated() -> None:
    """Per-chat scoping must preserve dedup within a single chat."""
    sent: list[dict[str, Any]] = []
    reporter = _reporter(sent)

    reporter.send_report(chat_id="111", text="status", idempotency_key="dup")
    again = reporter.send_report(chat_id="111", text="status", idempotency_key="dup")

    assert len(sent) == 1
    assert again.chat_id == "111"
