"""Bounded live closed-bar feed into RUNNING shadow agents (Research only).

Polls public closed candles for the pairs that have at least one RUNNING agent, turns each new
closed bar into a canonical market event and routes it through `AgentFactory.process`. It never
touches private credentials, orders or Production state.

Safety properties:
- only closed bars (`close_time <= now`) are published, oldest first, once;
- a durable cursor and sequence mean a restart neither replays nor skips (event ids are also
  deterministic, so a replay would be a no-op in the agent store);
- every run is bounded (cycles, seconds, requests) and stops gracefully, with a named reason;
- a failing source backs off exponentially and never advances the cursor;
- a pair with no RUNNING agent costs no request, and one agent's fault does not stop the others;
- a missing interval between two closed bars is reported, logged and kept on each agent of that
  feed as its coverage gap; no bar is ever invented for it.
"""

from __future__ import annotations

import json
import logging
import os
import re
import tempfile
import threading
import time
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from typing import Any

from indodax_lab.contracts.market import CandleRecord

logger = logging.getLogger(__name__)

INTERVAL_SECONDS = {"1m": 60, "5m": 300, "15m": 900, "1h": 3600, "4h": 14400, "1d": 86400}
_PAIR = re.compile(r"^[a-z0-9]+_[a-z0-9]+$")

FetchCandles = Callable[[str, datetime, datetime], Sequence[CandleRecord]]
#: Bars per context-warmup request. The public history_v2 endpoint returned only the latest 649
#: of 720 hourly rows for a 30-day window (2026-10-08), silently leaving a 3-day hole per request,
#: so each request stays well under that cap.
CONTEXT_CHUNK_BARS = 500


def feed_identity(pair: str, interval: str) -> str:
    """`indodax:public:BTC/IDR:1h`, the identity an agent manifest declares to join this feed."""
    base, quote = pair.upper().split("_", 1)
    return f"indodax:public:{base}/{quote}:{interval}"


class FeedStateStore:
    """Durable feed position: global sequence and the last published close time per pair."""

    def __init__(self, path: Path | str) -> None:
        self.path = Path(path)
        self.sequence = 0
        self.cursors: dict[str, datetime] = {}
        self.interval: str | None = None  # kept so a reader can judge cursor age (health page)
        if self.path.exists():
            try:
                raw = json.loads(self.path.read_text(encoding="utf-8"))
                self.sequence = int(raw["sequence"])
                self.cursors = {
                    pair: datetime.fromisoformat(value) for pair, value in raw["cursors"].items()
                }
                self.interval = raw.get("interval")
            except (OSError, ValueError, KeyError, TypeError, AttributeError) as exc:
                raise ValueError("FEED_STATE_CORRUPT") from exc

    def save(
        self, *, sequence: int, cursors: dict[str, datetime], interval: str | None = None
    ) -> None:
        self.sequence, self.cursors = sequence, dict(cursors)
        self.interval = interval or self.interval
        self.path.parent.mkdir(parents=True, exist_ok=True)
        payload = {
            **({"interval": self.interval} if self.interval else {}),
            "sequence": sequence,
            "cursors": {pair: value.astimezone(UTC).isoformat() for pair, value in cursors.items()},
        }
        fd, temp = tempfile.mkstemp(prefix=".feed_state.", dir=self.path.parent)
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as handle:
                handle.write(json.dumps(payload, sort_keys=True))
                handle.flush()
                os.fsync(handle.fileno())
            os.replace(temp, self.path)
        finally:
            if os.path.exists(temp):
                os.unlink(temp)


@dataclass
class CycleReport:
    requests: int = 0
    events_published: int = 0
    agent_faults: list[str] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)
    gaps: list[str] = field(default_factory=list)
    backoff_seconds: float = 0.0


@dataclass
class RunReport:
    cycles: int = 0
    requests: int = 0
    events_published: int = 0
    stopped_by: str = ""


