"""J6-10 disk + staged-launch policy (Risk Policy v1.1) — RED."""

from __future__ import annotations

from decimal import Decimal

from indodax_lab.operations.capacity_launch_policy import (
    DISK_MIN_FREE_BYTES,
    DISK_NO_NEW_ENTRY_FRACTION,
    DISK_WARN_FRACTION,
    STAGED_LAUNCH_PHASES,
    STAGED_LAUNCH_POLICY_ID,
    STAGED_LAUNCH_POLICY_VERSION,
    evaluate_mount,
    evaluate_phase1_admission,
    evaluate_staged_phase,
)


def test_disk_warn_threshold_80pct() -> None:
    assert DISK_WARN_FRACTION == 0.80
    decision = evaluate_mount(used_fraction=0.80, free_bytes=10 * 1024**3)
    assert decision.warn is True
    assert "DISK_WARN_80_PCT" in decision.reasons
    assert evaluate_mount(used_fraction=0.79, free_bytes=10 * 1024**3).warn is False


def test_disk_no_new_entry_90pct() -> None:
    assert DISK_NO_NEW_ENTRY_FRACTION == 0.90
    decision = evaluate_mount(used_fraction=0.90, free_bytes=10 * 1024**3)
    assert decision.allow_new_entry is False
    assert "DISK_NO_NEW_ENTRY_90_PCT" in decision.reasons
    assert evaluate_mount(used_fraction=0.89, free_bytes=10 * 1024**3).allow_new_entry is True


def test_disk_absolute_floor_5gib() -> None:
    assert DISK_MIN_FREE_BYTES == 5 * 1024**3
    decision = evaluate_mount(used_fraction=0.10, free_bytes=5 * 1024**3 - 1)
    assert decision.allow_new_entry is False
    assert "DISK_MIN_FREE_5GIB" in decision.reasons
    assert evaluate_mount(used_fraction=0.10, free_bytes=5 * 1024**3).allow_new_entry is True


def test_staged_launch_policy_is_versioned() -> None:
    assert STAGED_LAUNCH_POLICY_ID == "staged-launch"
    assert STAGED_LAUNCH_POLICY_VERSION == "1.2.0"
    assert len(STAGED_LAUNCH_PHASES) == 3
    for phase in STAGED_LAUNCH_PHASES:
        assert phase.policy_id == STAGED_LAUNCH_POLICY_ID
        assert phase.policy_version == STAGED_LAUNCH_POLICY_VERSION


def test_phase1_needs_30d_30_trades_zero_critical() -> None:
    ok = evaluate_staged_phase(
        "phase-1", days=30, closed_trades=30, critical_incidents=0,
        drawdown_idr=Decimal("0"),
    )
    assert ok.passed is True
    assert evaluate_staged_phase(
        "phase-1", days=29, closed_trades=30, critical_incidents=0,
        drawdown_idr=Decimal("0"),
    ).passed is False
    assert evaluate_staged_phase(
        "phase-1", days=30, closed_trades=29, critical_incidents=0,
        drawdown_idr=Decimal("0"),
    ).passed is False
    assert evaluate_staged_phase(
        "phase-1", days=30, closed_trades=30, critical_incidents=1,
        drawdown_idr=Decimal("0"),
    ).passed is False


def test_phase2_needs_plus30d_and_dd_below_50000() -> None:
    ok = evaluate_staged_phase(
        "phase-2", days=30, closed_trades=0, critical_incidents=0,
        drawdown_idr=Decimal("49999"),
    )
    assert ok.passed is True
    assert evaluate_staged_phase(
        "phase-2", days=30, closed_trades=0, critical_incidents=0,
        drawdown_idr=Decimal("50000"),
    ).passed is False
    assert evaluate_staged_phase(
        "phase-2", days=29, closed_trades=0, critical_incidents=0,
        drawdown_idr=Decimal("0"),
    ).passed is False


def test_phase3_needs_g3_totals() -> None:
    ok = evaluate_staged_phase(
        "phase-3", days=90, closed_trades=100, critical_incidents=0,
        drawdown_idr=Decimal("0"),
    )
    assert ok.passed is True
    assert evaluate_staged_phase(
        "phase-3", days=89, closed_trades=100, critical_incidents=0,
        drawdown_idr=Decimal("0"),
    ).passed is False
    assert evaluate_staged_phase(
        "phase-3", days=90, closed_trades=99, critical_incidents=0,
        drawdown_idr=Decimal("0"),
    ).passed is False


def test_unknown_phase_rejects() -> None:
    import pytest

    with pytest.raises(ValueError, match="UNKNOWN_PHASE"):
        evaluate_staged_phase(
            "phase-9", days=90, closed_trades=100, critical_incidents=0,
            drawdown_idr=Decimal("0"),
        )


def test_phase1_admission_needs_delivery_and_restore_evidence() -> None:
    """J6-9/J6-10 v1.2: Telegram delivery+ack and a restore drill before phase-1."""
    blocked = evaluate_phase1_admission(
        telegram_delivery_ack_evidence=None, restore_drill_evidence="  "
    )
    assert blocked.passed is False
    assert blocked.phase == "phase-1-admission"
    assert "MISSING_TELEGRAM_DELIVERY_ACK_EVIDENCE" in blocked.reasons
    assert "MISSING_RESTORE_DRILL_EVIDENCE" in blocked.reasons

    half = evaluate_phase1_admission(
        telegram_delivery_ack_evidence="evidence/telegram-ack.json",
        restore_drill_evidence=None,
    )
    assert half.passed is False
    assert half.reasons == ("MISSING_RESTORE_DRILL_EVIDENCE",)

    ok = evaluate_phase1_admission(
        telegram_delivery_ack_evidence="evidence/telegram-ack.json",
        restore_drill_evidence="evidence/restore-drill.json",
    )
    assert ok.passed is True
    assert ok.reasons == ("PHASE_ADMISSION_EVIDENCE_PRESENT",)
