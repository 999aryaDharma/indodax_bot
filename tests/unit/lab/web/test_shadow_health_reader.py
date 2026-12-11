"""Shadow fleet health for the System API: read-only, WARN on a stale feed or a HALTED agent, and
UNAVAILABLE (never zero) when the agent registry or the feed state is missing."""

from __future__ import annotations

import json
import sqlite3
from contextlib import closing
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from indodax_lab.web.system_api import create_system_app
from indodax_lab.web.system_readers import build_system_readers, shadow_health_reader

NOW = datetime(2026, 12, 10, 8, 5, tzinfo=UTC)


def _manifest(pair: str, interval: str = "1h") -> str:
    base, quote = pair.upper().split("_")
    return json.dumps({"canonical_feed_identity": f"indodax:public:{base}/{quote}:{interval}"})


def _root(
    tmp_path: Path,
    *,
    halted: bool = False,
    cursor_age_hours: float = 1.0,
    interval: str | None = "1h",
    eth_cursor: bool = True,
) -> Path:
    root = tmp_path / "agents"
    root.mkdir()
    with closing(sqlite3.connect(root / "agents.sqlite")) as db, db:
        db.execute(
            "CREATE TABLE agents (agent_id TEXT, version TEXT, lifecycle TEXT, cursor TEXT,"
            " coverage_gap TEXT, incidents_json TEXT, manifest_json TEXT)"
        )
        db.executemany(
            "INSERT INTO agents VALUES (?, 'v1', ?, NULL, ?, ?, ?)",
            [
                ("btc-c07", "RUNNING", None, "[]", _manifest("btc_idr")),
                ("eth-c02", "HALTED" if halted else "RUNNING", None,
                 json.dumps(["AGENT_STORE_FAULT:eth-c02:x"]) if halted else "[]",
                 _manifest("eth_idr")),
                ("sol-c02", "RETIRED", "sol_idr:a..b (seen x)", "[]", _manifest("sol_idr")),
            ],
        )
    cursor = (NOW - timedelta(hours=cursor_age_hours)).isoformat()
    cursors = {"btc_idr": cursor, "sol_idr": (NOW - timedelta(days=3)).isoformat()}
    if eth_cursor:
        cursors["eth_idr"] = (NOW - timedelta(minutes=50)).isoformat()
    state = {"sequence": 9, "cursors": cursors, **({"interval": interval} if interval else {})}
    (root / "feed_state.json").write_text(json.dumps(state), encoding="utf-8")
    return root


def _items(root: Path) -> dict[str, dict[str, str]]:
    snapshot = shadow_health_reader(root, clock=lambda: NOW)()
    assert snapshot.source == "research.shadow-health"
    return {item["id"]: item for item in snapshot.items}


def test_a_fresh_feed_with_running_agents_is_healthy(tmp_path: Path) -> None:
    items = _items(_root(tmp_path))
    assert items["shadow_health"]["text"] == "HEALTHY"
    assert items["feed:btc_idr"]["text"].startswith("HEALTHY")
    assert items["agent:btc-c07:v1"]["text"] == "RUNNING"
    assert "coverage gap (historical): sol_idr:a..b" in items["agent:sol-c02:v1"]["detail"]
    assert items["feed:sol_idr"]["text"].startswith("IDLE")  # only a retired agent: not stale


def test_a_halted_agent_warns_with_its_incident(tmp_path: Path) -> None:
    items = _items(_root(tmp_path, halted=True))
    assert items["shadow_health"]["text"] == "WARN"
    assert "eth-c02 HALTED" in items["shadow_health"]["detail"]
    assert "AGENT_STORE_FAULT" in items["agent:eth-c02:v1"]["detail"]


def test_no_new_bar_for_more_than_two_intervals_warns(tmp_path: Path) -> None:
    items = _items(_root(tmp_path, cursor_age_hours=2.5))
    assert items["shadow_health"]["text"] == "WARN"
    assert items["feed:btc_idr"]["text"].startswith("STALE")


@pytest.mark.parametrize("missing", ["agents.sqlite", "feed_state.json"])
def test_a_missing_file_makes_the_source_unavailable_not_zero(tmp_path: Path, missing) -> None:
    root = _root(tmp_path)
    (root / missing).unlink()
    with pytest.raises(FileNotFoundError):
        shadow_health_reader(root, clock=lambda: NOW)()
    app = create_system_app({"research.shadow-health": shadow_health_reader(root)})
    body = TestClient(app).get("/api/v1/system/shadow").json()
    (source,) = body["data"]["sources"]
    assert source["evidence"]["status"] == "UNAVAILABLE" and source["items"] == []


def test_the_reader_never_writes_to_the_agent_registry(tmp_path: Path) -> None:
    root = _root(tmp_path)
    before = (root / "agents.sqlite").read_bytes()
    _items(root)
    assert (root / "agents.sqlite").read_bytes() == before
    assert not (root / "agents.sqlite-journal").exists()


def test_the_system_readers_include_shadow_health_only_when_configured(tmp_path: Path) -> None:
    readers, _ = build_system_readers({})
    assert "research.shadow-health" not in readers
    readers, _ = build_system_readers({"SHADOW_AGENTS_DIR": str(_root(tmp_path))})
    assert "research.shadow-health" in readers


def test_the_stale_threshold_follows_the_interval_the_feed_saved(tmp_path: Path) -> None:
    items = _items(_root(tmp_path, cursor_age_hours=5, interval="4h"))
    assert items["feed:btc_idr"]["text"].startswith("HEALTHY")
    assert "WARN past 480 min" in items["feed:btc_idr"]["detail"]


def test_an_unknown_interval_is_flagged_not_guessed(tmp_path: Path) -> None:
    items = _items(_root(tmp_path, interval=None))
    assert items["shadow_health"]["text"] == "WARN"
    assert items["feed:btc_idr"]["text"].startswith("UNKNOWN")


def test_a_pair_with_running_agents_and_no_bar_is_flagged(tmp_path: Path) -> None:
    items = _items(_root(tmp_path, eth_cursor=False))
    assert items["feed:eth_idr"]["text"] == "NO_BAR"
    assert items["shadow_health"]["text"] == "WARN"