class BoundedShadowFeed:
    def __init__(
        self,
        factory: Any,
        *,
        pairs: Sequence[str],
        interval: str,
        fetch_candles: FetchCandles,
        state: FeedStateStore,
        clock: Callable[[], datetime] = lambda: datetime.now(UTC),
        sleep: Callable[[float], None] | None = None,
        warmup_bars: int = 100,
        poll_seconds: float = 60.0,
        max_cycles: int | None = None,
        max_seconds: float | None = None,
        max_requests: int | None = None,
        min_request_spacing: float = 1.0,
        backoff_base: float = 2.0,
        backoff_max: float = 300.0,
        stop: threading.Event | None = None,
        context: Any = None,
        context_days: int = 0,
        context_chunk_bars: int = CONTEXT_CHUNK_BARS,
    ) -> None:
        if interval not in INTERVAL_SECONDS:
            raise ValueError("FEED_INTERVAL_INVALID")
        for pair in pairs:
            if not _PAIR.fullmatch(pair):
                raise ValueError("FEED_PAIR_INVALID")
        for cap in (max_cycles, max_seconds, max_requests):
            if cap is not None and cap <= 0:
                raise ValueError("FEED_CAP_INVALID")
        if warmup_bars < 0 or poll_seconds <= 0:
            raise ValueError("FEED_CAP_INVALID")
        if context_days < 0 or context_chunk_bars <= 0:
            raise ValueError("FEED_CONTEXT_INVALID")
        self._factory = factory
        self._pairs = tuple(pairs)
        self._interval = interval
        self._step = timedelta(seconds=INTERVAL_SECONDS[interval])
        self._fetch = fetch_candles
        self._state = state
        self._clock = clock
        self._stop = stop or threading.Event()
        self._sleep = sleep or self._stop.wait
        self._warmup = warmup_bars
        self._poll = poll_seconds
        self._max_cycles = max_cycles
        self._max_seconds = max_seconds
        self._max_requests = max_requests
        self._spacing = min_request_spacing
        self._backoff_base, self._backoff_max = backoff_base, backoff_max
        self._failures = 0
        self._requests = 0
        self._last_request: datetime | None = None
        # Causal context (daily regime, daily/4h EMA, first seen) for C07/C08/C10/S06: warmed once
        # per pair from `context_days` of history that is NEVER published as events, then grown
        # with every published bar before any agent decides on it.
        self._context = context
        self._context_span = timedelta(days=context_days)
        self._context_chunk = self._step * context_chunk_bars
        self._context_warm: set[str] = set()
        self._started: set[tuple[str, str]] = set()
        self._done: dict[tuple[str, str], int] = {}  # last bar (close epoch) in each agent store

    # -- one cycle -------------------------------------------------------------------------

    def _floor(self, moment: datetime) -> datetime:
        seconds = int(self._step.total_seconds())
        return datetime.fromtimestamp((int(moment.timestamp()) // seconds) * seconds, tz=UTC)

    @staticmethod
    def _bar(candle: CandleRecord) -> Any:
        from indodax_lab.backtest.events import MarketBar

        pair = candle.pair.pair if hasattr(candle.pair, "pair") else str(candle.pair)
        return MarketBar(
            pair=pair,
            open_time=candle.open_time,
            close_time=candle.close_time,
            open=candle.open,
            high=candle.high,
            low=candle.low,
            close=candle.close,
            base_volume=candle.base_volume,
            quote_volume=candle.quote_volume if candle.quote_volume is not None else Decimal("0"),
        )

    def _event(self, candle: CandleRecord, sequence: int, identity: str) -> Any:
        from indodax_lab.runtime.candidate import CanonicalMarketEvent

        bar = self._bar(candle)
        pair = bar.pair
        return CanonicalMarketEvent(
            event_id=f"evt_{pair}_{self._interval}_{int(candle.close_time.timestamp())}",
            feed_id=identity,
            sequence=sequence,
            pair=pair,
            event_time=max(candle.close_time, candle.available_at),
            available_at=candle.available_at,
            observation=bar,
            quality_ref=None,
        )

    def _request_allowed(self) -> bool:
        return self._max_requests is None or self._requests < self._max_requests

    def _await_spacing(self) -> None:
        if self._last_request is not None:
            wait = self._spacing - (self._clock() - self._last_request).total_seconds()
            if wait > 0:
                self._sleep(wait)

    def _warm_context(self, pair: str, now: datetime, report: CycleReport) -> None:
        end = self._floor(now)
        start = end - self._context_span
        while start < end:
            if not self._request_allowed():
                return  # not marked warm: a later cycle warms this pair again from the start
            chunk_end = min(start + self._context_chunk, end)
            self._await_spacing()
            self._requests += 1
            report.requests += 1
            self._last_request = self._clock()
            # The newest chunk asks up to now, like a poll: its open bar changes every minute, so
            # a range ending at the hour would repeat a stored request with a different body.
            try:
                candles = list(self._fetch(pair, start, now if chunk_end == end else chunk_end))
            except Exception as exc:  # noqa: BLE001 - backed off like any source failure
                report.errors.append(f"{pair}:context:{type(exc).__name__}")
                return
            for candle in candles:
                if candle.is_closed and start < candle.close_time <= chunk_end:
                    self._context.add(self._bar(candle))
            start = chunk_end
        self._context_warm.add(pair)

    def _process(self, record: Any, event: Any, report: CycleReport) -> None:
        key = (record.agent_id, record.version)
        # Only shadow agent stores have a cursor to compare with; the Production trader (no
        # get_store) dedupes its own events. A failed lookup must never kill the feed thread.
        get_store = getattr(self._factory, "get_store", None)
        if key not in self._done and get_store is not None:
            try:
                cursor = get_store(*key).restore().feed_cursor
            except Exception as exc:  # noqa: BLE001 - the agent faults below, the feed lives on
                report.agent_faults.append(f"{record.agent_id}:{type(exc).__name__}")
                logger.warning("agent %s cursor unreadable: %s", record.agent_id, exc)
                return
            self._done[key] = int(cursor.rsplit("_", 1)[1]) if cursor else -1
        bar = int(event.event_id.rsplit("_", 1)[1])  # evt_<pair>_<interval>_<close epoch>
        if bar <= self._done.get(key, -1):
            # Already in this agent's store: a crash mid-bar left the feed state behind, and the
            # re-fetched copy differs in available_at, which the kernel would halt on as a conflict.
            return
        try:
            self._factory.process(record.agent_id, event, record.version)
            self._done[key] = bar
        except Exception as exc:  # noqa: BLE001 - one agent's fault stops only itself
            report.agent_faults.append(f"{record.agent_id}:{type(exc).__name__}")
            logger.warning("agent %s fault: %s", record.agent_id, exc)

    def _fresh(self, record: Any) -> bool:
        """True while the agent's own store has processed no event (the row cursor lags)."""
        key = (record.agent_id, record.version)
        get_store = getattr(self._factory, "get_store", None)
        if key in self._started or get_store is None:  # no agent stores: nobody joins late
            return False
        try:
            fresh = get_store(record.agent_id, record.version).restore().feed_cursor is None
        except Exception as exc:  # noqa: BLE001 - the feed thread must outlive one bad store
            logger.warning("agent %s cursor unreadable: %s", record.agent_id, exc)
            return False
        if fresh:
            return True
        self._started.add(key)
        return False

    def _flag_gap(
        self,
        pair: str,
        after: datetime,
        before: datetime,
        agents: Sequence[Any],
        report: CycleReport,
    ) -> None:
        gap = f"{pair}:{after.isoformat()}..{before.isoformat()}"
        report.gaps.append(gap)
        logger.warning("feed gap: no closed bar between %s", gap)
        note = getattr(self._factory, "note_coverage_gap", None)
        for record in agents if callable(note) else ():
            try:
                note(record.agent_id, gap, record.version)
            except Exception as exc:  # noqa: BLE001 - a flag write must never stop the feed
                logger.warning("agent %s gap not recorded: %s", record.agent_id, exc)

    def run_cycle(self) -> CycleReport:
        report = CycleReport()
        now = self._clock()
        cursors = dict(self._state.cursors)
        sequence = self._state.sequence
        for pair in self._pairs:
            if self._stop.is_set():
                break  # SIGTERM: every published bar is saved, the next run resumes from cursors
            identity = feed_identity(pair, self._interval)
            agents = self._factory.agents_for_feed(identity)
            if not agents or not self._request_allowed():
                continue
            if (
                self._context is not None
                and self._context_span
                and pair not in self._context_warm
            ):
                self._warm_context(pair, now, report)
                if pair not in self._context_warm:
                    continue  # never decide on a pair whose context is half built
            if not self._request_allowed():
                continue
            self._await_spacing()
            cursor = cursors.get(pair)
            horizon = self._floor(now)
            # An agent registered after this pair's feed started gets the warmup bars on its own;
            # the others already saw them (resending would conflict with their stored events).
            late = [r for r in agents if cursor is not None and self._fresh(r)]
            if cursor is not None and not late and now < cursor + self._step:
                continue  # the next bar has not closed: a request would only store a repeat
            start = cursor if cursor is not None else horizon - self._step * self._warmup
            if late and self._warmup:
                start = cursor - self._step * self._warmup
            self._requests += 1
            report.requests += 1
            self._last_request = self._clock()
            try:
                candles = list(self._fetch(pair, start, now))
            except Exception as exc:  # noqa: BLE001 - any source failure is backed off, typed
                report.errors.append(f"{pair}:{type(exc).__name__}")
                continue
            closed: dict[datetime, CandleRecord] = {}
            for candle in candles:
                if candle.is_closed and start < candle.close_time <= now:
                    closed[candle.close_time] = candle
            ordered = [closed[key] for key in sorted(closed)]
            if cursor is None and self._warmup:
                ordered = ordered[-self._warmup :]
            elif cursor is None:
                ordered = []
            else:
                seen = [c for c in ordered if c.close_time <= cursor][-self._warmup :]
                ordered = [c for c in ordered if c.close_time > cursor]
                prior = None
                for candle in seen if late else ():
                    if prior is not None and candle.close_time - prior > self._step:
                        self._flag_gap(pair, prior, candle.close_time, late, report)
                    prior = candle.close_time
                    sequence += 1
                    event = self._event(candle, sequence, identity)
                    for record in late:  # context already holds these bars: not added again
                        self._process(record, event, report)
                    self._state.save(sequence=sequence, cursors=cursors, interval=self._interval)
            previous = cursor
            for candle in ordered:
                if self._stop.is_set():
                    break  # between bars only: each bar reaches every agent or none
                if previous is not None and candle.close_time - previous > self._step:
                    self._flag_gap(pair, previous, candle.close_time, agents, report)
                previous = candle.close_time
                sequence += 1
                event = self._event(candle, sequence, identity)
                if self._context is not None:
                    self._context.add(event.observation)
                for record in agents:
                    self._process(record, event, report)
                cursors[pair] = candle.close_time
                self._state.save(sequence=sequence, cursors=cursors, interval=self._interval)
                report.events_published += 1
        if report.errors:
            self._failures += 1
            report.backoff_seconds = min(self._backoff_max, self._backoff_base**self._failures)
        elif report.requests:
            self._failures = 0
        return report

    # -- bounded run -----------------------------------------------------------------------

    def run(self) -> RunReport:
        total = RunReport()
        started = self._clock()

        def reason() -> str | None:
            if self._stop.is_set():
                return "STOP_REQUESTED"
            if self._max_cycles is not None and total.cycles >= self._max_cycles:
                return "MAX_CYCLES"
            if (
                self._max_seconds is not None
                and (self._clock() - started).total_seconds() >= self._max_seconds
            ):
                return "MAX_SECONDS"
            if self._max_requests is not None and self._requests >= self._max_requests:
                return "MAX_REQUESTS"
            return None

        while True:
            stopped = reason()
            if stopped:
                total.stopped_by = stopped
                return total
            cycle = self.run_cycle()
            if cycle.events_published or cycle.errors:  # quiet polls stay out of the log
                logger.info(
                    "feed cycle: %d bars published, %d requests, cursors %s, errors %s",
                    cycle.events_published,
                    cycle.requests,
                    {pair: str(at) for pair, at in self._state.cursors.items()},
                    cycle.errors or "none",
                )
            total.cycles += 1
            total.requests += cycle.requests
            total.events_published += cycle.events_published
            stopped = reason()
            if stopped:
                total.stopped_by = stopped
                return total
            self._sleep(max(self._poll, cycle.backoff_seconds))


def public_candle_fetcher(wire_root: Path, interval: str, *, transport: Any = None) -> FetchCandles:
    """Public history_v2 fetcher that stores the exact wire bytes before parsing."""
    from indodax_lab.cli.backfill_candles import UrllibTransport
    from indodax_lab.data.indodax_candles import IndodaxCandleClient
    from indodax_lab.data.wire_store import WireStore

    client = IndodaxCandleClient(
        transport=transport or UrllibTransport(), wire_store=WireStore(wire_root)
    )

    def fetch(pair: str, start: datetime, end: datetime) -> Sequence[CandleRecord]:
        received = datetime.fromtimestamp(time.time(), tz=UTC)
        result = client.fetch_window(
            pair=pair, interval=interval, start=start, end=end, received_at=received
        )
        return result.batch.records

    return fetch
