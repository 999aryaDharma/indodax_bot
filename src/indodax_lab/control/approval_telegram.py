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
    ProposalStatus,
    generate_approval_token,
)
from indodax_lab.control.night_permission import NIGHT_REASON_TEXT, night_text
from indodax_lab.execution.entry_ttl import ENTRY_PRICE_TOLERANCE
from indodax_lab.reporting.telegram import redact_secrets

logger = logging.getLogger("approval_telegram")
WITA = timezone(timedelta(hours=8), "WITA")
CALLBACK_PREFIX = "apr"
NIGHT_PREFIX = "ngt"
MAX_EDIT_ATTEMPTS = 5  # then a decided message is left as is (deleted or already edited)
TOKEN_ENV = "INDODAX_APPROVAL_BOT_TOKEN"
CHAT_IDS_ENV = "INDODAX_APPROVAL_CHAT_IDS"
_PAIR_QUOTES = ("idr", "usdt", "usd")


class ApprovalTransport(Protocol):
    def send_message(
        self, chat_id: str, text: str, reply_markup: dict | None = None, parse_mode: str = "HTML"
    ) -> Any: ...

    def answer_callback(self, callback_id: str, text: str) -> None: ...

    def edit_message(
        self, chat_id: str, message_id: int, text: str, reply_markup: dict | None = None
    ) -> None: ...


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


def approval_costs(
    proposal: PendingProposal, fee_rate: Decimal | None
) -> tuple[Decimal, Decimal] | None:
    """(entry fee + exit fee at the stop, risk if stopped including both fees) at `fee_rate`.

    None when the rate, the plan or the limit price is unknown: an estimate is never invented.
    """
    order, plan = proposal.order, proposal.plan
    if fee_rate is None or plan is None or order.limit_price is None:
        return None
    fees = (order.limit_price + plan.stop_loss) * order.desired_qty * fee_rate
    return fees, plan.risk_per_unit * order.desired_qty + fees


def max_entry_price(proposal: PendingProposal) -> Decimal | None:
    """The highest best ask at which the trader still submits this entry (drift rule)."""
    price = proposal.order.limit_price
    return None if price is None else price * (1 + ENTRY_PRICE_TOLERANCE)


def _wita(moment: datetime) -> str:
    return moment.astimezone(WITA).strftime("%Y-%m-%d %H:%M")


