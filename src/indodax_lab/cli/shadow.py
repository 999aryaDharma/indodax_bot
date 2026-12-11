"""Research shadow-agent CLI: fake-feed replay, bounded live feed and read-only queries (RW5-01).

Research-only operator tool over an ``AgentFactory`` root. ``list`` and
``show`` are read-only queries. ``replay`` integrates a fake canonical feed
from a JSON event file and routes it through the factory into RUNNING
agents; replayed agents with no registered behavior advance coverage with
no orders (the CLI never invents strategies and never resolves live
venues). No network, no credentials, no production paths.
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from collections.abc import Callable, Sequence
from datetime import UTC, timedelta
from decimal import Decimal
from pathlib import Path
from types import SimpleNamespace
from typing import TextIO

#: The venue's time-valid fee schedule (relative to the working directory, like configs/strategies).
COST_SCHEDULE = Path("configs/costs/indodax_idr_v1.yaml")


def shared_book(
    fetch: Callable[[str], object],
    *,
    ttl_seconds: float = 60.0,
    clock: Callable[[], float] = time.monotonic,
) -> Callable[[str], object]:
    """One order-book request per pair per bar: every agent filling on that bar meets the same
    book. A failed fetch is not kept, so each agent's fill is refused on its own."""
    cache: dict[str, tuple[float, object]] = {}

    def book(pair: str) -> object:
        hit = cache.get(pair)
        if hit is None or clock() - hit[0] > ttl_seconds:
            hit = (clock(), fetch(pair))
            cache[pair] = hit
        return hit[1]

    return book


def _factory_for(root: Path):
    from indodax_lab.paper.agents import AgentFactory

    def _resolve(ref):  # type: ignore[no-untyped-def]
        return SimpleNamespace(
            candidate_digest=ref.sha256, plan_digest=f"plan_{ref.sha256[:8]}"
        )

    return AgentFactory(root, candidate_resolver=_resolve)


def _parse_event(raw: dict) -> object:
    from indodax_lab.backtest.events import MarketBar
    from indodax_lab.runtime.candidate import CanonicalMarketEvent

    close_time = raw["event_time"]
    from datetime import datetime

    ts = datetime.fromisoformat(close_time)
    if ts.tzinfo is None:
        ts = ts.replace(tzinfo=UTC)
    price = str(raw.get("price", "100"))
    bar = MarketBar(
        pair=str(raw.get("pair", "btc_idr")),
        open_time=ts - timedelta(minutes=1),
        close_time=ts,
        open=Decimal(price),
        high=Decimal(price),
        low=Decimal(price),
        close=Decimal(price),
        base_volume=Decimal("1"),
        quote_volume=Decimal(price),
    )
    return CanonicalMarketEvent(
        event_id=str(raw["event_id"]),
        feed_id=str(raw.get("feed_id", "feed-p")),
        sequence=int(raw["sequence"]),
        pair=str(raw.get("pair", "btc_idr")),
        event_time=ts,
        available_at=ts,
        observation=bar,
        quality_ref=None,
    )


