"""J6-10 disk capacity guards and staged-launch phase gates (Risk Policy v1.2).

Versioned values from ``docs/decisions/J6-RESOLUTIONS-2026-10.md`` §J6-10:
- Disk per mount: warn at 80% used, no-new-entry at 90% used, plus an
  absolute 5 GiB free floor. Decisions carry named reasons.
- Staged launch phase criteria are versioned evaluation data (not transfer
  staging in ``operations/staging.py``):
  phase-1 needs ≥30 days + ≥30 closed trades + 0 Critical incidents;
  phase-2 needs +30 days and drawdown < 50.000;
  phase-3 needs totals ≥90 days AND ≥100 trades (G3).
- v1.2 (owner, 2026-10-07): admission to phase-1 needs recorded evidence of
  a CRITICAL test message delivered to and acked on the approvals Telegram
  bot, and of a restore drill into a new root (backup -> transfer -> restore
  -> matching reconciliation). A rollback drill is not required.

Pure evaluation helpers; callers supply usage numbers (e.g. from
``operations/recovery.py`` mount resolution) and launch evidence.
"""

from __future__ import annotations

from decimal import Decimal

from pydantic import BaseModel, ConfigDict, Field

POLICY_ID = "risk-ops-launch"
POLICY_VERSION = "1.1.0"
STAGED_LAUNCH_POLICY_ID = "staged-launch"
STAGED_LAUNCH_POLICY_VERSION = "1.2.0"

DISK_WARN_FRACTION = 0.80
DISK_NO_NEW_ENTRY_FRACTION = 0.90
DISK_MIN_FREE_BYTES = 5 * 1024**3

PHASE2_MAX_DRAWDOWN_IDR = Decimal("50000")


class MountDecision(BaseModel):
    """Capacity verdict for one mount with named reasons."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    warn: bool
    allow_new_entry: bool
    reasons: tuple[str, ...] = ()


def evaluate_mount(used_fraction: float, free_bytes: int) -> MountDecision:
    """Apply warn/block thresholds; block on 90% used OR sub-5 GiB free."""
    reasons: list[str] = []
    warn = used_fraction >= DISK_WARN_FRACTION
    if warn:
        reasons.append("DISK_WARN_80_PCT")
    allow_new_entry = True
    if used_fraction >= DISK_NO_NEW_ENTRY_FRACTION:
        allow_new_entry = False
        reasons.append("DISK_NO_NEW_ENTRY_90_PCT")
    if free_bytes < DISK_MIN_FREE_BYTES:
        allow_new_entry = False
        reasons.append("DISK_MIN_FREE_5GIB")
    return MountDecision(warn=warn, allow_new_entry=allow_new_entry, reasons=tuple(reasons))


class StagedPhaseGate(BaseModel):
    """Versioned evaluation data for one staged-launch phase."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    phase: str
    policy_id: str = STAGED_LAUNCH_POLICY_ID
    policy_version: str = STAGED_LAUNCH_POLICY_VERSION
    min_days: int = Field(ge=0)
    min_closed_trades: int = Field(ge=0)
    max_critical_incidents: int = Field(ge=0)
    max_drawdown_idr: Decimal | None = None


STAGED_LAUNCH_PHASES: tuple[StagedPhaseGate, ...] = (
    StagedPhaseGate(phase="phase-1", min_days=30, min_closed_trades=30, max_critical_incidents=0),
    StagedPhaseGate(
        phase="phase-2",
        min_days=30,
        min_closed_trades=0,
        max_critical_incidents=0,
        max_drawdown_idr=PHASE2_MAX_DRAWDOWN_IDR,
    ),
    StagedPhaseGate(phase="phase-3", min_days=90, min_closed_trades=100, max_critical_incidents=0),
)


class PhaseVerdict(BaseModel):
    """Pass/fail verdict for a phase evaluation with named reasons."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    phase: str
    passed: bool
    reasons: tuple[str, ...]


def evaluate_staged_phase(
    phase: str,
    *,
    days: int,
    closed_trades: int,
    critical_incidents: int,
    drawdown_idr: Decimal,
) -> PhaseVerdict:
    """Check observed evidence against the versioned gate for ``phase``."""
    gate = next((g for g in STAGED_LAUNCH_PHASES if g.phase == phase), None)
    if gate is None:
        raise ValueError(f"UNKNOWN_PHASE:{phase}")
    reasons: list[str] = []
    if days < gate.min_days:
        reasons.append(f"INSUFFICIENT_DAYS:{days}<{gate.min_days}")
    if closed_trades < gate.min_closed_trades:
        reasons.append(f"INSUFFICIENT_TRADES:{closed_trades}<{gate.min_closed_trades}")
    if critical_incidents > gate.max_critical_incidents:
        reasons.append(f"CRITICAL_INCIDENTS:{critical_incidents}>0")
    if gate.max_drawdown_idr is not None and drawdown_idr >= gate.max_drawdown_idr:
        reasons.append(f"DRAWDOWN_AT_OR_ABOVE_LIMIT:{drawdown_idr}")
    if not reasons:
        reasons.append("PHASE_CRITERIA_MET")
    return PhaseVerdict(
        phase=phase,
        passed=not any(r.startswith(("INSUFFICIENT", "CRITICAL", "DRAWDOWN")) for r in reasons),
        reasons=tuple(reasons),
    )


def evaluate_phase1_admission(
    *,
    telegram_delivery_ack_evidence: str | None,
    restore_drill_evidence: str | None,
) -> PhaseVerdict:
    """Fail closed unless both v1.2 evidence references are recorded."""
    reasons: list[str] = []
    if not (telegram_delivery_ack_evidence or "").strip():
        reasons.append("MISSING_TELEGRAM_DELIVERY_ACK_EVIDENCE")
    if not (restore_drill_evidence or "").strip():
        reasons.append("MISSING_RESTORE_DRILL_EVIDENCE")
    passed = not reasons
    if passed:
        reasons.append("PHASE_ADMISSION_EVIDENCE_PRESENT")
    return PhaseVerdict(phase="phase-1-admission", passed=passed, reasons=tuple(reasons))
