"""Bounded live closed-bar feed into RUNNING shadow agents (no network, temp roots only)."""

from __future__ import annotations

import threading
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from types import SimpleNamespace

import pytest

from indodax_lab.contracts.common import CanonicalPair, QualityStatus
from indodax_lab.contracts.identity import ArtifactRef
from indodax_lab.contracts.market import CandleRecord
from indodax_lab.contracts.workbench import AgentManifest
from indodax_lab.paper.agents import AgentFactory
from indodax_lab.paper.live_feed import BoundedShadowFeed, FeedStateStore

SHA = "a" * 64
T0 = datetime(2026, 10, 2, 0, 0, tzinfo=UTC)


class Clock:
    def __init__(self, now: datetime) -> None:
        self.now = now
        self.slept: list[float] = []

    def __call__(self) -> datetime:
        return self.now

    def sleep(self, seconds: float) -> None:
        self.slept.append(seconds)
        self.now += timedelta(seconds=seconds)


def candle(pair: str, close: datetime, interval: str = "1h", price: str = "100") -> CandleRecord:
    return CandleRecord(
        schema_version="v1",
        pair=CanonicalPair(pair=pair),
        venue_symbol=pair.replace("_", "").upper(),
        interval=interval,
        open_time=close - timedelta(hours=1),
        close_time=close,
        open=Decimal(price),
        high=Decimal(price),
        low=Decimal(price),
        close=Decimal(price),
        base_volume=Decimal("1"),
        quote_volume=Decimal(price),
        is_closed=True,
        available_at=close,
        source="test",
        ingested_at=close,
        quality_status=QualityStatus.OK if hasattr(QualityStatus, "OK") else list(QualityStatus)[0],
        quality_flags=[],
    )


class Source:
    """Scripted public history: bars by pair; records every request."""

    def __init__(self, bars: dict[str, list[CandleRecord]]) -> None:
        self.bars = bars
        self.requests: list[tuple[str, datetime, datetime]] = []
        self.fail: Exception | None = None

    def __call__(self, pair: str, start: datetime, end: datetime):
        self.requests.append((pair, start, end))
        if self.fail is not None:
            raise self.fail
        return [c for c in self.bars.get(pair, []) if start < c.close_time <= end]


def make_factory(root: Path, seen: list) -> AgentFactory:
    def resolve(ref: ArtifactRef):
        return SimpleNamespace(candidate_digest=ref.sha256, plan_digest="plan_a")

    def behavior(_agent_id: str):
        def evaluate(event, _state):
            seen.append((_agent_id, event.event_id, event.sequence))
            return ()

        return evaluate

    return AgentFactory(root / "agents", candidate_resolver=resolve, behavior_resolver=behavior)


def add_agent(factory: AgentFactory, agent_id: str, feed: str, *, start: bool = True) -> None:
    factory.register(
        AgentManifest(
            agent_id=agent_id,
            version="v1",
            candidate_ref=ArtifactRef(
                kind="candidate", id=f"c-{agent_id}", version="v1", sha256=SHA
            ),
            cohort_id="cohort",
            initial_virtual_cash=Decimal("500000"),
            runtime_policy_refs=(),
            namespace_id=f"ns-{agent_id}",
            canonical_feed_identity=feed,
        )
    )
    if start:
        factory.start(agent_id)


def build(tmp_path: Path, bars=None, **kw):
    seen: list = []
    clock = Clock(T0 + timedelta(hours=5, minutes=2))
    factory = make_factory(tmp_path, seen)
    source = Source(bars or {})
    feed = BoundedShadowFeed(
        factory,
        pairs=kw.pop("pairs", ("btc_idr",)),
        interval="1h",
        fetch_candles=source,
        state=FeedStateStore(tmp_path / "feed_state.json"),
        clock=clock,
        sleep=clock.sleep,
        warmup_bars=kw.pop("warmup_bars", 3),
        **kw,
    )
    return feed, factory, source, seen, clock


def hourly(pair: str, hours: range) -> list[CandleRecord]:
    return [candle(pair, T0 + timedelta(hours=h)) for h in hours]


def test_new_closed_bars_reach_only_running_agents_of_that_feed(tmp_path: Path) -> None:
    bars = {"btc_idr": hourly("btc_idr", range(1, 6))}
    feed, factory, source, seen, _ = build(tmp_path, bars)
    add_agent(factory, "a-btc", "indodax:public:BTC/IDR:1h")
    add_agent(factory, "a-eth", "indodax:public:ETH/IDR:1h")
    add_agent(factory, "a-paused", "indodax:public:BTC/IDR:1h", start=False)

    report = feed.run_cycle()

    assert {agent for agent, _, _ in seen} == {"a-btc"}
    assert report.events_published == 3  # warmup_bars=3 on first sight of the pair
    assert [s for _, _, s in seen] == [1, 2, 3]
    assert [r[0] for r in source.requests] == ["btc_idr"]  # no agent on ETH: no ETH request


def test_the_cursor_persists_so_a_restart_never_replays_or_skips(tmp_path: Path) -> None:
    bars = {"btc_idr": hourly("btc_idr", range(1, 6))}
    feed, factory, _, seen, clock = build(tmp_path, bars)
    add_agent(factory, "a-btc", "indodax:public:BTC/IDR:1h")
    feed.run_cycle()
    first = list(seen)

    clock.now += timedelta(hours=1)  # bar 6 closes
    bars["btc_idr"].append(candle("btc_idr", T0 + timedelta(hours=6)))
    restarted = BoundedShadowFeed(
        factory,
        pairs=("btc_idr",),
        interval="1h",
        fetch_candles=Source(bars),
        state=FeedStateStore(tmp_path / "feed_state.json"),
        clock=clock,
        sleep=clock.sleep,
        warmup_bars=3,
    )
    restarted.run_cycle()

    assert len(seen) == len(first) + 1
    assert seen[-1][2] == 4  # sequence continues, not restarted