def format_approval_message(
    proposal: PendingProposal,
    *,
    now: datetime | None = None,
    sandbox: bool = False,
    context: Mapping[str, Any] | None = None,
) -> str:
    """HTML message for one proposal. Every dynamic value is escaped.

    `context` carries what the backend knows beyond the proposal (mode, fee rate, policy pool,
    bot exposure); a missing value is shown as unavailable, never as zero.
    """
    order, plan = proposal.order, proposal.plan
    context = context or {}
    esc = html.escape
    side = str(getattr(order.side, "value", order.side)).lower()
    action = "BELI" if side == "buy" else "JUAL"
    price = order.limit_price
    pool, exposure, mode = context.get("pool"), context.get("exposure"), context.get("mode")
    fee_rate = context.get("fee_rate")
    lines: list[str] = []
    if sandbox:
        lines.append("🧪 <b>SANDBOX LOKAL — tidak menyentuh bursa</b>")
    head = f"🔔 <b>{action} {esc(_pair_label(order.pair))}</b> — butuh persetujuan"
    lines.append(head)
    if plan is not None:
        lines.append(f"Agent: <code>{esc(plan.strategy_id)}</code> · {esc(plan.agent_kind)}")
        lines.append(f"Sinyal bar: {_wita(plan.signal_at)} WITA")
    else:
        lines.append("Agent: TIDAK TERSEDIA")
    lines.append(f"Mode: {esc(str(mode)) if mode else 'TIDAK TERSEDIA'}")
    if mode and mode != "MANUAL_APPROVAL" and not sandbox:  # the sandbox executes in any mode
        lines.append("⚠️ Di mode ini approval TIDAK akan dieksekusi.")
    lines.append("")
    if price is not None:
        notional = price * order.desired_qty
        lines.append(f"Entry: Rp {_id_number(price)}")
        lines.append(f"Jumlah: {_qty(order.desired_qty)} {esc(order.pair.split('_')[0].upper())}")
        share = (
            f" ({_id_number(notional / pool * 100, 2)}% dari pool Rp {_id_number(pool)})"
            if pool else " (% pool TIDAK TERSEDIA)"
        )
        lines.append(f"Nilai: Rp {_id_number(notional)}{share}")
    else:
        lines.append(f"Jumlah: {_qty(order.desired_qty)} (harga pasar)")
    lines.append(
        f"Eksposur bot saat ini (harga beli): Rp {_id_number(exposure)}" if exposure is not None
        else "Eksposur bot saat ini (harga beli): TIDAK TERSEDIA"
    )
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
        risk = plan.risk_per_unit * order.desired_qty
        costs = approval_costs(proposal, fee_rate)
        if costs is not None:
            rate = _id_number(fee_rate * 100, 2)
            lines.append(f"Risiko jika SL kena ≈ Rp {_id_number(risk)} + fee ≈ "
                         f"Rp {_id_number(costs[1])}")
            lines.append(f"Estimasi fee masuk + keluar di SL: Rp {_id_number(costs[0])} "
                         f"(tarif {rate}% per sisi)")
        else:
            lines.append(f"Risiko jika SL kena: Rp {_id_number(risk)} (fee TIDAK TERSEDIA)")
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
    ceiling = max_entry_price(proposal)
    if ceiling is not None:
        tolerance = _id_number(ENTRY_PRICE_TOLERANCE * 100, 2).rstrip("0").rstrip(",")
        lines.append(f"Dieksekusi hanya jika ask ≤ Rp {_id_number(ceiling)} "
                     f"(entry +{tolerance}%) sebelum {expiry} WITA")
    lines.append(
        f"Berlaku sampai {_wita(proposal.expires_at)} WITA · "
        f"ID <code>{esc(proposal.proposal_id)}</code>"
    )
    return redact_secrets("\n".join(lines))


def decided_message_text(proposal: PendingProposal, now: datetime) -> str | None:
    """Replacement text for a delivered approval message once it can no longer be decided."""
    pid = html.escape(proposal.proposal_id)
    pair = html.escape(_pair_label(proposal.order.pair))
    channel = {"dashboard": "dashboard", "night-permission": "izin malam"}.get(
        (proposal.decided_by or "").split(":")[0], "Telegram"
    )
    if proposal.status == ProposalStatus.APPROVED:
        return f"✅ {pair} disetujui via {channel} · <code>{pid}</code>"
    if proposal.status == ProposalStatus.REJECTED:
        return f"❌ {pair} ditolak via {channel} · <code>{pid}</code>"
    if proposal.status == ProposalStatus.EXPIRED or now > proposal.expires_at:
        return f"⌛ {pair} kedaluwarsa · <code>{pid}</code>"
    return None


def approval_keyboard(proposal_id: str) -> dict[str, Any]:
    return {
        "inline_keyboard": [
            [
                {"text": "✅ SETUJUI", "callback_data": f"{CALLBACK_PREFIX}:{proposal_id}:a"},
                {"text": "❌ TOLAK", "callback_data": f"{CALLBACK_PREFIX}:{proposal_id}:r"},
            ]
        ]
    }


