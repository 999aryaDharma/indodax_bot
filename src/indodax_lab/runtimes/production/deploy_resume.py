"""Resume by itself after a planned deploy (CR-20261219-auto-resume).

Every start still enters RECOVERY with entries paused. A trader that stops cleanly leaves a note:
its code version, its release and whether it was trading. The next start uses that note once. Only
when the version changed, the release did not, and the trader was active before, does it press
Resume by itself, after several healthy reconciliations in a row and through the same gates as the
owner's button. A crash leaves no note and a host reboot keeps the version, so both wait for the
owner. To keep a deploy waiting, pause entries before it.
"""

from __future__ import annotations

import json
import logging
import os
import re
import uuid
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

from pydantic import AwareDatetime, BaseModel, ConfigDict

from indodax_lab.api.audit import record_command_audit
from indodax_lab.api.contracts.production import CommandReceipt
from indodax_lab.control.mode import ExecutionMode
from indodax_lab.control.night_permission import NIGHT_REASON_TEXT

logger = logging.getLogger("deploy_resume")

NOTE_NAME = "clean_stop.json"
HEALTHY_RUNS = 5  # reconciliations in a row, about 75 seconds
MAX_STOPPED = timedelta(minutes=15)
MAX_WAIT = timedelta(minutes=15)
ACTOR = "system:deploy"
_VERSION = re.compile(r"[0-9a-f]{40}")

REASON_TEXT = {
    **NIGHT_REASON_TEXT,
    "NO_CLEAN_STOP": "trader sebelumnya tidak berhenti dengan rapi (crash atau server mati)",
    "WAS_NOT_ACTIVE": "sebelum berhenti trader memang tidak sedang aktif",
    "SAME_VERSION": "ini restart biasa, bukan deploy versi baru",
    "VERSION_UNKNOWN": "versi kodenya tidak bisa dipastikan",
    "RELEASE_CHANGED": "daftar agen yang dirilis berubah",
    "STOPPED_TOO_LONG": "trader mati lebih dari 15 menit",
    "AGENTS_NOT_READY": "ada agen yang belum membaca data pasar terbaru",
    "UNPAUSE_FAILED": "entry tidak bisa dilepas dari tahan",
    "AUDIT_FAILED": "catatan audit tidak bisa ditulis",
}


