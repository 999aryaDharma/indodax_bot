"""Production live trader process (CR-20261022): the single writer of the Production state root.

    python -m indodax_lab.runtimes.production.trader run
    python -m indodax_lab.runtimes.production.trader rebaseline --reason "..."   (trader stopped)

Environment (all required unless marked):
    PRODUCTION_NAMESPACE=production, PRODUCTION_STATE_ROOT (absolute; holds release/),
    PRODUCTION_TRADING_MODE=MANUAL_APPROVAL (explicit arming; nothing else is accepted),
    INDODAX_TRADE_API_KEY / INDODAX_TRADE_SECRET_KEY (trade permission, never withdraw),
    INDODAX_VIEW_API_KEY / INDODAX_VIEW_SECRET_KEY (reads), PRODUCTION_OPERATOR_ALLOWLIST,
    INDODAX_APPROVAL_BOT_TOKEN / INDODAX_APPROVAL_CHAT_IDS (optional: Telegram approvals),
    INDODAX_APPROVAL_SIGNING_SECRET (optional HMAC on approvals), PRODUCTION_API_PORT (8120),
    PRODUCTION_FEED_INTERVAL (1h), PRODUCTION_CONTEXT_DAYS (400).

Every start comes back in RECOVERY with entries paused; the owner resumes from the console. Only
a planned deploy of a new version resumes by itself (``deploy_resume``).
"""

from __future__ import annotations

import argparse
import logging
import os
import sys
import tempfile
import threading
from collections.abc import AsyncIterator, Callable, Mapping, Sequence
from contextlib import asynccontextmanager
from datetime import timedelta
from pathlib import Path
from typing import Any

logger = logging.getLogger("production_trader")

INTERVALS = {"15m": timedelta(minutes=15), "1h": timedelta(hours=1), "4h": timedelta(hours=4)}
SYNC_SECONDS = 15.0


class TraderConfigError(ValueError):
    pass


def _require(env: Mapping[str, str], name: str) -> str:
    value = (env.get(name) or "").strip()
    if not value:
        raise TraderConfigError(f"{name}_REQUIRED")
    return value


def state_root_from_env(env: Mapping[str, str]) -> Path:
    if _require(env, "PRODUCTION_NAMESPACE").casefold() != "production":
        raise TraderConfigError("PRODUCTION_NAMESPACE_REQUIRED")
    root = Path(_require(env, "PRODUCTION_STATE_ROOT"))
    if not root.is_absolute():
        raise TraderConfigError("PRODUCTION_STATE_ROOT_MUST_BE_ABSOLUTE")
    return root


