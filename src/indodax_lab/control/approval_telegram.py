"""Telegram channel for manual order approval.

An agent's order proposal is sent to allow-listed operator chats with its full trade plan (entry,
stop loss, target, risk, rationale, expiry) and two buttons. A button press decides through the
same `ManualApprovalStore` the dashboard uses, so there is exactly one decision authority and the
first decision wins. Fails closed: empty allow-lists authorize nobody, unknown users learn
nothing, and the bot token is redacted from everything sent.
"""

from __future__ import annotations

import html
import json
import logging
import threading
import urllib.error
import urllib.request
from collections.abc import Callable, Iterable, Mapping, Sequence
from datetime import UTC, datetime, timedelta, timezone
from decimal import ROUND_HALF_UP, Decimal
from pathlib import Path
from typing import Any, Protocol

from indodax_lab.control.approval import (
    ManualApprovalStore,
    PendingProposal,
    generate_approval_token,
)
from indodax_lab.reporting.telegram import redact_secrets

logger = logging.getLogger("approval_telegram")
WITA = timezone(timedelta(hours=8), "WITA")
CALLBACK_PREFIX = "apr"
TOKEN_ENV = "INDODAX_APPROVAL_BOT_TOKEN"
CHAT_IDS_ENV = "INDODAX_APPROVAL_CHAT_IDS"
_PAIR_QUOTES = ("idr", "usdt", "usd")


class ApprovalTransport(Protocol):
    def send_message(
        self, chat_id: str, text: str, reply_markup: dict | None = None, parse_mode: str = "HTML"
    ) -> Any: ...

    def answer_callback(self, callback_id: str, text: str) -> None: ...

    def edit_message(self, chat_id: str, message_id: int, text: str) -> None: ...


# ---- formatting ---------------------------------------------------------------------------


def _id_number(value: Decimal, places: int = 0) -> str:
    quantum = Decimal(1).scaleb(-places)
    rounded = value.quantize(quantum, rounding=ROUND_HALF_UP)
    whole, _, frac = f"{abs(rounded):f}".partition(".")
    grouped = f"{int(whole):,}".replace(",", ".")
    sign = "-" if rounded < 0 else ""
    return f"{sign}{grouped},{frac}" if places else f"{sign}{grouped}"


def _pct(delta: Decimal, base: Decimal) -> str:
    value = (delta / base) * 100
    sign = "+" if value >= 0 else "-"
    return f"{sign}{_id_number(abs(value), 2)}%"


def _pair_label(pair: str) -> str:
    return pair.replace("_", "/").upper()


def _qty(value: Decimal) -> str:
    text = f"{value.normalize():f}"
    return text.replace(".", ",")