def test_an_in_progress_bar_is_never_published(tmp_path: Path) -> None:
    bars = {"btc_idr": hourly("btc_idr", range(1, 6))}
    feed, factory, _, seen, clock = build(tmp_path, bars)
    add_agent(factory, "a-btc", "indodax:public:BTC/IDR:1h")
    feed.run_cycle()
    bars["btc_idr"].append(candle("btc_idr", clock.now + timedelta(minutes=50)))  # not closed yet
    feed.run_cycle()
    assert len(seen) == 3  # the bar closing 50 minutes from now was not published


def test_a_failing_source_backs_off_without_advancing_or_publishing(tmp_path: Path) -> None:
    bars = {"btc_idr": hourly("btc_idr", range(1, 6))}
    feed, factory, source, seen, clock = build(tmp_path, bars)
    add_agent(factory, "a-btc", "indodax:public:BTC/IDR:1h")
    source.fail = RuntimeError("HTTP 429")

    first = feed.run_cycle()
    second = feed.run_cycle()

    assert first.errors == ["btc_idr:RuntimeError"] and seen == []
    assert second.backoff_seconds > first.backoff_seconds > 0
    source.fail = None
    assert feed.run_cycle().events_published == 3  # recovers from the same cursor


def test_caps_stop_the_run_with_a_named_reason(tmp_path: Path) -> None:
    feed, factory, source, _, _ = build(
        tmp_path, {"btc_idr": hourly("btc_idr", range(1, 6))}, max_cycles=2, poll_seconds=30
    )
    add_agent(factory, "a-btc", "indodax:public:BTC/IDR:1h")
    run = feed.run()
    assert run.stopped_by == "MAX_CYCLES" and run.cycles == 2

    feed2, factory2, source2, _, _ = build(
        tmp_path / "b", {"btc_idr": hourly("btc_idr", range(1, 6))}, max_requests=1, poll_seconds=1
    )
    add_agent(factory2, "a-btc", "indodax:public:BTC/IDR:1h")
    run2 = feed2.run()
    assert run2.stopped_by == "MAX_REQUESTS"
    assert len(source2.requests) == 1

    feed3, factory3, _, _, _ = build(tmp_path / "c", {}, max_seconds=100, poll_seconds=60)
    add_agent(factory3, "a-btc", "indodax:public:BTC/IDR:1h")
    assert feed3.run().stopped_by == "MAX_SECONDS"


def test_a_stop_request_ends_the_run_gracefully(tmp_path: Path) -> None:
    stop = threading.Event()
    feed, factory, _, _, _ = build(tmp_path, {}, stop=stop, poll_seconds=1)
    add_agent(factory, "a-btc", "indodax:public:BTC/IDR:1h")
    stop.set()
    assert feed.run().stopped_by == "STOP_REQUESTED"


def test_without_running_agents_it_makes_no_requests(tmp_path: Path) -> None:
    bars = {"btc_idr": hourly("btc_idr", range(1, 6))}
    feed, factory, source, _, _ = build(tmp_path, bars, max_cycles=1)
    add_agent(factory, "a-paused", "indodax:public:BTC/IDR:1h", start=False)
    run = feed.run()
    assert source.requests == [] and run.requests == 0


def test_an_agent_fault_does_not_stop_the_others(tmp_path: Path) -> None:
    bars = {"btc_idr": hourly("btc_idr", range(1, 6))}
    feed, factory, _, seen, _ = build(tmp_path, bars)
    add_agent(factory, "a-1", "indodax:public:BTC/IDR:1h")
    add_agent(factory, "a-2", "indodax:public:BTC/IDR:1h")
    factory.retire("a-1")
    report = feed.run_cycle()
    assert {a for a, _, _ in seen} == {"a-2"}
    assert report.events_published == 3


def test_unknown_pairs_and_non_positive_caps_are_refused(tmp_path: Path) -> None:
    with pytest.raises(ValueError, match="FEED_PAIR_INVALID"):
        build(tmp_path, pairs=("not a pair",))
    with pytest.raises(ValueError, match="FEED_CAP_INVALID"):
        build(tmp_path / "x", max_cycles=0)
    with pytest.raises(ValueError, match="FEED_INTERVAL_INVALID"):
        BoundedShadowFeed(
            None, pairs=("btc_idr",), interval="7m", fetch_candles=lambda *a: [],
            state=FeedStateStore(tmp_path / "s.json"),
        )


def test_state_file_is_written_atomically_and_a_corrupt_one_fails_closed(tmp_path: Path) -> None:
    state = FeedStateStore(tmp_path / "s.json")
    state.save(sequence=7, cursors={"btc_idr": T0})
    again = FeedStateStore(tmp_path / "s.json")
    assert again.sequence == 7 and again.cursors["btc_idr"] == T0
    (tmp_path / "s.json").write_text("{not json", encoding="utf-8")
    with pytest.raises(ValueError, match="FEED_STATE_CORRUPT"):
        FeedStateStore(tmp_path / "s.json")
