"""Automatic Resume after a deploy (CR-20261219-auto-resume), on the simulated exchange."""

from __future__ import annotations

import sys
from datetime import timedelta
from decimal import Decimal
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent))
import test_production_live_trader as live  # noqa: E402

from indodax_lab.api.routers.production_commands import ProductionCommandStore  # noqa: E402
from indodax_lab.control.mode import DurableModeStore, ExecutionMode  # noqa: E402
from indodax_lab.runtimes.production.deploy_resume import (  # noqa: E402
    HEALTHY_RUNS,
    DeployResume,
    take_clean_stop,
    write_clean_stop,
)

world = live.world  # the shared fixture
OLD, NEW = "a" * 40, "b" * 40


class Audit:
    def __init__(self) -> None:
        self.events: list[dict] = []

    def record(self, event: dict) -> str:
        self.events.append(event)
        return f"audit-{len(self.events)}"


def _running(world, commands):
    """A trader the owner resumed, stopped cleanly on the old version."""
    trader = live._ready(world)
    trader.entries_paused = commands.is_entries_paused
    return trader


def _boot(world, commands, *, sha: str = NEW, warm: bool = True):
    """What the trader process does at start: take the note, pause entries, start, watch syncs."""
    root = world.root
    note = take_clean_stop(root)
    trader = world.build()
    trader.entries_paused = commands.is_entries_paused
    commands.set_entries_paused(True)
    audit = Audit()
    resumer = DeployResume(trader, commands, note=note, sha=sha, audit_sink=audit)
    if warm:
        live._warm(trader)
    return trader, resumer, audit


def _syncs(world, trader, resumer, n: int) -> None:
    for _ in range(n):
        world.clock.advance(seconds=15)
        trader.sync()
        resumer.after_sync()


@pytest.fixture
def commands(tmp_path: Path, world):
    world.root = tmp_path / "prod"
    store = ProductionCommandStore(tmp_path / "commands.sqlite3")
    yield store
    store.close()


def _mode(trader) -> ExecutionMode:
    return trader.mode_store.get_effective_mode()


def test_a_deploy_resumes_by_itself_after_healthy_reconciliations(world, commands) -> None:
    write_clean_stop(_running(world, commands), sha=OLD)
    trader, resumer, audit = _boot(world, commands)
    _syncs(world, trader, resumer, HEALTHY_RUNS - 1)
    assert _mode(trader) == ExecutionMode.RECOVERY and commands.is_entries_paused()
    _syncs(world, trader, resumer, 1)
    assert _mode(trader) == ExecutionMode.MANUAL_APPROVAL and not commands.is_entries_paused()
    assert any("Resume otomatis" in n for n in world.notes)
    assert [e["status"] for e in audit.events] == ["INTENT", "APPLIED"]
    assert audit.events[0]["actor"] == "system:deploy"
    assert trader.mode_store.verify_journal_integrity()
    assert len(live._signal(world, trader)) == 1  # entries work again, and still need a tap


def test_the_note_is_used_once_so_a_crash_after_the_deploy_waits(world, commands) -> None:
    write_clean_stop(_running(world, commands), sha=OLD)
    _boot(world, commands)
    trader, resumer, _ = _boot(world, commands)  # no note was written: it crashed
    _syncs(world, trader, resumer, HEALTHY_RUNS + 2)
    assert _mode(trader) == ExecutionMode.RECOVERY
    assert any("crash" in n for n in world.notes)


def _paused(world, trader, commands) -> None:
    commands.set_entries_paused(True)


def _killed(world, trader, commands) -> None:
    trader.risk_engine.trigger_kill_switch("OWNER")


def _recovery(world, trader, commands) -> None:
    trader.mode_store = DurableModeStore(trader.root / "mode.json")  # restarted, never resumed


@pytest.mark.parametrize("before", [_paused, _killed, _recovery])
def test_a_trader_that_was_not_active_before_the_deploy_waits(world, commands, before) -> None:
    trader = _running(world, commands)
    before(world, trader, commands)
    write_clean_stop(trader, sha=OLD)
    trader, resumer, _ = _boot(world, commands)
    _syncs(world, trader, resumer, HEALTHY_RUNS + 2)
    assert _mode(trader) == ExecutionMode.RECOVERY and commands.is_entries_paused()
    assert any("tidak sedang aktif" in n for n in world.notes)