def format_approval_message(
    proposal: PendingProposal, *, now: datetime | None = None, sandbox: bool = False
) -> str:
    """HTML message for one proposal. Every dynamic value is escaped."""
    order, plan = proposal.order, proposal.plan
    esc = html.escape
    side = str(getattr(order.side, "value", order.side)).lower()
    action = "BELI" if side == "buy" else "JUAL"
    price = order.limit_price
    lines: list[str] = []
    if sandbox:
        lines.append("🧪 <b>SANDBOX LOKAL — tidak menyentuh bursa</b>")
    head = f"🔔 <b>{action} {esc(_pair_label(order.pair))}</b> — butuh persetujuan"
    lines.append(head)
    if plan is not None:
        lines.append(f"Agent: <code>{esc(plan.strategy_id)}</code> · {esc(plan.agent_kind)}")
    else:
        lines.append("Agent: TIDAK TERSEDIA")
    lines.append("")
    if price is not None:
        lines.append(f"Entry: Rp {_id_number(price)}")
        lines.append(f"Jumlah: {_qty(order.desired_qty)} {esc(order.pair.split('_')[0].upper())}")
        lines.append(f"Nilai: Rp {_id_number(price * order.desired_qty)}")
    else:
        lines.append(f"Jumlah: {_qty(order.desired_qty)} (harga pasar)")
    if plan is not None:
        entry = plan.entry_price
        stop_delta = plan.stop_loss - entry
        lines.append(
            f"Stop loss: Rp {_id_number(plan.stop_loss)} ({_pct(stop_delta, entry)})"
        )
        if plan.take_profit is not None:
            target_delta = plan.take_profit - entry
            lines.append(
                f"Take profit: Rp {_id_number(plan.take_profit)} ({_pct(target_delta, entry)})"
            )
        else:
            lines.append("Take profit: TIDAK DITETAPKAN")
        lines.append(
            f"Risiko jika SL kena: Rp {_id_number(plan.risk_per_unit * order.desired_qty)}"
        )
        if plan.reward_risk is not None:
            ratio = _id_number(plan.reward_risk, 2).rstrip("0").rstrip(",")
            lines.append(f"Reward : Risk = 1 : {ratio}")
        if plan.rationale:
            lines.append("")
            lines.append("Alasan sinyal:")
            lines.extend(f"• {esc(item)}" for item in plan.rationale)
    else:
        lines.append("Stop loss: TIDAK TERSEDIA (agent tidak melampirkan rencana trade)")
        lines.append("Take profit: TIDAK TERSEDIA")
    lines.append("")
    expiry = proposal.expires_at.astimezone(WITA).strftime("%H:%M")
    lines.append(f"Berlaku sampai {expiry} WITA · ID <code>{esc(proposal.proposal_id)}</code>")
    return redact_secrets("\n".join(lines))


def approval_keyboard(proposal_id: str) -> dict[str, Any]:
    return {
        "inline_keyboard": [
            [
                {"text": "✅ SETUJUI", "callback_data": f"{CALLBACK_PREFIX}:{proposal_id}:a"},
                {"text": "❌ TOLAK", "callback_data": f"{CALLBACK_PREFIX}:{proposal_id}:r"},
            ]
        ]
    }


# ---- bridge -------------------------------------------------------------------------------


