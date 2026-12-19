"""One-night entry permission (CR-20261219).

The owner switches it on for tonight only. Between 23:00 and 08:00 WITA the trader may then approve
its own entry proposals, up to a number of orders and a total risk for the night. It replaces the
owner's tap and nothing else: sizing, price drift, liquidity, reconciliation, mode and kill switch
are still checked by the same code at execution time, and no central risk limit is widened.

This module keeps the durable record and the limits. The live trader owns it (single writer, under
the trader's own lock) and decides when a fault ends it.
"""

from __future__ import annotations

import json
import logging
import os
from collections.abc import Collection
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from pathlib import Path
from typing import Any, Literal

from pydantic import AwareDatetime, BaseModel, ConfigDict

logger = logging.getLogger("night_permission")

WITA = timezone(timedelta(hours=8), "WITA")
PROMPT_HOUR = 22  # the Telegram reminder; asked until midnight, never in the middle of the night
END_HOUR = 8
WINDOW = timedelta(hours=9)  # 23:00-08:00
#: Two orders fill both pair slots of Risk Policy v1.2, and two trades at its IDR 4,000 per-trade
#: cap are IDR 8,000, its BTC/ETH/SOL cluster cap. Higher needs a new risk policy, not a new number.
MAX_ENTRIES = 2
MAX_RISK_IDR = Decimal("8000")

#: Why entries are impossible right now, in the owner's words (shared with the trader's notes).
GATE_REASON_TEXT = {
    "MODE_NOT_MANUAL_APPROVAL": "trader tidak dalam mode MANUAL_APPROVAL (Resume dulu)",
    "ENTRIES_PAUSED": "entry sedang di-pause",
    "KILL_SWITCH": "kill switch aktif",
    "UNKNOWN_ORDER_PENDING": "ada order berstatus UNKNOWN yang belum terselesaikan",
    "RECONCILIATION": "rekonsiliasi belum sehat atau sudah basi",
}
NIGHT_REASON_TEXT = {
    **GATE_REASON_TEXT,
    "RISK_HALTED": "rem risiko (drawdown) aktif",
    "TRADER_RESTARTED": "trader dinyalakan ulang",
    "NIGHT_ENTRY_LIMIT": f"batas {MAX_ENTRIES} order malam ini sudah tercapai",
    "NIGHT_RISK_LIMIT": "batas total risiko malam ini akan terlewati",
    "RISK_UNKNOWN": "risiko order tidak bisa dihitung",
    "NIGHT_PERMISSION_FILE_UNREADABLE": "catatan izin malam rusak, batasnya tidak bisa dipastikan",
}

Status = Literal["ACTIVE", "OFF", "LAPSED", "FINISHED"]