def night_keyboard(night: str, *, active: bool, ask: bool = False) -> dict[str, Any]:
    def button(text: str, action: str) -> dict[str, str]:
        return {"text": text, "callback_data": f"{NIGHT_PREFIX}:{night}:{action}"}

    if active:
        return {"inline_keyboard": [[button("Matikan", "off")]]}
    row = [button("✅ Aktifkan", "on")]
    return {"inline_keyboard": [[*row, button("Lewati", "skip")] if ask else row]}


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
        # Optional: () -> {"mode", "fee_rate", "pool", "exposure"} shown in each proposal message.
        self.approval_context: Callable[[], Mapping[str, Any]] | None = None
        # Optional incident escalation sharing this bot (one process may poll a bot's updates).
        self.incident_escalator: Any = None
        # Optional live trader owning the night permission (CR-20261219).
        self.night: Any = None
        self.store = store
        self.transport = transport
        self.allowed_chat_ids = tuple(str(c) for c in allowed_chat_ids)
        self.allowed_user_ids = frozenset(str(u) for u in allowed_user_ids)
        self.bot_token = bot_token
        self.signing_secret = signing_secret
        self.sandbox = sandbox
        self.clock = clock
        self._state_path = Path(state_path) if state_path is not None else None
        self._sent: dict[tuple[str, str], int] = {}  # delivered message ids, edited when decided
        self._edit_failures: dict[tuple[str, str], int] = {}
        self._notified: set[tuple[str, str]] = self._load_notified()
        self._seen_callbacks: dict[str, None] = {}
        self._max_seen = max_seen_callbacks

    def _load_notified(self) -> set[tuple[str, str]]:
        if self._state_path is None or not self._state_path.exists():
            return set()
        try:
            raw = json.loads(self._state_path.read_text(encoding="utf-8"))
            notified = {(str(pid), str(chat)) for pid, chat in raw["notified"]}
            sent = {(str(pid), str(chat)): int(mid) for pid, chat, mid in raw.get("messages", [])}
        except (OSError, ValueError, KeyError, TypeError):
            return set()  # unreadable state: re-send rather than hide a pending proposal
        self._sent = sent
        return notified

    def _save_notified(self) -> None:
        if self._state_path is None:
            return
        self._state_path.parent.mkdir(parents=True, exist_ok=True)
        temp = self._state_path.with_suffix(".tmp")
        messages = sorted([pid, chat, mid] for (pid, chat), mid in self._sent.items())
        temp.write_text(
            json.dumps({"notified": sorted(self._notified), "messages": messages}),
            encoding="utf-8",
        )
        temp.replace(self._state_path)

    def _redact(self, text: str) -> str:
        return redact_secrets(text, extra_secrets=[self.bot_token]) if self.bot_token else text

    def broadcast(self, text: str) -> None:
        """Send a plain-text notice to every allowed chat (escaped for HTML, token redacted)."""
        for chat in self.allowed_chat_ids:
            try:
                self.transport.send_message(chat, html.escape(self._redact(text)))
            except Exception:  # noqa: BLE001 - a lost notification never changes a decision
                logger.warning("telegram notify failed")

    def _context(self) -> Mapping[str, Any] | None:
        if self.approval_context is None:
            return None
        try:
            return self.approval_context()
        except Exception:  # noqa: BLE001 - unknown context is shown as unavailable
            return None

    def notify_pending(self) -> list[dict[str, Any]]:
        """Send every still-pending proposal once per allowed chat; returns the new deliveries.

        Afterwards, messages of proposals that were decided elsewhere or expired are edited so
        their buttons disappear (`finalize_messages`).
        """
        deliveries: list[dict[str, Any]] = []
        pending = self.store.get_pending(now=self.clock())
        context = self._context() if pending else None
        for proposal in pending:
            text = self._redact(
                format_approval_message(
                    proposal, now=self.clock(), sandbox=self.sandbox, context=context
                )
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
                message_id = (
                    response.get("message_id") if isinstance(response, dict) else None
                )
                if isinstance(message_id, int):
                    self._sent[key] = message_id
                self._save_notified()
                deliveries.append({"proposal_id": proposal.proposal_id, "chat_id": chat})
        self.finalize_messages()
        return deliveries

    def prompt_night(self) -> None:
        """Ask once per evening whether tonight's permission should be on (CR-20261219)."""
        if self.night is None or not self.night.night_prompt_due():
            return
        view = self.night.night_view()
        delivered = False
        for chat in self.allowed_chat_ids:
            try:
                self.transport.send_message(
                    chat, night_text(view),
                    reply_markup=night_keyboard(view.night, active=False, ask=True),
                )
                delivered = True
            except Exception as exc:  # noqa: BLE001 - asked again on the next pass
                logger.warning("night permission prompt failed: %s", type(exc).__name__)
        if delivered:
            self.night.night_prompted()

    def finalize_messages(self) -> int:
        """Edit delivered messages whose proposal is decided or expired; returns edits made.

        Editing without a keyboard removes the old buttons, so a stale message cannot be pressed.
        A failed edit is retried on the next pass, at most MAX_EDIT_ATTEMPTS times: a deleted or
        already-edited message fails permanently, and the old buttons stay inert anyway because
        the store refuses a second decision.
        """
        now = self.clock()
        edited = 0
        for key, message_id in list(self._sent.items()):
            proposal = self.store.get(key[0])
            text = decided_message_text(proposal, now) if proposal is not None else None
            if proposal is not None and text is None:
                continue
            if text is not None:
                try:
                    self.transport.edit_message(key[1], message_id, self._redact(text))
                except Exception as exc:  # noqa: BLE001 - retried next pass, then dropped
                    failures = self._edit_failures.get(key, 0) + 1
                    logger.warning(
                        "approval telegram edit failed (%d/%d): %s",
                        failures, MAX_EDIT_ATTEMPTS, type(exc).__name__,
                    )
                    if failures < MAX_EDIT_ATTEMPTS:
                        self._edit_failures[key] = failures
                        continue
                else:
                    edited += 1
            self._edit_failures.pop(key, None)
            del self._sent[key]
            self._save_notified()
        return edited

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
        if len(parts) == 3 and parts[0] == NIGHT_PREFIX and parts[2] in {"on", "off", "skip"}:
            self._handle_night(parts[1], parts[2], user_id, chat_id, message, callback_id)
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
            if self._sent.pop((proposal_id, chat_id), None) is not None:
                self._save_notified()

    def _handle_night(
        self, night: str, action: str, user_id: str, chat_id: str, message: dict[str, Any],
        callback_id: str,
    ) -> None:
        """Switch tonight's permission; the same message then shows its state and the way back."""
        if self.night is None:
            return
        if night != self.night.night_view().night:
            self.transport.answer_callback(callback_id, "Tombol ini untuk malam lain.")
            return
        answer = "Dilewati: entry malam ini menunggu persetujuanmu."
        if action != "skip":
            refused = self.night.set_night(action == "on", actor=f"telegram:{user_id}")
            if refused is not None:
                why = NIGHT_REASON_TEXT.get(refused, refused)
                self.transport.answer_callback(callback_id, f"Belum bisa diaktifkan: {why}.")
                return
            answer = "Izin malam aktif." if action == "on" else "Izin malam dimatikan."
        self.transport.answer_callback(callback_id, answer)
        message_id = message.get("message_id")
        if isinstance(message_id, int):
            view = self.night.night_view()
            active = view.status == "ACTIVE"
            text = night_text(view) if active else f"{night_text(view)}\n\n<b>{answer}</b>"
            self.transport.edit_message(
                chat_id, message_id, text, reply_markup=night_keyboard(night, active=active)
            )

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
        by, pid = html.escape(operator.split(":")[-1]), html.escape(proposal_id)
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
                return "Order disetujui.", f"✅ DISETUJUI oleh {by} · {pid}"
            self.store.reject(proposal_id, operator_id=operator, at=now, reason="TELEGRAM_REJECTED")
            return "Order ditolak.", f"❌ DITOLAK oleh {by} · {pid}"
        except TimeoutError:
            return "Proposal sudah kedaluwarsa.", f"⌛ KEDALUWARSA · {pid}"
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
        try:
            self.bridge.prompt_night()
        except Exception:  # noqa: BLE001
            logger.warning("night permission prompt pass failed")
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

    def edit_message(self, chat_id, message_id, text, reply_markup=None):
        payload = {
            "chat_id": chat_id, "message_id": message_id, "text": text, "parse_mode": "HTML",
        }
        if reply_markup is not None:
            payload["reply_markup"] = reply_markup
        self._call("editMessageText", payload)

    def get_updates(self, offset: int | None, timeout: int = 20) -> Sequence[dict[str, Any]]:
        payload: dict[str, Any] = {"timeout": timeout, "allowed_updates": ["callback_query"]}
        if offset is not None:
            payload["offset"] = offset
        return self._call("getUpdates", payload, timeout=timeout + 10) or []