class ApprovalTelegramBridge:
    def __init__(
        self,
        store: ManualApprovalStore,
        transport: ApprovalTransport,
        *,
        allowed_chat_ids: Iterable[str | int],
        allowed_user_ids: Iterable[str | int],
        bot_token: str = "",
        signing_secret: bytes | str | None = None,
        sandbox: bool = False,
        approval_gate: Callable[[PendingProposal], str | None] | None = None,
        state_path: Path | None = None,
        max_seen_callbacks: int = 1000,
        clock: Callable[[], datetime] = lambda: datetime.now(UTC),
    ) -> None:
        self.approval_gate = approval_gate
        # Optional incident escalation sharing this bot (one process may poll a bot's updates).
        self.incident_escalator: Any = None
        self.store = store
        self.transport = transport
        self.allowed_chat_ids = tuple(str(c) for c in allowed_chat_ids)
        self.allowed_user_ids = frozenset(str(u) for u in allowed_user_ids)
        self.bot_token = bot_token
        self.signing_secret = signing_secret
        self.sandbox = sandbox
        self.clock = clock
        self._state_path = Path(state_path) if state_path is not None else None
        self._notified: set[tuple[str, str]] = self._load_notified()
        self._sent: dict[tuple[str, str], int] = {}
        self._seen_callbacks: dict[str, None] = {}
        self._max_seen = max_seen_callbacks

    def _load_notified(self) -> set[tuple[str, str]]:
        if self._state_path is None or not self._state_path.exists():
            return set()
        try:
            raw = json.loads(self._state_path.read_text(encoding="utf-8"))
            return {(str(pid), str(chat)) for pid, chat in raw["notified"]}
        except (OSError, ValueError, KeyError, TypeError):
            return set()  # unreadable state: re-send rather than hide a pending proposal

    def _save_notified(self) -> None:
        if self._state_path is None:
            return
        self._state_path.parent.mkdir(parents=True, exist_ok=True)
        temp = self._state_path.with_suffix(".tmp")
        temp.write_text(json.dumps({"notified": sorted(self._notified)}), encoding="utf-8")
        temp.replace(self._state_path)

    def _redact(self, text: str) -> str:
        return redact_secrets(text, extra_secrets=[self.bot_token]) if self.bot_token else text

    def notify_pending(self) -> list[dict[str, Any]]:
        """Send every still-pending proposal once per allowed chat; returns the new deliveries."""
        deliveries: list[dict[str, Any]] = []
        for proposal in self.store.get_pending(now=self.clock()):
            text = self._redact(
                format_approval_message(proposal, now=self.clock(), sandbox=self.sandbox)
            )
            for chat in self.allowed_chat_ids:
                key = (proposal.proposal_id, chat)
                if key in self._notified:
                    continue
                try:
                    response = self.transport.send_message(
                        chat,
                        text,
                        reply_markup=approval_keyboard(proposal.proposal_id),
                        parse_mode="HTML",
                    )
                except Exception as exc:  # noqa: BLE001 - retried next pass, nothing marked sent
                    logger.warning(
                        "approval telegram send failed: %s: %s",
                        type(exc).__name__,
                        self._redact(str(exc)),
                    )
                    continue
                self._notified.add(key)
                self._save_notified()
                message_id = (
                    response.get("message_id") if isinstance(response, dict) else None
                )
                if isinstance(message_id, int):
                    self._sent[key] = message_id
                deliveries.append({"proposal_id": proposal.proposal_id, "chat_id": chat})
        return deliveries

    def handle_update(self, update: dict[str, Any]) -> None:
        query = update.get("callback_query")
        if not isinstance(query, dict):
            return
        callback_id = str(query.get("id", ""))
        user_id = str((query.get("from") or {}).get("id", ""))
        message = query.get("message") or {}
        chat_id = str((message.get("chat") or {}).get("id", ""))
        if user_id not in self.allowed_user_ids or chat_id not in self.allowed_chat_ids:
            return  # unknown caller: no answer, no state change, nothing revealed
        parts = str(query.get("data", "")).split(":")
        if len(parts) == 3 and parts[0] == "inc" and parts[2] == "ack":
            self._handle_incident_ack(parts[1], user_id, chat_id, message, callback_id)
            return
        if len(parts) != 3 or parts[0] != CALLBACK_PREFIX or parts[2] not in {"a", "r"}:
            return
        proposal_id, approve = parts[1], parts[2] == "a"
        if callback_id in self._seen_callbacks:
            self.transport.answer_callback(callback_id, "Permintaan ini sudah diproses.")
            return
        self._seen_callbacks[callback_id] = None
        while len(self._seen_callbacks) > self._max_seen:
            self._seen_callbacks.pop(next(iter(self._seen_callbacks)))
        now = self.clock()
        operator = f"telegram:{user_id}"
        verdict = self._decide(proposal_id, operator, approve, now, nonce=callback_id)
        self.transport.answer_callback(callback_id, verdict[0])
        message_id = message.get("message_id")
        if verdict[1] and isinstance(message_id, int):
            self.transport.edit_message(chat_id, message_id, self._redact(verdict[1]))

    def _handle_incident_ack(
        self, raw_id: str, user_id: str, chat_id: str, message: dict[str, Any], callback_id: str
    ) -> None:
        escalator = self.incident_escalator
        if escalator is None or not raw_id.isdigit():
            return
        if callback_id in self._seen_callbacks:
            self.transport.answer_callback(callback_id, "Permintaan ini sudah diproses.")
            return
        self._seen_callbacks[callback_id] = None
        while len(self._seen_callbacks) > self._max_seen:
            self._seen_callbacks.pop(next(iter(self._seen_callbacks)))
        answer, replacement = escalator.handle_ack(int(raw_id), f"telegram:{user_id}")
        self.transport.answer_callback(callback_id, answer)
        message_id = message.get("message_id")
        if replacement and isinstance(message_id, int):
            self.transport.edit_message(chat_id, message_id, self._redact(replacement))

    def _decide(
        self, proposal_id: str, operator: str, approve: bool, now: datetime, *, nonce: str
    ) -> tuple[str, str | None]:
        current = self.store.get(proposal_id)
        if current is None:
            return "Proposal tidak ditemukan.", None
        by = operator.split(":")[-1]
        if approve and self.approval_gate is not None:
            reason = self.approval_gate(current)
            if reason is not None:
                return f"Persetujuan diblokir: {reason}.", None
        try:
            if approve:
                token = None
                if self.signing_secret is not None:
                    token = generate_approval_token(
                        proposal_id, operator, current.expires_at, self.signing_secret, nonce=nonce
                    )
                self.store.approve(
                    proposal_id,
                    operator_id=operator,
                    at=now,
                    reason="TELEGRAM_APPROVED",
                    token=token,
                    nonce=nonce if token else None,
                )
                return "Order disetujui.", f"✅ DISETUJUI oleh {by} · {proposal_id}"
            self.store.reject(proposal_id, operator_id=operator, at=now, reason="TELEGRAM_REJECTED")
            return "Order ditolak.", f"❌ DITOLAK oleh {by} · {proposal_id}"
        except TimeoutError:
            return "Proposal sudah kedaluwarsa.", f"⌛ KEDALUWARSA · {proposal_id}"
        except ValueError:
            status = self.store.get(proposal_id)
            label = status.status.value if status is not None else "UNKNOWN"
            return f"Proposal sudah diputuskan ({label}).", None
        except PermissionError:
            return "Persetujuan ditolak oleh pemeriksaan keamanan.", None


