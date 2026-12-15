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


def test_no_request_until_the_next_bar_can_have_closed(tmp_path: Path) -> None:
    # Every response is stored as wire bytes: polling an hourly bar each minute grew the
    # Production state ~50 MB/day and slowed its daily backup past the systemd timeout.
    bars = {"btc_idr": hourly("btc_idr", range(1, 6))}
    feed, factory, source, seen, clock = build(tmp_path, bars)
    add_agent(factory, "a-btc", "indodax:public:BTC/IDR:1h")
    feed.run_cycle()  # 05:02, cursor = bar closing 05:00

    clock.now = T0 + timedelta(hours=5, minutes=59)
    assert feed.run_cycle().requests == 0 and len(source.requests) == 1

    clock.now = T0 + timedelta(hours=6, minutes=1)
    bars["btc_idr"].append(candle("btc_idr", T0 + timedelta(hours=6)))
    report = feed.run_cycle()
    assert report.requests == 1 and report.events_published == 1
    assert seen[-1][1].endswith(str(int((T0 + timedelta(hours=6)).timestamp())))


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


def test_an_agent_added_later_is_warmed_up_alone_and_then_joins_the_live_bars(
    tmp_path: Path,
) -> None:
    bars = {"btc_idr": hourly("btc_idr", range(1, 6))}
    feed, factory, _, seen, clock = build(tmp_path, bars)
    add_agent(factory, "a-old", "indodax:public:BTC/IDR:1h")
    feed.run_cycle()
    add_agent(factory, "a-new", "indodax:public:BTC/IDR:1h")
    seen.clear()

    feed.run_cycle()  # no new bar: only the newcomer gets the last 3 closed bars
    assert [(a, e) for a, e, _ in seen] == [
        ("a-new", f"evt_btc_idr_1h_{int((T0 + timedelta(hours=h)).timestamp())}") for h in (3, 4, 5)
    ]
    seen.clear()
    clock.now += timedelta(hours=1)
    bars["btc_idr"].append(candle("btc_idr", T0 + timedelta(hours=6)))
    feed.run_cycle()
    assert sorted(a for a, _, _ in seen) == ["a-new", "a-old"]  # one new bar, both, no rewarm
    assert all(factory.get(a).lifecycle == "RUNNING" for a in ("a-old", "a-new"))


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


def test_sigterm_mid_cycle_stops_between_bars_and_the_next_run_resumes(tmp_path: Path) -> None:
    """A warmup cycle ran ~1 h, far past Docker's 30 s grace; stop is now checked per bar."""
    bars = {"btc_idr": hourly("btc_idr", range(1, 6))}
    stop = threading.Event()
    feed, factory, _, seen, _ = build(tmp_path, bars, stop=stop, max_cycles=1)
    add_agent(factory, "a-btc", "indodax:public:BTC/IDR:1h")
    factory._resolve_behavior = lambda _id: (  # noqa: SLF001 - stop arrives during bar 1
        lambda event, _state: (seen.append(event.sequence), stop.set(), ())[-1]
    )
    feed.run()
    assert seen == [1]
    again, factory2, _, seen2, _ = build(tmp_path, bars, max_cycles=1)
    again.run()
    assert [s for _a, _e, s in seen2] == [2, 3]  # nothing replayed, nothing skipped


def test_a_cycle_that_publishes_or_fails_is_logged(tmp_path: Path, caplog) -> None:
    """docker logs of the shadow container were empty: cycle errors were dropped."""
    import logging

    bars = {"btc_idr": hourly("btc_idr", range(1, 6))}
    feed, factory, _, _, _ = build(tmp_path, bars, max_cycles=2)
    add_agent(factory, "a-btc", "indodax:public:BTC/IDR:1h")
    with caplog.at_level(logging.INFO, logger="indodax_lab.paper.live_feed"):
        feed.run()  # cycle 1 publishes, cycle 2 is a quiet poll
        failing, _f, broken, _s, clock = build(tmp_path, bars, max_cycles=1)
        clock.now += timedelta(hours=1)  # the shared cursor is at 05:00: bar 06:00 is due
        broken.fail = TimeoutError()
        failing.run()
    lines = [r.getMessage() for r in caplog.records]
    assert len(lines) == 2, lines
    assert "3 bars published" in lines[0] and "btc_idr:TimeoutError" in lines[1]