def _argument_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Research shadow-agent operator tool.")
    parser.add_argument("--root", type=Path, help="AgentFactory root (no strategy behavior)")
    parser.add_argument(
        "--research-root",
        type=Path,
        help="Research state root: agents run the strategy their candidate was packaged with",
    )
    sub = parser.add_subparsers(dest="subcommand", required=True)

    sub.add_parser("list", help="List agents (read-only)")
    show = sub.add_parser("show", help="Show one agent record (read-only)")
    show.add_argument("--agent-id", required=True)
    show.add_argument("--version", default="v1")
    replay = sub.add_parser("replay", help="Replay a fake feed file into RUNNING agents")
    replay.add_argument("--feed-file", type=Path, required=True)
    run = sub.add_parser(
        "run", help="Feed public closed bars into RUNNING agents (bounded; Research only)"
    )
    run.add_argument("--pairs", required=True, help="comma-separated, e.g. btc_idr,eth_idr")
    run.add_argument("--interval", required=True, help="1m, 5m, 15m, 1h, 4h or 1d")
    run.add_argument("--warmup-bars", type=int, default=100)
    run.add_argument(
        "--context-days",
        type=int,
        default=400,
        help="history fetched once per pair as causal context only (EMA200 on daily bars plus "
        "ADX warmup; 400 days matches the replay context so forward regimes equal replay "
        "regimes); never published as events",
    )
    run.add_argument("--poll-seconds", type=float, default=60.0)
    run.add_argument("--max-cycles", type=int)
    run.add_argument("--max-seconds", type=float)
    run.add_argument("--max-requests", type=int)
    run.add_argument(
        "--wire-root", type=Path, help="where exact public response bytes are kept (default: root)"
    )
    run.add_argument(
        "--journal",
        type=Path,
        help="read closed bars from a shared market journal (cli.market_runtime) instead of "
        "polling the venue",
    )
    return parser


def main(
    argv: Sequence[str] | None = None,
    *,
    stdout: TextIO = sys.stdout,
    fetch_factory=None,
) -> int:
    parser = _argument_parser()
    try:
        args = parser.parse_args(argv)
    except SystemExit as exc:
        return int(exc.code) if exc.code is not None else 3

    if (args.root is None) == (args.research_root is None):
        error = "GIVE_EXACTLY_ONE_OF_ROOT_AND_RESEARCH_ROOT"
        stdout.write(json.dumps({"ok": False, "error": error}) + "\n")
        return 2
    if args.research_root is not None:
        from indodax_lab.paper.research_composition import build_agent_factory
        from indodax_lab.runtime.live_context import CausalContextHistory

        args.context = CausalContextHistory()
        rates = book = None
        if args.subcommand == "run":
            from indodax_lab.market.depth import public_depth_fetcher

            book = shared_book(public_depth_fetcher())  # public, no key: fills walk the book
            # Forward evidence pays the venue's taker fees; unknown fees are a gate, not zero.
            # Resolved at start: a run lasts at most a day, the next run reads the schedule again.
            from indodax_lab.backtest.costs import OrderSide
            from indodax_lab.web.fee_rates import resolve_fee_rates

            resolved = resolve_fee_rates(COST_SCHEDULE)
            if "blocked" in resolved:
                stdout.write(json.dumps({"ok": False, "error": resolved["blocked"]}) + "\n")
                return 2
            rates = {
                OrderSide.BUY: Decimal(resolved["buy_rate"]),
                OrderSide.SELL: Decimal(resolved["sell_rate"]),
            }
        factory = build_agent_factory(
            args.research_root, context_provider=args.context.context, fee_rates=rates,
            book=book,
        )
        args.root = args.research_root / "agents"
        args.composed = True
    else:
        factory = _factory_for(args.root)
        args.composed = False
        args.context = None  # no strategy behavior here, so no context to build

    if args.subcommand == "list":
        stdout.write(
            json.dumps([r.model_dump(mode="json") for r in factory.list_agents()], indent=2)
            + "\n"
        )
        return 0

    if args.subcommand == "show":
        from indodax_lab.paper.agents import AgentError

        try:
            record = factory.get(args.agent_id, args.version)
        except AgentError as exc:
            stdout.write(json.dumps({"ok": False, "error": str(exc)}) + "\n")
            return 1
        stdout.write(json.dumps(record.model_dump(mode="json"), indent=2) + "\n")
        return 0

    if args.subcommand == "replay":
        from indodax_lab.paper.agents import AgentError

        try:
            raw_events = json.loads(args.feed_file.read_text(encoding="utf-8"))
        except OSError as exc:
            stdout.write(json.dumps({"ok": False, "error": f"FEED_FILE_UNREADABLE:{exc}"}) + "\n")
            return 1
        results: list[dict] = []
        for raw in raw_events:
            try:
                event = _parse_event(raw)
            except (KeyError, ValueError) as exc:
                results.append({"event": raw.get("event_id"), "error": f"FEED_EVENT_INVALID:{exc}"})
                continue
            for record in factory.list_agents():
                if record.lifecycle != "RUNNING":
                    continue
                try:
                    step = factory.process(record.agent_id, event, record.version)
                    results.append(
                        {"agent_id": record.agent_id, "event_id": event.event_id,
                         "status": step.status, "cursor": step.cursor}
                    )
                except AgentError as exc:
                    results.append(
                        {"agent_id": record.agent_id, "event_id": event.event_id,
                         "error": str(exc)}
                    )
        stdout.write(json.dumps({"ok": True, "results": results}, indent=2) + "\n")
        return 0

    if args.subcommand == "run":
        return _run_feed(args, factory, stdout, fetch_factory)

    return 3