class NightEntry(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    proposal_id: str
    pair: str
    risk_idr: Decimal
    at: AwareDatetime


class NightPermission(BaseModel):
    """What the owner allowed for one night, and what the trader did with it."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    night: str  # the WITA date of the evening it starts
    status: Status
    starts_at: AwareDatetime
    ends_at: AwareDatetime
    max_entries: int = MAX_ENTRIES
    max_risk_idr: Decimal = MAX_RISK_IDR
    activated_by: str
    activated_at: AwareDatetime
    ended_at: AwareDatetime | None = None
    end_reason: str | None = None
    entries: tuple[NightEntry, ...] = ()
    refused: tuple[str, ...] = ()  # "pair:reason" of proposals left for the owner


@dataclass(frozen=True)
class NightView:
    """Tonight's permission for the console and Telegram; OFF when nobody switched it on."""

    night: str
    status: Status
    starts_at: datetime
    ends_at: datetime
    max_entries: int
    max_risk_idr: Decimal
    used_entries: int
    used_risk_idr: Decimal
    activated_by: str | None
    end_reason: str | None
    blocked_reason: str | None


def window(now: datetime) -> tuple[str, datetime, datetime]:
    """(night, start, end) of the window that ends at the next 08:00 WITA after `now`."""
    local = now.astimezone(WITA)
    end = local.replace(hour=END_HOUR, minute=0, second=0, microsecond=0)
    if local >= end:
        end += timedelta(days=1)
    start = end - WINDOW
    return start.date().isoformat(), start, end


class NightPermissionStore:
    """Every night that was switched on, as one JSON file written atomically."""

    def __init__(self, path: Path) -> None:
        self.path = Path(path)
        self.unreadable = False
        self._nights: dict[str, NightPermission] = {}
        self._prompted: str | None = None
        if not self.path.exists():
            return
        try:
            raw = json.loads(self.path.read_text(encoding="utf-8"))
            self._nights = {
                key: NightPermission.model_validate(value) for key, value in raw["nights"].items()
            }
            self._prompted = raw.get("prompted")
        except (OSError, ValueError, KeyError, TypeError, AttributeError) as exc:
            # The trader must still start and run its exits, so this only refuses activation:
            # forgetting what the night already used would let it start counting from zero.
            self.unreadable = True
            logger.error("night permission file unreadable: %s", type(exc).__name__)

    def _save(self) -> None:
        if self.unreadable:
            return  # keep the damaged evidence
        temp = self.path.with_suffix(".tmp")
        body = {"prompted": self._prompted, "nights": {
            key: night.model_dump(mode="json") for key, night in self._nights.items()}}
        with temp.open("w", encoding="utf-8") as handle:
            handle.write(json.dumps(body, indent=2))
            handle.flush()
            os.fsync(handle.fileno())
        temp.replace(self.path)

    def _put(self, night: NightPermission, **changes: Any) -> NightPermission:
        self._nights = {**self._nights, night.night: night.model_copy(update=changes)}
        self._save()
        return self._nights[night.night]

    # -- reads ---------------------------------------------------------------------------------

    def current(self, now: datetime) -> NightPermission | None:
        return self._nights.get(window(now)[0])

    def active(self) -> NightPermission | None:
        """The night still marked ACTIVE, also when its end passed while nobody was looking."""
        return next((n for n in self._nights.values() if n.status == "ACTIVE"), None)

    def prompt_due(self, now: datetime) -> bool:
        night = self.current(now)
        return (
            not self.unreadable
            and now.astimezone(WITA).hour >= PROMPT_HOUR
            and self._prompted != window(now)[0]
            and (night is None or night.status != "ACTIVE")
        )

    # -- writes --------------------------------------------------------------------------------

    def mark_prompted(self, now: datetime) -> None:
        self._prompted = window(now)[0]
        self._save()

    def activate(self, now: datetime, actor: str) -> NightPermission:
        """Switch tonight on. What the night already used stays counted."""
        if self.unreadable:
            raise ValueError("NIGHT_PERMISSION_FILE_UNREADABLE")
        night = self.current(now)
        if night is None:
            key, start, end = window(now)
            night = NightPermission(night=key, status="OFF", starts_at=start, ends_at=end,
                                    activated_by=actor, activated_at=now)
        elif night.status == "ACTIVE":
            return night
        return self._put(night, status="ACTIVE", activated_by=actor, activated_at=now,
                         ended_at=None, end_reason=None)

    def end(self, now: datetime, status: Status, reason: str) -> NightPermission | None:
        night = self.active()
        if night is None:
            return None
        return self._put(night, status=status, ended_at=now, end_reason=reason)

    def reserve(
        self, now: datetime, *, proposal_id: str, pair: str, risk_idr: Decimal | None,
        unsent: Collection[str],
    ) -> str | None:
        """Count one entry against tonight before it is approved; the reason when it may not go.

        Written first, so a crash can lose an entry but never allow one too many. `unsent` names
        the proposals that certainly never reached the venue: they free their place again.
        """
        night = self.active()
        if night is None:
            return "NOT_ACTIVE"
        if not night.starts_at <= now < night.ends_at:
            return "OUTSIDE_WINDOW"
        used = [e for e in night.entries if e.proposal_id not in unsent]
        reason = None
        if risk_idr is None:
            reason = "RISK_UNKNOWN"
        elif len(used) >= night.max_entries:
            reason = "NIGHT_ENTRY_LIMIT"
        elif sum((e.risk_idr for e in used), risk_idr) > night.max_risk_idr:
            reason = "NIGHT_RISK_LIMIT"
        if reason is not None:
            self._put(night, refused=(*night.refused, f"{pair}:{reason}"))
            return reason
        entry = NightEntry(proposal_id=proposal_id, pair=pair, risk_idr=risk_idr, at=now)
        self._put(night, entries=(*night.entries, entry))
        return None


def night_view(
    store: NightPermissionStore, now: datetime, *, blocked_reason: str | None = None,
    unsent: Collection[str] = (),
) -> NightView:
    night = store.current(now)
    key, start, end = window(now)
    used = [e for e in night.entries if e.proposal_id not in unsent] if night else []
    return NightView(
        night=key, status=night.status if night else "OFF", starts_at=start, ends_at=end,
        max_entries=night.max_entries if night else MAX_ENTRIES,
        max_risk_idr=night.max_risk_idr if night else MAX_RISK_IDR,
        used_entries=len(used), used_risk_idr=sum((e.risk_idr for e in used), Decimal("0")),
        activated_by=night.activated_by if night else None,
        end_reason=night.end_reason if night else None,
        blocked_reason="NIGHT_PERMISSION_FILE_UNREADABLE" if store.unreadable else blocked_reason,
    )


def _rp(value: Decimal) -> str:
    return f"Rp {value:,.0f}".replace(",", ".")


def night_text(view: NightView) -> str:
    """The Telegram message (HTML; every value is ours, none comes from outside)."""
    hours = f"{view.starts_at.astimezone(WITA):%H:%M}–{view.ends_at.astimezone(WITA):%H:%M} WITA"
    if view.status == "ACTIVE":
        return "\n".join([
            f"🌙 <b>Izin malam AKTIF</b> · {hours}",
            f"Terpakai {view.used_entries} dari {view.max_entries} order, risiko "
            f"{_rp(view.used_risk_idr)} dari {_rp(view.max_risk_idr)}.",
            "Mati sendiri saat jam berakhir, trader restart, kill switch, order UNKNOWN atau "
            "rekonsiliasi bermasalah. Mematikannya tidak menutup posisi; stop loss tetap jalan.",
        ])
    lines = [
        f"🌙 <b>Izin malam</b> · {hours}",
        "Kalau diaktifkan, entry yang lolos semua pemeriksaan langsung dikirim tanpa menunggu "
        "tombolmu.",
        f"• Maksimal {view.max_entries} order beli",
        f"• Total risiko maksimal {_rp(view.max_risk_idr)} kalau semua stop loss kena (termasuk "
        "fee; harga yang melompati stop bisa membuatnya lebih besar)",
        "Hanya untuk malam ini. Tidak dijawab = tetap mati.",
    ]
    if view.blocked_reason:
        why = NIGHT_REASON_TEXT.get(view.blocked_reason, view.blocked_reason)
        lines.append(f"⚠️ Belum bisa diaktifkan: {why}.")
    return "\n".join(lines)