class CleanStop(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    sha: str
    release_id: str
    active: bool
    stopped_at: AwareDatetime


def write_clean_stop(trader: Any, *, sha: str) -> None:
    """Leave the note; called last, once nothing in the process can write to the venue any more."""
    # shortcut: reads the trader's private gate, make it public if a third caller appears
    note = CleanStop(
        sha=sha, release_id=trader.release_id,
        active=trader._global_block_reason() is None,  # noqa: SLF001
        stopped_at=trader.clock(),
    )
    path = trader.root / NOTE_NAME
    temp = path.with_suffix(".tmp")
    with temp.open("w", encoding="utf-8") as handle:
        handle.write(note.model_dump_json())
        handle.flush()
        os.fsync(handle.fileno())
    temp.replace(path)


def take_clean_stop(root: Path) -> CleanStop | None:
    """Read the note and remove it: one stop can allow one Resume, whatever happens next."""
    path = Path(root) / NOTE_NAME
    try:
        text = path.read_text(encoding="utf-8")
    except FileNotFoundError:
        return None
    path.unlink()
    try:
        return CleanStop.model_validate(json.loads(text))
    except ValueError:
        logger.warning("clean stop note unreadable; waiting for the owner")
        return None


class DeployResume:
    """Watches the syncs of one start and resumes at most once."""

    def __init__(
        self, trader: Any, commands: Any, *, note: CleanStop | None, sha: str, audit_sink: Any
    ) -> None:
        self._trader = trader
        self._commands = commands
        self._audit_sink = audit_sink
        self._sha = sha
        self._started: datetime = trader.clock()
        self._revision = commands.get_revision()
        self._healthy = 0
        self._last_report_at: datetime | None = None
        reason = self._refusal(note)
        self.waiting = reason is None
        if reason is not None:
            self._give_up(reason)

    def _refusal(self, note: CleanStop | None) -> str | None:
        if note is None:
            return "NO_CLEAN_STOP"
        if not note.active:
            return "WAS_NOT_ACTIVE"
        if not _VERSION.fullmatch(note.sha) or not _VERSION.fullmatch(self._sha):
            return "VERSION_UNKNOWN"
        if note.sha == self._sha:
            return "SAME_VERSION"
        if note.release_id != self._trader.release_id:
            return "RELEASE_CHANGED"
        if not timedelta(0) <= self._started - note.stopped_at <= MAX_STOPPED:
            return "STOPPED_TOO_LONG"
        return None

    def _give_up(self, reason: str) -> None:
        self.waiting = False
        logger.info("no automatic resume: %s", reason)
        self._trader.notify(
            f"Trader menyala dan menunggu Resume darimu: {REASON_TEXT.get(reason, reason)}. "
            "Entry ditahan, stop loss tetap jalan."
        )

    def after_sync(self) -> None:
        """Call after every sync, also after one that raised."""
        if not self.waiting:
            return
        trader = self._trader
        with trader._lock:  # noqa: SLF001 - the gates and the mode change are one step
            if (
                trader.mode_store.get_effective_mode() != ExecutionMode.RECOVERY
                or self._commands.get_revision() != self._revision
            ):
                self.waiting = False  # the owner already decided
                logger.info("no automatic resume: the owner acted first")
                return
            reason = self._not_ready()
            if reason is None:
                self.waiting = False  # one attempt: a refused gate needs the owner
                self._resume()
                return
        if trader.clock() - self._started > MAX_WAIT:
            self._give_up(reason)

    def _not_ready(self) -> str | None:
        report = self._trader.report
        fresh = report is not None and report.evaluated_at != self._last_report_at
        self._last_report_at = report.evaluated_at if report is not None else None
        self._healthy = self._healthy + 1 if fresh and report.healthy else 0
        if self._healthy < HEALTHY_RUNS:
            return "RECONCILIATION"
        if self._trader.risk_engine.is_kill_switch_active:
            return "KILL_SWITCH"
        if any(s.status != "RUNNING" for s in self._trader.status.values()):
            return "AGENTS_NOT_READY"
        return self._trader.uncertain_reason()

    def _resume(self) -> None:
        request_id = f"auto-resume-{uuid.uuid4().hex}"

        def audit(status: str, effective: int | None) -> str:
            return record_command_audit(
                request_id=request_id, actor=ACTOR, actor_class="SYSTEM", command_type="resume",
                status=status, reason="DEPLOY_RESUME", expected_revision=self._revision,
                effective_revision=effective, details={"version": self._sha},
                audit_sink=self._audit_sink,
            )

        try:
            intent = audit("INTENT", None)  # the trail exists before the effect
        except Exception:  # noqa: BLE001 - no trail, no resume
            logger.exception("automatic resume: audit failed")
            self._give_up("AUDIT_FAILED")
            return
        failed = self._trader.resume(actor=ACTOR, reason="DEPLOY_RESUME")
        if failed:
            self._give_up(", ".join(failed))
            return
        # Same atomic step as the Resume command. A command the owner sent in this instant moves
        # the revision: the commit raises and entries stay paused.
        try:
            revision = self._commands.commit_applied(
                request_id=request_id, payload_hash="DEPLOY_RESUME",
                receipt=CommandReceipt(
                    request_id=request_id, command_type="resume", status="APPLIED", actor=ACTOR,
                    reason="DEPLOY_RESUME", expected_revision=self._revision,
                    effective_revision=self._revision + 1, created_at_utc=self._trader.clock(),
                    data={"entries_paused": False, "mode": ExecutionMode.MANUAL_APPROVAL.value},
                    audit_event_id=intent,
                ),
                expected_revision=self._revision, meta_updates={"entries_paused": "0"},
            )
        except Exception:  # noqa: BLE001 - entries are still paused
            logger.exception("automatic resume: commit failed")
            self._give_up("UNPAUSE_FAILED")
            return
        self._trader.notify(
            f"Resume otomatis setelah deploy versi {self._sha[:7]}: rekonsiliasi sehat "
            f"{HEALTHY_RUNS} kali berturut-turut, tidak ada order UNKNOWN. Entry tetap menunggu "
            "persetujuanmu."
        )
        try:
            audit("APPLIED", revision)
        except Exception:  # noqa: BLE001 - the INTENT record and the receipt already name it
            logger.exception("automatic resume: second audit record failed")