# ---- runner -------------------------------------------------------------------------------


class ApprovalTelegramRunner:
    """Long-polls Telegram: sends new proposals, then applies button presses, forever."""

    def __init__(self, bridge: ApprovalTelegramBridge, api: Any, *, poll_timeout: int = 20) -> None:
        self.bridge = bridge
        self.api = api
        self.poll_timeout = poll_timeout
        self._offset: int | None = None
        self.failures = 0  # consecutive failed polls: the loop backs off instead of 1/s
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None

    def run_once(self) -> None:
        try:
            self.bridge.notify_pending()
        except Exception as exc:  # noqa: BLE001 - one bad pass must not stop the loop
            logger.warning("approval telegram notify pass failed: %s", type(exc).__name__)
        if self.bridge.incident_escalator is not None:
            try:
                self.bridge.incident_escalator.run_once()
            except Exception:  # noqa: BLE001
                logger.warning("incident escalation pass failed")
        try:
            updates = self.api.get_updates(self._offset, timeout=self.poll_timeout)
        except Exception as exc:  # noqa: BLE001
            self.failures += 1
            # The request URL carries the token: the message is redacted before it is logged.
            logger.warning(
                "approval telegram poll failed (%d in a row): %s: %s",
                self.failures,
                type(exc).__name__,
                self.bridge._redact(str(exc)),  # noqa: SLF001
            )
            return
        self.failures = 0
        for update in updates:
            update_id = update.get("update_id")
            if isinstance(update_id, int):
                self._offset = update_id + 1
            try:
                self.bridge.handle_update(update)
            except Exception:  # noqa: BLE001
                continue

    def start(self, interval: float = 1.0) -> None:
        if self._thread is not None and self._thread.is_alive():
            return
        self._stop.clear()

        def loop() -> None:
            while not self._stop.is_set():
                self.run_once()
                self._stop.wait(self.next_wait(interval))

        self._thread = threading.Thread(target=loop, name="approval-telegram", daemon=True)
        self._thread.start()

    def next_wait(self, interval: float) -> float:
        """The pause before the next pass: doubles per failed poll, at most 5 minutes."""
        return min(300.0, interval * 2 ** min(self.failures, 16)) if self.failures else interval

    def stop(self) -> None:
        self._stop.set()
        if self._thread is not None:
            self._thread.join(timeout=5)