@pytest.mark.parametrize(("old", "new"), [
    (OLD, OLD), (OLD, "unknown"), ("unknown", NEW), (OLD, f"{NEW}-dirty"), (OLD, ""),
])
def test_a_plain_restart_or_an_unnamed_version_waits(world, commands, old, new) -> None:
    write_clean_stop(_running(world, commands), sha=old)
    trader, resumer, _ = _boot(world, commands, sha=new)
    _syncs(world, trader, resumer, HEALTHY_RUNS + 2)
    assert _mode(trader) == ExecutionMode.RECOVERY


def test_a_changed_release_or_a_long_stop_waits(world, commands) -> None:
    trader = _running(world, commands)
    trader.release_id = "rel-other"  # other agents than the ones that start now
    write_clean_stop(trader, sha=OLD)
    trader, resumer, _ = _boot(world, commands)
    assert not resumer.waiting
    commands.set_entries_paused(False)
    trader.sync()
    assert trader.resume(actor="owner") == ()
    write_clean_stop(trader, sha=OLD)
    world.clock.advance(minutes=16)
    _, resumer, _ = _boot(world, commands)
    assert not resumer.waiting


def test_an_owner_command_in_between_cancels_it(world, commands) -> None:
    write_clean_stop(_running(world, commands), sha=OLD)
    trader, resumer, _ = _boot(world, commands)
    _syncs(world, trader, resumer, 1)
    commands.increment_revision()  # e.g. the owner pressed Pause in the console
    _syncs(world, trader, resumer, HEALTHY_RUNS + 2)
    assert _mode(trader) == ExecutionMode.RECOVERY and commands.is_entries_paused()


def test_one_bad_reconciliation_starts_the_count_again_and_a_lasting_one_gives_up(
    world, commands
) -> None:
    write_clean_stop(_running(world, commands), sha=OLD)
    trader, resumer, _ = _boot(world, commands)
    _syncs(world, trader, resumer, HEALTHY_RUNS - 1)
    world.exchange.balances["idr"] -= Decimal("50000")
    _syncs(world, trader, resumer, 1)
    world.exchange.balances["idr"] += Decimal("50000")
    _syncs(world, trader, resumer, HEALTHY_RUNS - 1)
    assert _mode(trader) == ExecutionMode.RECOVERY
    world.exchange.balances["idr"] -= Decimal("50000")
    _syncs(world, trader, resumer, 70)  # longer than the 15 minutes it may wait
    assert not resumer.waiting
    world.exchange.balances["idr"] += Decimal("50000")
    _syncs(world, trader, resumer, HEALTHY_RUNS + 2)
    assert _mode(trader) == ExecutionMode.RECOVERY
    assert len([n for n in world.notes if "rekonsiliasi" in n and "Resume" in n]) == 1


def test_a_failed_sync_does_not_count_as_healthy(world, commands) -> None:
    write_clean_stop(_running(world, commands), sha=OLD)
    trader, resumer, _ = _boot(world, commands)
    _syncs(world, trader, resumer, 1)
    for _ in range(HEALTHY_RUNS + 2):  # sync raised: the same old report is still there
        world.clock.advance(seconds=1)
        resumer.after_sync()
    assert _mode(trader) == ExecutionMode.RECOVERY


def test_it_waits_until_every_agent_reads_the_market(world, commands) -> None:
    write_clean_stop(_running(world, commands), sha=OLD)
    trader, resumer, _ = _boot(world, commands, warm=False)
    _syncs(world, trader, resumer, HEALTHY_RUNS + 2)
    assert _mode(trader) == ExecutionMode.RECOVERY
    live._warm(trader)
    _syncs(world, trader, resumer, 1)
    assert _mode(trader) == ExecutionMode.MANUAL_APPROVAL


@pytest.mark.parametrize(("fault", "word"), [
    (live._unknown_order, "UNKNOWN"),
    (lambda trader: trader.risk_engine.trigger_kill_switch("X"), "kill switch"),
])
def test_an_unknown_order_or_kill_switch_after_the_start_waits_and_says_so(
    world, commands, fault, word
) -> None:
    write_clean_stop(_running(world, commands), sha=OLD)
    trader, resumer, _ = _boot(world, commands)
    fault(trader)
    _syncs(world, trader, resumer, HEALTHY_RUNS + 2)
    assert _mode(trader) == ExecutionMode.RECOVERY and commands.is_entries_paused()
    world.clock.advance(minutes=16)
    _syncs(world, trader, resumer, 1)
    assert not resumer.waiting
    assert [n for n in world.notes if "menunggu Resume" in n and word in n]