class SingleWriterLock:
    """Exclusive OS lock on ``<root>/trader.lock``: a second trader (or a rebaseline) is refused."""

    def __init__(self, root: Path) -> None:
        self.path = Path(root) / "trader.lock"
        self._handle: Any = None

    def acquire(self) -> SingleWriterLock:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        handle = self.path.open("a+")
        try:
            if os.name == "nt":
                import msvcrt

                msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl

                fcntl.flock(handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError as exc:
            handle.close()
            raise TraderConfigError("TRADER_ALREADY_RUNNING") from exc
        self._handle = handle
        return self

    def release(self) -> None:
        if self._handle is not None:
            self._handle.close()
            self._handle = None


#: Causal context fetched per pair at start, as long as the replay's (M4): with 240 days the
#: forward daily regime differed from the replay on 0.5-1.6% of days.
DEFAULT_CONTEXT_DAYS = 400


def compose(
    env: Mapping[str, str],
    *,
    trading_client: Any = None,
    read_client: Any = None,
    gateway: Any = None,
    depth: Any = None,
    telegram: Any = "env",
) -> tuple[Any, Any, Any]:
    """Build (app, trader, telegram runner) from the environment; clients injectable for tests."""
    from indodax_lab.api.app import create_app
    from indodax_lab.api.auth import tailscale_principal_resolver
    from indodax_lab.api.services.agents_approvals import (
        make_approval_context,
        make_approval_gate,
    )
    from indodax_lab.api.services.audit_log import AuditLogStore
    from indodax_lab.api.services.incidents import IncidentStore
    from indodax_lab.api.services.observation import EquityHistoryStore, PublicTickerMarks
    from indodax_lab.api.services.readiness import registry_reader
    from indodax_lab.api.services.venue_fills import VenueFillsReader
    from indodax_lab.api.services.venue_health import InstrumentedVenueClient, VenueHealthRecorder
    from indodax_lab.control.approval import ManualApprovalStore
    from indodax_lab.control.approval_telegram import attach_incident_escalation, telegram_from_env
    from indodax_lab.control.email_notify import EmailNotifier
    from indodax_lab.control.mode import DurableModeStore, ExecutionMode
    from indodax_lab.execution.indodax_v2 import make_read_client, make_trading_venue
    from indodax_lab.market.depth import public_depth_fetcher
    from indodax_lab.market.gateway import MarketGateway
    from indodax_lab.risk.engine import RiskEngine
    from indodax_lab.runtime.live_context import CausalContextHistory
    from indodax_lab.runtimes.production.control_plane import ProductionIndodaxAccountProvider
    from indodax_lab.runtimes.production.live import (
        ESTIMATED_FEE_RATE,
        LIVE_RISK_POLICY,
        POOL_CASH,
        LiveTrader,
    )
    from indodax_lab.runtimes.production.release_agents import (
        load_cross_pair_agent,
        load_release_agent,
        read_release_agents,
    )

    root = state_root_from_env(env)
    if (env.get("PRODUCTION_TRADING_MODE") or "").strip() != "MANUAL_APPROVAL":
        raise TraderConfigError("PRODUCTION_TRADING_MODE_MUST_BE_MANUAL_APPROVAL")
    allowlist = tuple(v.strip() for v in _require(env, "PRODUCTION_OPERATOR_ALLOWLIST").split(","))
    if any(not v or any(c.isspace() for c in v) for v in allowlist):
        raise TraderConfigError("PRODUCTION_OPERATOR_ALLOWLIST_INVALID")
    interval_name = (env.get("PRODUCTION_FEED_INTERVAL") or "1h").strip()
    if interval_name not in INTERVALS:
        raise TraderConfigError("PRODUCTION_FEED_INTERVAL_INVALID")

    context = CausalContextHistory()
    release = read_release_agents(root)
    from indodax_lab.runtime.model_sandbox import policy_from_env

    # Gate models run in a worker process under a deadline and a memory ceiling, as in shadow.
    isolation = policy_from_env(env)
    agents = [load_release_agent(root, spec, context_provider=context.context,
                                 model_isolation=isolation)
              for spec in release.agents]
    cross_agents = [load_cross_pair_agent(root, spec) for spec in release.cross_pair]

    if trading_client is None:
        trading_client = make_trading_venue(
            _require(env, "INDODAX_TRADE_API_KEY"), _require(env, "INDODAX_TRADE_SECRET_KEY"),
            env=env,
        )
    health = VenueHealthRecorder()
    if read_client is None:
        read_client = make_read_client(
            _require(env, "INDODAX_VIEW_API_KEY"), _require(env, "INDODAX_VIEW_SECRET_KEY"),
            env=env,
        )
    reader = InstrumentedVenueClient(read_client, health)
    signing = (env.get("INDODAX_APPROVAL_SIGNING_SECRET") or "").strip() or None
    approvals = ManualApprovalStore(persistence_path=root / "approvals.json",
                                    signing_secret=signing)
    # First start journals DISABLED -> RECOVERY, so the console shows RECOVERY, not UNAVAILABLE.
    mode_store = DurableModeStore(root / "mode.json", initial_mode=ExecutionMode.RECOVERY)
    risk_engine = RiskEngine(
        kill_switch_path=root / "kill_switch.sentinel",
        throttle_history_path=root / "risk_throttle.json",
    )
    runner = (
        telegram_from_env(approvals, env, signing_secret=signing,
                          state_path=root / "telegram_notified.json")
        if telegram == "env" else telegram
    )

    email = EmailNotifier.from_env(env)

    def notify_email(text: str) -> None:
        if email is not None:
            email.send("Indodax trader: " + text[:60], text)

    def notify(text: str) -> None:
        logger.info("notify: %s", text)
        notify_email(text)
        if runner is not None:
            runner.bridge.broadcast(text)  # HTML-escaped and token-redacted per chat

    holder: dict[str, Any] = {}
    trader = LiveTrader(
        root=root, release_id=release.release_id, agents=agents, venue=trading_client,
        reader=reader, gateway=gateway or MarketGateway(), depth=depth or public_depth_fetcher(),
        mode_store=mode_store, risk_engine=risk_engine, approvals=approvals,
        entries_paused=lambda: holder["app"].state.command_store.is_entries_paused(),
        interval=INTERVALS[interval_name], notify=notify, on_proposal=notify_email,
        cross_agents=cross_agents,
    )
    trader.context = context
    observations = root / "observations"
    incident_store = IncidentStore(observations / "incidents.sqlite3")
    app = create_app(
        production_namespace="production",
        production_state_root=root,
        venue_account_source=ProductionIndodaxAccountProvider(reader),
        mode_store=mode_store,
        execution_store=trader.execution_view(),
        risk_engine=risk_engine,
        reconciliation_reader=trader.reconciliation_view,
        fills_reader=VenueFillsReader(reader, pairs=trader.pairs),
        enable_commands=True,
        command_store_path=root / "commands.sqlite3",
        approval_store=approvals,
        agent_reader=trader.agents_view,
        ledger_reader=trader.ledger_view,
        venue_health=health,
        mark_source=PublicTickerMarks(),
        equity_store=EquityHistoryStore(observations / "equity.sqlite3"),
        risk_policy_reader=lambda: LIVE_RISK_POLICY,
        incident_store=incident_store,
        audit_log=AuditLogStore(observations / "audit.sqlite3"),
        readiness_reader=registry_reader(root),
        release_root=root,
        principal_resolver=tailscale_principal_resolver(allowlist, control=True),
        estimated_fee_rate=ESTIMATED_FEE_RATE,
        policy_pool_idr=POOL_CASH,
    )
    holder["app"] = app
    app.state.resume_authority = trader.resume
    app.state.night_permission = trader  # .night_view() / .set_night(), CR-20261219
    app.state.trade_client_in_use = True  # the Indodax page must not claim "no trade path"
    app.state.command_store.set_entries_paused(True)  # every start: entries held until Resume
    if runner is not None:
        runner.bridge.approval_gate = make_approval_gate(app)
        runner.bridge.approval_context = make_approval_context(app)
        runner.bridge.night = trader
        attach_incident_escalation(runner, incident_store, env)
    return app, trader, runner


def warmup_bars(trader: Any) -> int:
    """Bars replayed at start: 100, or the longest model window (a gate decides on 400 bars)."""
    windows = [getattr(a.runtime, "required_window", None) or 0
               for a in getattr(trader, "_agents", {}).values()]
    return max([100, *windows])


def keep_running(work: Callable[[], object], stop: threading.Event, retry_seconds: float) -> None:
    """Run `work` until `stop`; an exception is logged and `work` starts again after a pause.

    The market feed ran once in its thread: one exception (2026-12-08 14:24Z) left the live agents
    without bars, and so without exits, until someone read the log.
    """
    while not stop.is_set():
        try:
            work()
        except Exception:  # noqa: BLE001 - logged; the feed resumes from its saved cursors
            logger.exception("market feed failed; restarting in %.0f s", retry_seconds)
        stop.wait(retry_seconds)


def attach_lifecycle(app: Any, start: Callable[[], None], stop: Callable[[], None]) -> None:
    """Run `start` before the first request and `stop` at shutdown, chained inside the app's own
    lifespan. Replaces app.on_event, which Starlette 1.x dropped and FastAPI only still emulates:
    if it stopped firing, the feed, sync and stop-watcher threads would never start."""
    previous = app.router.lifespan_context

    @asynccontextmanager
    async def lifespan(owner: Any) -> AsyncIterator[Any]:
        async with previous(owner) as state:
            start()
            try:
                yield state
            finally:
                stop()

    app.router.lifespan_context = lifespan


def run(env: Mapping[str, str]) -> int:
    import uvicorn

    from indodax_lab.api.services.observation_cycle import start_observation_thread
    from indodax_lab.paper.live_feed import BoundedShadowFeed, FeedStateStore, public_candle_fetcher
    from indodax_lab.runtimes.production.deploy_resume import (
        DeployResume,
        take_clean_stop,
        write_clean_stop,
    )

    root = state_root_from_env(env)
    lock = SingleWriterLock(root).acquire()
    note = take_clean_stop(root)  # before anything can fail: a crash loop never reuses it
    app, trader, runner = compose(env)
    trader.start()
    version = (env.get("GIT_SHA") or "").strip()
    resumer = DeployResume(trader, app.state.command_store, note=note, sha=version,
                           audit_sink=app.state.command_audit_sink)
    stop = threading.Event()
    interval = (env.get("PRODUCTION_FEED_INTERVAL") or "1h").strip()
    feed = BoundedShadowFeed(
        trader,
        pairs=list(trader.pairs),
        interval=interval,
        fetch_candles=public_candle_fetcher(root / "wire", interval),
        # A fresh cursor each start: agents rebuild their window from history (never decided on).
        state=FeedStateStore(Path(tempfile.mkdtemp(prefix="feed_")) / "feed_state.json"),
        warmup_bars=warmup_bars(trader),
        poll_seconds=60.0,
        stop=stop,
        context=trader.context,
        context_days=int(env.get("PRODUCTION_CONTEXT_DAYS") or DEFAULT_CONTEXT_DAYS),
    )

    def sync_loop() -> None:
        while not stop.is_set():
            try:
                trader.sync()
            except Exception:  # noqa: BLE001 - logged; the next round retries from venue truth
                logger.exception("sync failed")
            try:
                resumer.after_sync()
            except Exception:  # noqa: BLE001 - logged; without it the owner presses Resume
                logger.exception("automatic resume check failed")
            stop.wait(SYNC_SECONDS)

    threads = [threading.Thread(target=keep_running, args=(feed.run, stop, 60.0), name="feed",
                                daemon=True),
               threading.Thread(target=sync_loop, name="sync", daemon=True)]

    observers: list[threading.Event] = []

    def _start() -> None:
        for thread in threads:
            thread.start()
        if runner is not None:
            runner.start()
        # Equity history, incidents (and their Telegram escalation) and the audit trail are fed
        # by this cycle. Each tick reads the venue account, so it runs at half the sync rate.
        seconds = float(env.get("OBSERVATION_SAMPLE_SECONDS") or 30)
        observers.append(start_observation_thread(app, seconds)[1])

    def _stop() -> None:
        stop.set()
        for observer in observers:
            observer.set()
        if runner is not None:
            runner.stop()
        for thread in threads:
            thread.join(timeout=10)
        if not any(thread.is_alive() for thread in threads):  # else a write may still be under way
            try:
                write_clean_stop(trader, sha=version)
            except Exception:  # noqa: BLE001 - no note: the next start waits for the owner
                logger.exception("clean stop note not written")
        lock.release()

    attach_lifecycle(app, _start, _stop)
    port = int(env.get("PRODUCTION_API_PORT") or 8120)
    uvicorn.run(app, host="127.0.0.1", port=port, proxy_headers=False)
    return 0


def rebaseline(env: Mapping[str, str], *, reason: str) -> int:
    from indodax_lab.runtimes.production.deploy_resume import take_clean_stop

    root = state_root_from_env(env)
    lock = SingleWriterLock(root).acquire()
    take_clean_stop(root)  # the books changed by hand: the next start waits for the owner
    try:
        _app, trader, _runner = compose(env, telegram=None)
        trader.start()
        baseline = trader.rebaseline(actor="owner-cli", reason=reason)
    finally:
        lock.release()
    print({cur: str(value) for cur, value in baseline.items()})
    return 0


def main(argv: Sequence[str] | None = None) -> int:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(name)s %(message)s")
    parser = argparse.ArgumentParser(description="Production live trader (manual approval)")
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("run")
    rb = sub.add_parser("rebaseline")
    rb.add_argument("--reason", required=True)
    args = parser.parse_args(argv)
    try:
        if args.command == "run":
            return run(os.environ)
        return rebaseline(os.environ, reason=args.reason)
    except TraderConfigError as exc:
        print(f"REFUSED: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
