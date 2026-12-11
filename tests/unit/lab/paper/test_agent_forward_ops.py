"""Forward-evidence plumbing of the agent factory: the venue learns each bar's close time, the code
version that processed each stretch of bars is recorded, and a feed gap is kept on the agent."""

from __future__ import annotations

import sqlite3
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from types import SimpleNamespace

from indodax_lab.backtest.events import MarketBar
from indodax_lab.contracts.identity import ArtifactRef
from indodax_lab.contracts.workbench import AgentManifest
from indodax_lab.paper.agents import AgentFactory
from indodax_lab.runtime.candidate import CanonicalMarketEvent

T0 = datetime(2026, 12, 1, 16, tzinfo=UTC)


class RecordingVenue:
    def __init__(self) -> None:
        self.bars: list[datetime | None] = []

    def at_bar(self, close_time: datetime | None) -> None:
        self.bars.append(close_time)


def _event(hours: int) -> CanonicalMarketEvent:
    close = T0 + timedelta(hours=hours)
    bar = MarketBar(
        pair="btc_idr", open_time=close - timedelta(hours=1), close_time=close,
        open=Decimal("100"), high=Decimal("100"), low=Decimal("100"), close=Decimal("100"),
        base_volume=Decimal("1"), quote_volume=Decimal("100"),
    )
    fetched = close + timedelta(days=8)  # a replayed bar: available long after it closed
    return CanonicalMarketEvent(
        event_id=f"evt_btc_idr_1h_{int(close.timestamp())}", feed_id="f", sequence=hours + 1,
        pair="btc_idr", event_time=fetched, available_at=fetched, observation=bar,
        quality_ref=None,
    )


def _factory(root: Path, venue: RecordingVenue | None = None) -> AgentFactory:
    factory = AgentFactory(
        root,
        candidate_resolver=lambda ref: SimpleNamespace(
            candidate_digest=ref.sha256, plan_digest="plan_a"
        ),
        **({"venue_factory": lambda _agent: venue} if venue is not None else {}),
    )
    if not factory.list_agents():
        factory.register(
            AgentManifest(
                agent_id="a1", version="v1",
                candidate_ref=ArtifactRef(kind="candidate", id="c", version="v1", sha256="a" * 64),
                cohort_id="cohort", initial_virtual_cash=Decimal("500000"),
                runtime_policy_refs=(), namespace_id="ns-a1",
                canonical_feed_identity="indodax:public:BTC/IDR:1h",
            )
        )
        factory.start("a1")
    return factory


def test_the_venue_is_told_the_bar_close_time_not_the_fetch_time(tmp_path: Path) -> None:
    venue = RecordingVenue()
    factory = _factory(tmp_path, venue)
    factory.process("a1", _event(0))
    assert venue.bars == [T0]


def test_each_code_version_is_recorded_from_the_first_bar_it_processed(
    tmp_path: Path, monkeypatch
) -> None:
    monkeypatch.setenv("GIT_SHA", "sha-old")
    factory = _factory(tmp_path)
    factory.process("a1", _event(0))
    factory.process("a1", _event(1))
    monkeypatch.setenv("GIT_SHA", "sha-new")  # a redeploy: a new process, a new factory
    factory = _factory(tmp_path)
    factory.process("a1", _event(2))
    monkeypatch.delenv("GIT_SHA")
    factory = _factory(tmp_path)
    factory.process("a1", _event(3))
    with sqlite3.connect(tmp_path / "agents.sqlite") as db:
        rows = db.execute(
            "SELECT namespace, git_sha, from_bar_close_utc FROM agent_code_versions ORDER BY seq"
        ).fetchall()
    assert rows == [
        ("ns-a1", "sha-old", T0.isoformat()),
        ("ns-a1", "sha-new", (T0 + timedelta(hours=2)).isoformat()),
        ("ns-a1", "unknown", (T0 + timedelta(hours=3)).isoformat()),
    ]


def test_a_feed_gap_is_kept_on_the_agent(tmp_path: Path) -> None:
    factory = _factory(tmp_path)
    factory.note_coverage_gap("a1", "btc_idr:2026-12-01T16:00:00+00:00..2026-12-01T18:00:00+00:00")
    assert factory.get("a1").coverage_gap.startswith("btc_idr:2026-12-01T16")
