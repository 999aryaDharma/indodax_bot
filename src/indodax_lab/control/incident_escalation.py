"""Escalate observed incidents through the approvals Telegram bot instead of a separate service.

The console already observes incidents (`api/services/incidents.py`: a condition turning on and
later off). This module only *delivers* them: a serious open incident is sent once to the allow-listed
operator chats with an acknowledge button; while it stays open and unacknowledged it is re-sent as an
escalation on a fixed interval, up to a cap; when it clears, one closing message follows.

Guarantees:
- Delivery is recorded only for messages Telegram accepted, so a failed send is retried next pass.
- The first acknowledgement wins and stops escalation; nothing else is changed by an acknowledgement.
- Only the allow-listed users in allow-listed chats can acknowledge (checked by the bridge).
- It reads incidents and writes only its own evidence tables; it never touches orders, ledger, modes
  or the kill switch, and it never claims an operator saw a message, only that it was delivered.
- Every outgoing text is redacted of the bot token.
"""

from __future__ import annotations

import html
import json
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta, timezone
from typing import Any

from indodax_lab.api.services.incidents import IncidentStore, incident_label
from indodax_lab.reporting.telegram import redact_secrets

CHANNEL = "telegram"
CALLBACK_PREFIX = "inc"
SEVERITY_RANK = {"INFO": 0, "CONTROL": 1, "WARN": 2, "CRITICAL": 3, "HALT": 4}
WITA = timezone(timedelta(hours=8), "WITA")
LOOKBACK = timedelta(days=30)

ENABLED_ENV = "INDODAX_INCIDENT_ESCALATION"
MIN_SEVERITY_ENV = "INDODAX_INCIDENT_MIN_SEVERITY"
AFTER_MINUTES_ENV = "INDODAX_INCIDENT_ESCALATE_AFTER_MIN"
MAX_ESCALATIONS_ENV = "INDODAX_INCIDENT_MAX_ESCALATIONS"