def _run_feed(args, factory, stdout: TextIO, fetch_factory) -> int:
    import logging
    import signal
    import threading

    # The container's only log: one line per cycle that published bars or failed, plus faults.
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")

    from indodax_lab.paper.live_feed import (
        BoundedShadowFeed,
        FeedStateStore,
        public_candle_fetcher,
    )

    if args.max_cycles is None and args.max_seconds is None and args.max_requests is None:
        stdout.write(
            json.dumps({"ok": False, "error": "FEED_UNBOUNDED: give --max-cycles, "
                        "--max-seconds or --max-requests (a run must have a bound)"})
            + "\n"
        )
        return 2
    stop = threading.Event()
    try:
        signal.signal(signal.SIGINT, lambda *_: stop.set())
        signal.signal(signal.SIGTERM, lambda *_: stop.set())
    except (ValueError, OSError):
        pass  # not the main thread (tests); the stop event still works
    wire_root = args.wire_root or (args.root / "wire")
    make_fetch = fetch_factory or public_candle_fetcher
    if args.journal is not None:
        from indodax_lab.market.bar_journal import BarJournal

        journal = BarJournal(args.journal)
        make_fetch = lambda _root, interval: journal.fetcher(interval)  # noqa: E731
    built: list = []

    def fetch(pair, start, end):
        if not built:  # built lazily, after the arguments were validated
            built.append(make_fetch(wire_root, args.interval))
        return built[0](pair, start, end)

    if args.composed:  # console agent requests, applied here: the feed owns the agent stores
        from indodax_lab.paper.agent_requests import REQUESTS_DIR, RequestApplyingFactory

        factory = RequestApplyingFactory(factory, args.root / REQUESTS_DIR)
    try:
        feed = BoundedShadowFeed(
            factory,
            pairs=[p.strip() for p in args.pairs.split(",") if p.strip()],
            interval=args.interval,
            fetch_candles=fetch,
            state=FeedStateStore(args.root / "feed_state.json"),
            warmup_bars=args.warmup_bars,
            poll_seconds=args.poll_seconds,
            max_cycles=args.max_cycles,
            max_seconds=args.max_seconds,
            max_requests=args.max_requests,
            stop=stop,
            context=args.context,
            context_days=args.context_days if args.context is not None else 0,
        )
    except ValueError as exc:
        stdout.write(json.dumps({"ok": False, "error": str(exc)}) + "\n")
        return 2
    report = feed.run()
    stdout.write(
        json.dumps(
            {
                "ok": True,
                "cycles": report.cycles,
                "requests": report.requests,
                "events_published": report.events_published,
                "stopped_by": report.stopped_by,
                "notice": (
                    "Agents run the strategy resolved from their candidate in the research "
                    "root; a missing link halts that agent instead of running a no-op. "
                    "Public data only; no credentials, no real orders."
                    if args.composed
                    else "Agents run the behavior their factory resolves; --root registers none, "
                    "so agents advance coverage only (no orders). Use --research-root to run "
                    "candidate strategies. Public data only; no credentials, no real orders."
                ),
            },
            indent=2,
        )
        + "\n"
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
