"""Shared market journal (ADR-008): one owner polls the venue, consumers read by cursor."""

from __future__ import annotations

import io
import json
import threading
from datetime import UTC, datetime, timedelta
from pathlib import Path

from indodax_lab.cli import market_runtime, shadow
from indodax_lab.market.bar_journal import BarJournal
from tests.unit.lab.cli.test_shadow_run_cli import _root_with_running_agent
from tests.unit.lab.paper.test_live_feed import candle

NOW = datetime(2026, 10, 22, 12, tzinfo=UTC)


def _venue(bars, calls):
    def fetch(pair, start, end):
        calls.append((pair, start, end))
        return [b for b in bars if start < b.close_time <= end]

    return fetch


def test_owner_backfills_then_appends_only_new_closed_bars(tmp_path: Path) -> None:
    journal, calls = BarJournal(tmp_path), []
    bars = [candle("btc_idr", NOW - timedelta(hours=h)) for h in range(5, 0, -1)]
    open_bar = candle("btc_idr", NOW + timedelta(hours=1)).model_copy(update={"is_closed": False})
    fetch = _venue([*bars, open_bar], calls)
    kw = {"pairs": ["btc_idr"], "interval": "1h", "backfill_days": 1}
    assert market_runtime.run_cycle(journal, fetch, now=NOW, **kw) == {"btc_idr": 5}
    assert market_runtime.run_cycle(journal, fetch, now=NOW, **kw) == {"btc_idr": 0}
    bars.append(candle("btc_idr", NOW))
    fetch = _venue(bars, calls)
    assert market_runtime.run_cycle(journal, fetch, now=NOW + timedelta(minutes=5), **kw) == {
        "btc_idr": 1
    }
    # a second process sees the same bars through its own reader
    other = BarJournal(tmp_path)
    assert [b.close_time for b in other.read("btc_idr", "1h", NOW - timedelta(days=1), NOW)] == [
        b.close_time for b in bars
    ]


def test_a_revised_bar_never_rewrites_history(tmp_path: Path) -> None:
    journal = BarJournal(tmp_path)
    journal.append([candle("btc_idr", NOW, price="100")])
    assert journal.append([candle("btc_idr", NOW, price="101")]) == 0
    assert journal.records("btc_idr", "1h")[0].close == 100
    conflict = json.loads((tmp_path / "conflicts.jsonl").read_text(encoding="utf-8"))
    assert conflict["kept"]["close"] == "100" and conflict["seen"]["close"] == "101"


def test_a_torn_line_is_invisible_and_repaired_by_the_next_write(tmp_path: Path) -> None:
    journal = BarJournal(tmp_path)
    journal.append([candle("btc_idr", NOW - timedelta(hours=1))])
    path = journal.path("btc_idr", "1h")
    with path.open("ab") as handle:
        handle.write(b'{"schema_version": "v1", "pai')
    reader = BarJournal(tmp_path)
    assert len(reader.records("btc_idr", "1h")) == 1
    assert BarJournal(tmp_path).append([candle("btc_idr", NOW)]) == 1
    assert len(reader.records("btc_idr", "1h")) == 2


def test_only_one_owner_per_journal(tmp_path: Path) -> None:
    from indodax_lab.operations.service_lifecycle import SingleWriterLock

    held = SingleWriterLock(f"market-journal:{tmp_path.resolve()}", lock_root=tmp_path)
    held.acquire("someone")
    try:
        out = io.StringIO()
        code = market_runtime.main(
            ["--journal", str(tmp_path), "--pairs", "btc_idr", "--interval", "1h",
             "--max-cycles", "1"],
            stdout=out, fetch_factory=lambda *_: (lambda *a: []), stop=threading.Event(),
        )
    finally:
        held.release("someone")
    assert code == 1 and "JOURNAL_OWNER_ALREADY_RUNNING" in out.getvalue()


def test_shadow_consumers_read_the_journal_not_the_venue(tmp_path: Path) -> None:
    now = datetime.now(UTC).replace(minute=0, second=0, microsecond=0)
    BarJournal(tmp_path / "market").append(
        [candle("btc_idr", now - timedelta(hours=h)) for h in range(3)]
    )
    root = tmp_path / "agents"
    _root_with_running_agent(root)

    def venue(*_):
        raise AssertionError("a journal consumer must not call the venue")

    out = io.StringIO()
    code = shadow.main(
        ["--root", str(root), "run", "--pairs", "btc_idr", "--interval", "1h",
         "--max-cycles", "1", "--warmup-bars", "3", "--journal", str(tmp_path / "market")],
        stdout=out, fetch_factory=venue,
    )
    report = json.loads(out.getvalue())
    assert code == 0 and report["events_published"] == 3