def test_the_newest_context_chunk_ends_now_so_a_restart_never_repeats_its_request(
    tmp_path: Path,
) -> None:
    """It ended at the hour: a restart in the same hour asked the same range, whose open bar had
    changed, and the immutable wire store refused it until the hour rolled over."""
    from indodax_lab.runtime.live_context import CausalContextHistory

    feed, factory, source, _, clock = build(
        tmp_path, {}, max_cycles=1, context=CausalContextHistory(), context_days=1
    )
    add_agent(factory, "a-btc", "indodax:public:BTC/IDR:1h")
    feed.run()
    context_ends = [end for _pair, _start, end in source.requests[:-1]]
    assert context_ends[-1] == T0 + timedelta(hours=5, minutes=2)  # the clock, not 05:00
    assert all(end.minute == 0 for end in context_ends[:-1])


def test_a_consumer_without_agent_stores_still_gets_every_bar(tmp_path: Path) -> None:
    """The Production trader feeds through this class and has no get_store: the crash-mid-bar
    check killed its feed thread on the first bar (ASUS 2026-12-08 14:24Z)."""
    seen: list[str] = []

    class Trader:
        def agents_for_feed(self, identity):
            return [SimpleNamespace(agent_id="btc-c07", version="v1")]

        def process(self, agent_id, event, version):
            seen.append(event.event_id)

    bars = {"btc_idr": hourly("btc_idr", range(1, 8))}

    def run(hours: int) -> None:  # a restart: a new feed over the saved feed state
        BoundedShadowFeed(
            Trader(), pairs=("btc_idr",), interval="1h", fetch_candles=Source(bars),
            state=FeedStateStore(tmp_path / "feed_state.json"),
            clock=Clock(T0 + timedelta(hours=hours)), warmup_bars=3, max_cycles=1,
        ).run()

    run(5)
    assert len(seen) == 3
    run(7)  # the feed now has a cursor: the late-agent check runs too
    assert len(seen) == 5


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


def test_context_history_is_warmed_without_publishing_and_grows_before_agents_decide(
    tmp_path: Path,
) -> None:
    from indodax_lab.runtime.live_context import CausalContextHistory

    history = CausalContextHistory()
    bars = {"btc_idr": hourly("btc_idr", range(-47, 6))}
    feed, factory, source, seen, _ = build(tmp_path, bars, context=history, context_days=2)
    held_when_deciding: list[int] = []
    original = factory.process

    def spy(agent_id, event, version="v1"):
        context = history.context("btc_idr")
        held_when_deciding.append(event.observation.close_time in {
            b.close_time for b in bars_seen(history)
        })
        assert context  # the decision bar's pair already has context
        return original(agent_id, event, version)

    def bars_seen(h):
        return list(h._bars["btc_idr"].values())

    factory.process = spy
    add_agent(factory, "a-btc", "indodax:public:BTC/IDR:1h")
    report = feed.run_cycle()

    assert report.events_published == 3  # warmup history is context only, never events
    assert len(bars_seen(history)) == 48  # two closed days up to now; events add no duplicates
    assert held_when_deciding == [True, True, True]
    assert source.requests[0][0] == "btc_idr" and report.requests == 2


def test_context_warmup_requests_count_against_the_request_bound(tmp_path: Path) -> None:
    from indodax_lab.runtime.live_context import CausalContextHistory

    bars = {"btc_idr": hourly("btc_idr", range(-200, 6))}
    feed, factory, source, seen, _ = build(
        tmp_path, bars, context=CausalContextHistory(), context_days=8,
        context_chunk_bars=48, max_requests=3,
    )
    add_agent(factory, "a-btc", "indodax:public:BTC/IDR:1h")
    report = feed.run()
    assert report.requests == 3 and len(source.requests) == 3
    assert report.stopped_by == "MAX_REQUESTS"


class CappedSource(Source):
    """Like the public history_v2 endpoint: at most `cap` rows, the most recent ones."""

    def __init__(self, bars, cap: int) -> None:
        super().__init__(bars)
        self.cap = cap

    def __call__(self, pair, start, end):
        return list(super().__call__(pair, start, end))[-self.cap :]


def test_context_warmup_chunks_stay_under_the_venue_row_cap_so_history_has_no_holes(
    tmp_path: Path,
) -> None:
    """history_v2 returned 649 of 720 hourly rows for a 30-day window: 3-day holes every month."""
    from indodax_lab.runtime.live_context import CausalContextHistory

    history = CausalContextHistory()
    bars = {"btc_idr": hourly("btc_idr", range(-24 * 40, 6))}
    feed, factory, _, _, _ = build(tmp_path, bars, context=history, context_days=40)
    feed._fetch = CappedSource(bars, cap=649)
    add_agent(factory, "a-btc", "indodax:public:BTC/IDR:1h")
    feed.run_cycle()
    held = sorted(history._bars["btc_idr"])
    assert len(held) == 24 * 40
    assert all(b - a == timedelta(hours=1) for a, b in zip(held, held[1:]))


