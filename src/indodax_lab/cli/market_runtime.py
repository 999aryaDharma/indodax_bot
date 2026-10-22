"""Shared market feed owner: poll public closed bars once, journal them for every consumer.

    python -m indodax_lab.cli.market_runtime --journal /srv/storage/trading-bot/research/market \
        --pairs btc_idr,eth_idr,sol_idr --interval 1h --max-seconds 86400

Consumers then read the journal instead of the venue:
    python -m indodax_lab.cli.shadow --research-root R run --journal <same path> ...

Exactly one owner per journal (OS lock). The first run per pair backfills ``--backfill-days`` so
consumers can warm their causal context from the journal. Public data only; no credentials.
"""

from __future__ import annotations

import argparse
import json
import sys
import threading
from collections.abc import Callable, Sequence
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import TextIO

from indodax_lab.market.bar_journal import BarJournal
from indodax_lab.paper.live_feed import (
    CONTEXT_CHUNK_BARS,
    INTERVAL_SECONDS,
    FetchCandles,
    public_candle_fetcher,
)


def run_cycle(
    journal: BarJournal,
    fetch: FetchCandles,
    *,
    pairs: Sequence[str],
    interval: str,
    backfill_days: int,
    now: datetime,
    pause: Callable[[float], object] = lambda _: None,
) -> dict[str, int | str]:
    """One poll of every pair; returns bars written per pair, or the error name."""
    step = timedelta(seconds=INTERVAL_SECONDS[interval])
    out: dict[str, int | str] = {}
    for pair in pairs:
        start = journal.last_close(pair, interval) or now - timedelta(days=backfill_days)
        written = 0
        try:
            while start < now:
                end = min(start + step * CONTEXT_CHUNK_BARS, now)
                closed = [c for c in fetch(pair, start, end) if c.is_closed and c.close_time <= now]
                written += journal.append(closed)
                start = end
                pause(1.0)  # request spacing for the public API
        except Exception as exc:  # noqa: BLE001 - a source failure costs this pair one cycle
            out[pair] = f"ERROR:{type(exc).__name__}"
            continue
        out[pair] = written
    return out


def main(
    argv: Sequence[str] | None = None,
    *,
    stdout: TextIO = sys.stdout,
    fetch_factory: Callable[[Path, str], FetchCandles] = public_candle_fetcher,
    clock: Callable[[], datetime] = lambda: datetime.now(UTC),
    stop: threading.Event | None = None,
) -> int:
    from indodax_lab.operations.service_lifecycle import (
        ConcurrentWriterLockError,
        SingleWriterLock,
    )

    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--journal", type=Path, required=True)
    parser.add_argument("--pairs", required=True)
    parser.add_argument("--interval", required=True, choices=sorted(INTERVAL_SECONDS))
    parser.add_argument("--backfill-days", type=int, default=240)
    parser.add_argument("--poll-seconds", type=float, default=60.0)
    parser.add_argument("--max-cycles", type=int)
    parser.add_argument("--max-seconds", type=float)
    args = parser.parse_args(argv)
    if args.max_cycles is None and args.max_seconds is None:
        stdout.write(json.dumps({"ok": False, "error": "FEED_UNBOUNDED"}) + "\n")
        return 2
    pairs = [p.strip() for p in args.pairs.split(",") if p.strip()]
    lock = SingleWriterLock(f"market-journal:{args.journal.resolve()}", lock_root=args.journal)
    try:
        lock.acquire("market_runtime")
    except ConcurrentWriterLockError:
        stdout.write(json.dumps({"ok": False, "error": "JOURNAL_OWNER_ALREADY_RUNNING"}) + "\n")
        return 1
    stop = stop or threading.Event()
    try:
        import signal

        signal.signal(signal.SIGINT, lambda *_: stop.set())
        signal.signal(signal.SIGTERM, lambda *_: stop.set())
    except (ValueError, OSError):
        pass  # not the main thread (tests); the stop event still works
    journal = BarJournal(args.journal)
    fetch = fetch_factory(args.journal / "wire", args.interval)
    started, cycles = clock(), 0
    try:
        while not stop.is_set():
            result = run_cycle(journal, fetch, pairs=pairs, interval=args.interval,
                               backfill_days=args.backfill_days, now=clock(), pause=stop.wait)
            cycles += 1
            stdout.write(json.dumps({"cycle": cycles, "written": result}) + "\n")
            if (args.max_cycles is not None and cycles >= args.max_cycles) or (
                args.max_seconds is not None
                and (clock() - started).total_seconds() >= args.max_seconds
            ):
                break
            stop.wait(args.poll_seconds)
    finally:
        lock.release("market_runtime")
    stdout.write(json.dumps({"ok": True, "cycles": cycles}) + "\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
