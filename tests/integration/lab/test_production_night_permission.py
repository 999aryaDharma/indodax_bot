"""Night permission in the live trader (CR-20261219): same simulated exchange as the live tests."""

from __future__ import annotations

import sys
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent))
import test_production_live_trader as live  # noqa: E402

from indodax_lab.control.approval import ManualApprovalStore, ProposalStatus  # noqa: E402

world = live.world  # the shared fixture
NIGHT_NOW = datetime(2026, 10, 22, 17, 0, 30, tzinfo=UTC)  # 01:00:30 WITA


@pytest.fixture(autouse=True)
def _at_night(monkeypatch) -> None:
    monkeypatch.setattr(live, "START", NIGHT_NOW)


def _active(world):
    trader = live._ready(world)
    assert trader.set_night(True, actor="telegram:7") is None
    return trader


def test_a_night_entry_goes_out_without_a_tap_and_the_owner_is_told(world) -> None:
    trader = _active(world)
    assert live._signal(world, trader) == []  # nothing is left waiting for a button
    [proposal] = trader.approvals.get_all()
    assert proposal.status == ProposalStatus.APPROVED
    assert proposal.decided_by == "night-permission:2026-10-22"
    assert world.exchange.submitted == []  # approved only: the sync still runs every check
    world.clock.advance(seconds=15)
    trader.sync()
    [sent] = world.exchange.submitted
    assert sent.original_qty == proposal.order.desired_qty
    assert any("Izin malam" in n and "BTC/IDR" in n for n in world.notes)
    assert trader.night_view().used_entries == 1


def test_without_the_permission_the_proposal_waits_as_before(world) -> None:
    trader = live._ready(world)
    assert len(live._signal(world, trader)) == 1
    world.clock.advance(seconds=15)
    trader.sync()
    assert world.exchange.submitted == []


def test_before_the_window_opens_the_proposal_waits(world, monkeypatch) -> None:
    monkeypatch.setattr(live, "START", datetime(2026, 10, 22, 14, 0, 30, tzinfo=UTC))  # 22:00
    world.clock.now = live.START
    trader = _active(world)
    assert len(live._signal(world, trader)) == 1


def test_over_the_night_limit_the_proposal_waits_for_the_owner(world) -> None:
    trader = _active(world)
    for pid in ("a", "b"):
        assert trader.night.reserve(world.clock(), proposal_id=pid, pair="eth_idr",
                                    risk_idr=Decimal("1"), unsent=frozenset()) is None
    assert len(live._signal(world, trader)) == 1
    assert any("batas 2 order" in n for n in world.notes)


def test_every_execution_check_still_applies(world) -> None:
    trader = _active(world)
    live._signal(world, trader)
    world.exchange.price[live.PAIR] = live.PRICE * Decimal("1.01")  # the ask ran away
    world.clock.advance(seconds=15)
    trader.sync()
    assert world.exchange.submitted == []
    [proposal] = trader.approvals.get_all()
    assert trader.book.blocked[proposal.proposal_id] == "ASK_DRIFT"
    world.clock.advance(minutes=11)
    trader.sync()
    assert trader.night_view().used_entries == 0  # never sent: the slot is free again


def _kill(world, trader) -> None:
    trader.risk_engine.trigger_kill_switch("OWNER")


def _pause(world, trader) -> None:
    world.paused["value"] = True


def _mismatch(world, trader) -> None:
    world.exchange.balances["idr"] -= Decimal("50000")  # money moved outside the bot


def _halt(world, trader) -> None:
    trader.risk_engine.risk_manager.is_halted = True


@pytest.mark.parametrize(("fault", "reason"), [
    (_kill, "KILL_SWITCH"), (_pause, "ENTRIES_PAUSED"), (_mismatch, "RECONCILIATION"),
    (_halt, "RISK_HALTED"),
])
def test_a_fault_ends_the_permission_and_healing_does_not_bring_it_back(
    world, fault, reason
) -> None:
    trader = _active(world)
    fault(world, trader)
    world.clock.advance(seconds=15)
    trader.sync()
    view = trader.night_view()
    assert (view.status, view.end_reason) == ("LAPSED", reason)
    assert any("Izin malam berhenti" in n for n in world.notes)
    assert trader.set_night(True, actor="telegram:7") == reason
    world.paused["value"] = False
    world.clock.advance(seconds=15)
    trader.sync()
    assert trader.night_view().status == "LAPSED"


def test_one_failed_read_does_not_end_the_night(world, monkeypatch) -> None:
    trader = _active(world)
    good = trader.coordinator.run
    monkeypatch.setattr(trader.coordinator, "run", lambda **_k: (_ for _ in ()).throw(OSError()))
    world.clock.advance(seconds=15)
    trader.sync()
    assert trader.night_view().status == "ACTIVE"
    assert len(live._signal(world, trader)) == 0 and trader.approvals.get_all() == ()
    monkeypatch.setattr(trader.coordinator, "run", good)
    world.clock.advance(seconds=15)
    trader.sync()
    assert trader.night_view().status == "ACTIVE"


def test_a_restart_ends_it(world) -> None:
    _active(world)
    trader = world.build()
    assert (trader.night_view().status, trader.night_view().end_reason) == (
        "LAPSED", "TRADER_RESTARTED")


def test_eight_oclock_ends_it_once_with_a_summary(world) -> None:
    trader = _active(world)
    live._signal(world, trader)
    world.clock.advance(seconds=15)
    trader.sync()
    world.clock.now = datetime(2026, 10, 22, 23, 59, 55, tzinfo=UTC)  # 07:59:55 WITA
    trader.sync()
    assert trader.night_view().status == "ACTIVE"
    world.clock.now = datetime(2026, 10, 23, 0, 0, 5, tzinfo=UTC)
    trader.sync()
    trader.sync()
    [summary] = [n for n in world.notes if "Izin malam selesai" in n]
    assert "BTC/IDR" in summary and "1 dari 2" in summary
    assert trader.night_view().status == "OFF"  # tonight is a new night


def test_a_signed_store_accepts_the_night_approval(world) -> None:
    trader = live._ready(world)
    signed = ManualApprovalStore(persistence_path=trader.root / "signed.json",
                                 signing_secret="s3cret")
    trader.approvals = trader.emitter._store = trader.pipeline.approval_store = signed
    assert trader.set_night(True, actor="telegram:7") is None
    live._signal(world, trader)
    world.clock.advance(seconds=15)
    trader.sync()
    assert len(world.exchange.submitted) == 1


def test_switching_off_also_stops_an_entry_that_was_not_sent_yet(world) -> None:
    trader = _active(world)
    live._signal(world, trader)
    assert trader.set_night(False, actor="telegram:7") is None
    world.clock.advance(seconds=15)
    trader.sync()
    assert world.exchange.submitted == []
    [proposal] = trader.approvals.get_all()
    assert trader.book.blocked[proposal.proposal_id] == "NIGHT_PERMISSION_OFF"