def test_a_bar_refetched_after_a_crash_mid_bar_does_not_halt_the_agents_that_had_it(
    tmp_path: Path,
) -> None:
    bars = {"btc_idr": hourly("btc_idr", range(1, 6))}
    feed, factory, _, seen, clock = build(tmp_path, bars)
    add_agent(factory, "a-one", "indodax:public:BTC/IDR:1h")
    add_agent(factory, "a-two", "indodax:public:BTC/IDR:1h")
    feed.run_cycle()

    # Bar 6 reached a-one, then the process died before the feed state was saved.
    clock.now += timedelta(hours=1)
    first = candle("btc_idr", T0 + timedelta(hours=6))
    first = first.model_copy(update={"available_at": first.close_time + timedelta(seconds=5)})
    factory.process("a-one", feed._event(first, 4, "indodax:public:BTC/IDR:1h"))
    # The restarted feed fetches bar 6 again: same bar, a later receive time, other bytes.
    again = first.model_copy(update={"available_at": first.close_time + timedelta(seconds=40)})
    bars["btc_idr"].append(again)
    seen.clear()
    restarted = BoundedShadowFeed(
        factory, pairs=("btc_idr",), interval="1h", fetch_candles=Source(bars),
        state=FeedStateStore(tmp_path / "feed_state.json"), clock=clock, sleep=clock.sleep,
        warmup_bars=3,
    )

    report = restarted.run_cycle()

    assert report.agent_faults == []
    assert [a for a, _, _ in seen] == ["a-two"]
    for agent in ("a-one", "a-two"):
        assert not factory.get_store(agent).restore().halted


def test_a_missing_hour_between_closed_bars_is_flagged_never_filled(tmp_path: Path) -> None:
    """coverage_gap was NULL for every agent although the venue drops hours now and then."""
    bars = {"btc_idr": hourly("btc_idr", range(3, 6))}
    feed, factory, _, seen, clock = build(tmp_path, bars)
    add_agent(factory, "a-btc", "indodax:public:BTC/IDR:1h")
    assert feed.run_cycle().gaps == [] and len(seen) == 3

    clock.now += timedelta(hours=3)
    bars["btc_idr"] += hourly("btc_idr", range(7, 9))  # hour 6 never arrives
    seen.clear()
    report = feed.run_cycle()

    after, before = T0 + timedelta(hours=5), T0 + timedelta(hours=7)
    gap = f"btc_idr:{after.isoformat()}..{before.isoformat()}"
    assert report.gaps == [gap]
    assert len(seen) == 2  # bars 7 and 8 only: nothing fabricated for hour 6
    assert factory.get("a-btc").coverage_gap.startswith(f"{gap} (seen ")


def test_a_gap_in_a_late_joiners_warmup_is_flagged_on_that_agent_only(tmp_path: Path) -> None:
    bars = {"btc_idr": hourly("btc_idr", range(3, 6))}
    feed, factory, _, _, clock = build(tmp_path, bars)
    add_agent(factory, "a-old", "indodax:public:BTC/IDR:1h")
    feed.run_cycle()
    del bars["btc_idr"][1]  # hour 4 is gone from the source when the newcomer warms up
    add_agent(factory, "a-new", "indodax:public:BTC/IDR:1h")
    report = feed.run_cycle()
    after, before = T0 + timedelta(hours=3), T0 + timedelta(hours=5)
    assert report.gaps == [f"btc_idr:{after.isoformat()}..{before.isoformat()}"]
    assert factory.get("a-new").coverage_gap.startswith(report.gaps[0])
    assert factory.get("a-old").coverage_gap is None


def test_the_feed_state_keeps_its_interval_for_readers(tmp_path: Path) -> None:
    bars = {"btc_idr": hourly("btc_idr", range(3, 6))}
    feed, factory, _, _, _ = build(tmp_path, bars)
    add_agent(factory, "a-btc", "indodax:public:BTC/IDR:1h")
    feed.run_cycle()
    assert FeedStateStore(tmp_path / "feed_state.json").interval == "1h"