def test_a_broken_audit_trail_blocks_it(world, commands) -> None:
    write_clean_stop(_running(world, commands), sha=OLD)
    trader, resumer, audit = _boot(world, commands)
    audit.record = lambda _e: (_ for _ in ()).throw(OSError("disk"))
    _syncs(world, trader, resumer, HEALTHY_RUNS + 2)
    assert _mode(trader) == ExecutionMode.RECOVERY and commands.is_entries_paused()


@pytest.mark.parametrize("content", ["{broken", "[]", '{"sha": 1}'])
def test_a_damaged_note_is_no_note(tmp_path: Path, content: str) -> None:
    (tmp_path / "clean_stop.json").write_text(content, encoding="utf-8")
    assert take_clean_stop(tmp_path) is None
    assert not (tmp_path / "clean_stop.json").exists()


def test_the_night_permission_does_not_survive_a_deploy(world, commands, monkeypatch) -> None:
    trader = _running(world, commands)
    assert trader.set_night(True, actor="telegram:7") is None
    write_clean_stop(trader, sha=OLD)
    trader, resumer, _ = _boot(world, commands)
    _syncs(world, trader, resumer, HEALTHY_RUNS)
    assert _mode(trader) == ExecutionMode.MANUAL_APPROVAL
    assert trader.night_view().status == "LAPSED"
    assert trader.night_view().ends_at - trader.night_view().starts_at == timedelta(hours=9)


def test_the_process_writes_the_note_on_stop_and_resumes_the_next_version(
    world, commands, monkeypatch
) -> None:
    """The whole path through ``trader.run``: stop version A, start version B, then crash."""
    import asyncio
    import time
    import types

    import uvicorn
    from fastapi import FastAPI

    from indodax_lab.api.services import observation_cycle
    from indodax_lab.paper import live_feed
    from indodax_lab.runtimes.production import trader as module

    started: list = []

    def compose(_env, **_kw):
        app = FastAPI()
        app.state.command_store, app.state.command_audit_sink = commands, Audit()
        commands.set_entries_paused(True)
        trader = world.build()  # run() starts it once more, as a second start of the same books
        trader.entries_paused, trader.context = commands.is_entries_paused, None
        live._warm(trader)
        real = trader.sync

        def sync() -> None:
            world.clock.advance(seconds=1)
            real()

        trader.sync = sync
        started.append(trader)
        return app, trader, None

    def serve(want: ExecutionMode, crash: bool = False):
        def run(app, **_kw) -> None:
            async def lifespan() -> None:
                async with app.router.lifespan_context(app):
                    limit = time.monotonic() + 10
                    while time.monotonic() < limit and _mode(started[-1]) != want:
                        time.sleep(0.01)
                    time.sleep(0.2)
                    assert _mode(started[-1]) == want
                    if want == ExecutionMode.RECOVERY:
                        assert started[-1].resume(actor="owner") == ()  # the owner's button
                        commands.set_entries_paused(False)
                if crash:  # killed: what a clean stop left behind is not there
                    (world.root / "clean_stop.json").unlink()

            asyncio.run(lifespan())

        return run

    monkeypatch.setattr(module, "compose", compose)
    monkeypatch.setattr(module, "SYNC_SECONDS", 0.01)
    monkeypatch.setattr(module, "state_root_from_env", lambda env: world.root)
    monkeypatch.setattr(observation_cycle, "start_observation_thread",
                        lambda *_a: (None, __import__("threading").Event()))
    monkeypatch.setattr(live_feed, "BoundedShadowFeed",
                        lambda *a, **k: types.SimpleNamespace(run=lambda: None))
    monkeypatch.setattr(live_feed, "public_candle_fetcher", lambda *a, **k: None)

    for sha, want, crash in (
        (OLD, ExecutionMode.RECOVERY, False),  # the first start has no note: the owner resumes
        (NEW, ExecutionMode.MANUAL_APPROVAL, False),  # a deploy
        (NEW, ExecutionMode.RECOVERY, True),  # a reboot: same version
        ("c" * 40, ExecutionMode.RECOVERY, False),  # after a crash
    ):
        monkeypatch.setattr(uvicorn, "run", serve(want, crash))
        assert module.run({"GIT_SHA": sha}) == 0