def telegram_from_env(
    store: ManualApprovalStore,
    environ: Mapping[str, str],
    *,
    sandbox: bool = False,
    signing_secret: bytes | str | None = None,
    state_path: Path | None = None,
) -> ApprovalTelegramRunner | None:
    """Build the runner only when a token AND an allow-list are both configured.

    Deliberately not TELEGRAM_BOT_TOKEN: Telegram lets one process poll a bot, so reusing the
    legacy bot's token here would steal its updates. Create a separate bot for approvals.
    """
    token = (environ.get(TOKEN_ENV) or "").strip()
    raw_ids = environ.get(CHAT_IDS_ENV) or ""
    allowed = [c.strip() for c in raw_ids.split(",") if c.strip()]
    if not token or not allowed:
        return None
    api = TelegramBotApi(token)
    bridge = ApprovalTelegramBridge(
        store,
        api,
        allowed_chat_ids=allowed,
        allowed_user_ids=allowed,
        bot_token=token,
        signing_secret=signing_secret,
        sandbox=sandbox,
        state_path=state_path,
    )
    return ApprovalTelegramRunner(bridge, api)


def attach_incident_escalation(
    runner: ApprovalTelegramRunner | None, incidents: Any, environ: Mapping[str, str]
) -> Any:
    """Escalate observed incidents through this runner's bot; None when nothing can be attached.

    Returns the escalator (or None when the bot is not configured, no incident store exists, or the
    operator switched escalation off with `INDODAX_INCIDENT_ESCALATION=off`).
    """
    from indodax_lab.control.incident_escalation import IncidentEscalator, policy_from_env

    policy = policy_from_env(environ)
    if runner is None or incidents is None or policy is None:
        return None
    bridge = runner.bridge
    transport = getattr(bridge, "transport", None)
    if transport is None:
        return None
    escalator = IncidentEscalator(
        incidents, transport, chat_ids=bridge.allowed_chat_ids, policy=policy,
        bot_token=bridge.bot_token, clock=bridge.clock,
    )
    bridge.incident_escalator = escalator
    return escalator


# ---- real transport -----------------------------------------------------------------------


class TelegramBotApi:
    """Minimal Bot API client (stdlib only). Errors never include the token."""

    def __init__(self, bot_token: str, *, timeout: float = 15.0) -> None:
        self._token = bot_token
        self._timeout = timeout

    def _call(self, method: str, payload: dict[str, Any], timeout: float | None = None) -> Any:
        request = urllib.request.Request(
            f"https://api.telegram.org/bot{self._token}/{method}",
            data=json.dumps(payload).encode(),
            headers={"Content-Type": "application/json"},
        )
        try:
            with urllib.request.urlopen(request, timeout=timeout or self._timeout) as response:  # noqa: S310
                body = json.loads(response.read().decode())
        except (urllib.error.URLError, TimeoutError, ValueError) as exc:
            raise RuntimeError(f"TELEGRAM_{method.upper()}_FAILED:{type(exc).__name__}") from None
        if not body.get("ok"):
            raise RuntimeError(f"TELEGRAM_{method.upper()}_REJECTED")
        return body.get("result")

    def send_message(self, chat_id, text, reply_markup=None, parse_mode="HTML"):
        payload: dict[str, Any] = {"chat_id": chat_id, "text": text, "parse_mode": parse_mode}
        if reply_markup is not None:
            payload["reply_markup"] = reply_markup
        return self._call("sendMessage", payload)

    def answer_callback(self, callback_id, text):
        self._call("answerCallbackQuery", {"callback_query_id": callback_id, "text": text})

    def edit_message(self, chat_id, message_id, text):
        self._call(
            "editMessageText",
            {"chat_id": chat_id, "message_id": message_id, "text": text, "parse_mode": "HTML"},
        )

    def get_updates(self, offset: int | None, timeout: int = 20) -> Sequence[dict[str, Any]]:
        payload: dict[str, Any] = {"timeout": timeout, "allowed_updates": ["callback_query"]}
        if offset is not None:
            payload["offset"] = offset
        return self._call("getUpdates", payload, timeout=timeout + 10) or []
