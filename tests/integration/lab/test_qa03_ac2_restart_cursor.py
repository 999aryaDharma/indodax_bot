"""QA-03-AC2 regression: SIGKILL/restart must not regress the durable agent cursor.

Defect found by the 2026-10-26 AC6 SIGKILL drill: after a restart, the first
replayed already-acknowledged event hit the kernel duplicate-ACK path, which
returned ``RuntimeStepResult(cursor=kernel._cursor_id())`` — and the fresh
process's in-memory ``_cursor`` is ``None`` (only the new-event path populates
it). ``AgentFactory.process`` then wrote that ``None`` over the durable
agents-row cursor, destroying restart restore ("cursor" invariant).
"""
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

BASE_TS = datetime(2025, 1, 1, tzinfo=UTC)
SHA_A = "a" * 64


def _manifest(agent_id: str) -> AgentManifest:
    return AgentManifest(
        agent_id=agent_id,
        version="v1",
        candidate_ref=ArtifactRef(kind="candidate", id="cand_rst", version="v1", sha256=SHA_A),
        cohort_id="cohort_qa03",
        initial_virtual_cash=Decimal("10000000"),
        currency="IDR",
        runtime_policy_refs=(),
        namespace_id=f"ns_{agent_id}",
        canonical_feed_identity="feed-p",
    )


def _binding() -> SimpleNamespace:
    return SimpleNamespace(candidate_digest=SHA_A, plan_digest="plan_a")


def _factory(root: Path) -> AgentFactory:
    return AgentFactory(
        root,
        candidate_resolver=lambda ref: _binding(),
        book_keeping=False,
    )


def _event(sequence: int) -> CanonicalMarketEvent:
    ts = BASE_TS + timedelta(minutes=sequence)
    price = Decimal("100")
    return CanonicalMarketEvent(
        event_id=f"feed-p:{sequence}",
        feed_id="feed-p",
        sequence=sequence,
        pair="btc_idr",
        event_time=ts,
        available_at=ts,
        observation=MarketBar(
            pair="btc_idr",
            open_time=ts - timedelta(minutes=1),
            close_time=ts,
            open=price,
            high=price,
            low=price,
            close=price,
            base_volume=Decimal("1"),
            quote_volume=price,
        ),
        quality_ref=None,
    )


def _agent_cursor(root: Path, agent_id: str) -> str | None:
    db = sqlite3.connect(root / "agents.sqlite")
    try:
        row = db.execute(
            "SELECT cursor FROM agents WHERE agent_id = ? AND version = ?",
            (agent_id, "v1"),
        ).fetchone()
        return None if row is None else row[0]
    finally:
        db.close()


def test_restart_replayed_duplicate_keeps_durable_cursor(tmp_path: Path) -> None:
    root = tmp_path / "root"
    factory = _factory(root)
    factory.register(_manifest("ag_rst"))
    factory.start("ag_rst", "v1")
    for seq in (1, 2, 3):
        factory.process("ag_rst", _event(seq), "v1")
    assert _agent_cursor(root, "ag_rst") == "feed-p:3"

    # SIGKILL/restart equivalent: a brand-new factory instance on the same store,
    # at-least-once delivery replays the last already-acknowledged event first.
    restarted = _factory(root)
    result = restarted.process("ag_rst", _event(3), "v1")
    assert result.status == "ACKNOWLEDGED"
    assert result.cursor == "feed-p:3", "duplicate ACK must report the durable cursor"
    assert _agent_cursor(root, "ag_rst") == "feed-p:3", (
        "agents-row cursor must not regress to NULL on a replayed duplicate"
    )

    # And the next genuinely new event still advances monotonically.
    restarted.process("ag_rst", _event(4), "v1")
    assert _agent_cursor(root, "ag_rst") == "feed-p:4"


def test_restart_replayed_duplicate_colonless_event_ids(tmp_path: Path) -> None:
    """Same defect with the real soak-feed id shape (`<pair>-e<seq>`, no colon).

    The rehydrate parser only restores the kernel cursor for `feed:seq` shapes, so a
    colon-less durable cursor must still round-trip through the duplicate-ACK path
    instead of NULLing the agents-row cursor.
    """
    root = tmp_path / "root2"
    factory = _factory(root)
    factory.register(_manifest("ag_rst2"))
    factory.start("ag_rst2", "v1")
    for seq in (1, 2, 3):
        factory.process("ag_rst2", _event_colonless(seq), "v1")
    assert _agent_cursor(root, "ag_rst2") == "btc_idr-e3"

    restarted = _factory(root)
    result = restarted.process("ag_rst2", _event_colonless(3), "v1")
    assert result.status == "ACKNOWLEDGED"
    assert result.cursor == "btc_idr-e3", "duplicate ACK must report the durable cursor"
    assert _agent_cursor(root, "ag_rst2") == "btc_idr-e3", (
        "agents-row cursor must not regress to NULL on a replayed duplicate"
    )


def _event_colonless(sequence: int) -> CanonicalMarketEvent:
    event = _event(sequence)
    return event.model_copy(
        update={
            "event_id": f"btc_idr-e{sequence}",
        }
    )