@dataclass(frozen=True)
class EscalationPolicy:
    min_severity: str = "CRITICAL"
    escalate_after: timedelta = timedelta(minutes=10)
    max_escalations: int = 3

    def __post_init__(self) -> None:
        if self.min_severity not in SEVERITY_RANK:
            raise ValueError(f"ESCALATION_SEVERITY_UNKNOWN:{self.min_severity}")
        if self.escalate_after <= timedelta(0) or self.max_escalations < 0:
            raise ValueError("ESCALATION_POLICY_INVALID")

    def describe(self) -> str:
        minutes = int(self.escalate_after.total_seconds() // 60)
        return (
            f"from {self.min_severity}: sent once, re-sent every {minutes} min while open and "
            f"unacknowledged, at most {self.max_escalations} times"
        )


def policy_from_env(environ: Mapping[str, str]) -> EscalationPolicy | None:
    """The policy in force, or None when escalation is switched off (`INDODAX_INCIDENT_ESCALATION=off`)."""
    if (environ.get(ENABLED_ENV) or "on").strip().lower() in {"off", "0", "false", "no"}:
        return None
    try:
        return EscalationPolicy(
            min_severity=(environ.get(MIN_SEVERITY_ENV) or "CRITICAL").strip().upper(),
            escalate_after=timedelta(minutes=float(environ.get(AFTER_MINUTES_ENV) or 10)),
            max_escalations=int(environ.get(MAX_ESCALATIONS_ENV) or 3),
        )
    except ValueError:
        return EscalationPolicy()  # an unreadable override must not silently disable escalation


def ack_keyboard(incident_id: int) -> dict[str, Any]:
    return {
        "inline_keyboard": [
            [{"text": "✅ Terima (ack)", "callback_data": f"{CALLBACK_PREFIX}:{incident_id}:ack"}]
        ]
    }


class IncidentEscalator:
    def __init__(
        self,
        store: IncidentStore,
        transport: Any,
        *,
        chat_ids: Iterable[str | int],
        policy: EscalationPolicy | None = None,
        bot_token: str = "",
        clock: Callable[[], datetime] = lambda: datetime.now(UTC),
    ) -> None:
        self.store = store
        self.transport = transport
        self.chat_ids = tuple(str(c) for c in chat_ids)
        self.policy = policy or EscalationPolicy()
        self.bot_token = bot_token
        self.clock = clock

    # -- text ---------------------------------------------------------------------------------
    def _redact(self, text: str) -> str:
        return redact_secrets(text, extra_secrets=[self.bot_token]) if self.bot_token else text

    def _detail(self, events: list[dict[str, Any]]) -> str:
        try:
            payload = json.loads(events[0]["payload_json"]) if events else {}
        except (ValueError, KeyError, TypeError):
            payload = {}
        return ", ".join(f"{k}={v}" for k, v in sorted(payload.items())) or "tanpa detail"

    def _message(self, row: dict[str, Any], events: list[dict[str, Any]], kind: str, number: int) -> str:
        esc = html.escape
        started = datetime.fromisoformat(row["started_at"]).astimezone(WITA).strftime("%d %b %H:%M")
        label = incident_label(int(row["id"]))
        if kind == "RESOLVED":
            return (
                f"🟢 <b>{esc(label)} selesai</b> — {esc(row['title'])}\n"
                f"Kondisi tidak teramati lagi. Sejak {started} WITA."
            )
        head = "🚨 <b>INSIDEN</b>" if kind == "FIRST" else (
            f"🔁 <b>ESKALASI {number}/{self.policy.max_escalations}</b> — belum di-ack"
        )
        return (
            f"{head} {esc(label)} — {esc(row['title'])}\n"
            f"Severity: <b>{esc(row['severity'])}</b> · Subsistem: {esc(row['subsystem'])}\n"
            f"Sejak {started} WITA\n"
            f"Detail: {esc(self._detail(events))}"
        )

    # -- delivery -----------------------------------------------------------------------------
    def _send(self, incident_id: int, text: str, kind: str, now: datetime, keyboard: bool) -> bool:
        delivered = False
        for chat in self.chat_ids:
            try:
                self.transport.send_message(
                    chat,
                    self._redact(text),
                    reply_markup=ack_keyboard(incident_id) if keyboard else None,
                    parse_mode="HTML",
                )
            except Exception:  # noqa: BLE001 - not recorded, so the next pass retries
                continue
            self.store.record_notification(incident_id, CHANNEL, chat, kind, now)
            delivered = True
        return delivered

    def run_once(self) -> list[dict[str, Any]]:
        """One pass over the incidents; returns the deliveries made."""
        now = self.clock().astimezone(UTC)
        floor = SEVERITY_RANK[self.policy.min_severity]
        done: list[dict[str, Any]] = []
        for item in self.store.incidents(now - LOOKBACK):
            row, events = item["row"], item["events"]
            if SEVERITY_RANK.get(row["severity"], 0) < floor:
                continue
            incident_id = int(row["id"])
            sent = self.store.notifications(incident_id)
            kinds = [n["kind"] for n in sent]
            if row["resolved_at"] is not None:
                if kinds and "RESOLVED" not in kinds and self._send(
                    incident_id, self._message(row, events, "RESOLVED", 0), "RESOLVED", now, False
                ):
                    done.append({"incident": incident_id, "kind": "RESOLVED"})
                continue
            if not kinds:
                if self._send(incident_id, self._message(row, events, "FIRST", 0), "FIRST", now, True):
                    done.append({"incident": incident_id, "kind": "FIRST"})
                continue
            if self.store.acknowledgement(incident_id) is not None:
                continue
            # One timestamp per pass, however many chats it reached.
            escalations = len({n["sent_at"] for n in sent if n["kind"] == "ESCALATION"})
            last = max(datetime.fromisoformat(n["sent_at"]) for n in sent)
            if escalations >= self.policy.max_escalations or now - last < self.policy.escalate_after:
                continue
            number = escalations + 1
            if self._send(
                incident_id, self._message(row, events, "ESCALATION", number), "ESCALATION", now, True
            ):
                done.append({"incident": incident_id, "kind": "ESCALATION", "number": number})
        return done

    # -- acknowledgement ----------------------------------------------------------------------
    def handle_ack(self, incident_id: int, operator: str) -> tuple[str, str | None]:
        """Answer text for the button press and the replacement message text, if any."""
        row = self.store.get(incident_id)
        if row is None:
            return "Insiden tidak ditemukan.", None
        label = incident_label(incident_id)
        if self.store.acknowledge(incident_id, operator, self.clock().astimezone(UTC)):
            return "Diterima.", f"✅ {label} di-ack oleh {operator} — eskalasi dihentikan."
        existing = self.store.acknowledgement(incident_id) or {}
        return f"Sudah di-ack oleh {existing.get('acked_by', '?')}.", None

    def status(self, incident_id: int) -> dict[str, Any]:
        """Delivery evidence for the incident, for the read model."""
        sent = self.store.notifications(incident_id)
        ack = self.store.acknowledgement(incident_id)
        return notification_status(sent, ack)


def notification_status(sent: list[dict[str, Any]], ack: dict[str, Any] | None) -> dict[str, Any]:
    """State of one incident's Telegram escalation from its stored evidence only."""
    if not sent:
        return {"state": "NOT_SENT", "sent": 0, "escalations": 0, "acked_by": None, "last_sent_at": None}
    escalations = len({n["sent_at"] for n in sent if n["kind"] == "ESCALATION"})  # rounds, not chats
    state = "ACKED" if ack else ("ESCALATED" if escalations else "SENT")
    return {
        "state": state,
        "sent": len(sent),  # messages delivered, one per chat
        "escalations": escalations,
        "acked_by": ack["acked_by"] if ack else None,
        "last_sent_at": max(n["sent_at"] for n in sent),
    }
