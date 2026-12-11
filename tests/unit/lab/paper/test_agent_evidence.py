from __future__ import annotations

import json
import sqlite3
from contextlib import closing
from decimal import Decimal
from pathlib import Path

from indodax_lab.execution.state_store import ExecutionStateStore
from indodax_lab.paper.agent_evidence import agent_activity, forward_evidence


def _store(path: Path, bars: list[tuple[str, str]], fills: list[tuple[str, str, str, str]]):
    ExecutionStateStore(path, namespace="ns", initial_cash=Decimal("1000"))
    with sqlite3.connect(path) as db:
        for n, (hour, close) in enumerate(bars):
            data = {"observation": {"close_time": f"2026-12-08T{hour}:00:00Z", "close": close}}
            # The agent started at 09:30: every bar closed before it is the feed's warmup.
            db.execute(
                "INSERT INTO events_inbox VALUES (?, ?, 'h', ?, 'ACKNOWLEDGED', 0, ?, ?, ?)",
                (f"env{n}", f"evt{n}", n, json.dumps(data), "2026-12-08T09:30:00+00:00", "x"),
            )
        for n, (hour, qty, cash, pnl) in enumerate(fills):
            postings = [{"account": "cash", "amount": cash}, {"account": "pnl", "amount": pnl}]
            db.execute(
                "INSERT INTO ledger_transactions (transaction_id, timestamp_utc, base_qty_delta,"
                " postings_json, prev_hash, entry_hash) VALUES (?, ?, ?, ?, 'p', 'e')",
                (f"tx{n}", f"2026-12-08T{hour}:00:00+00:00", qty, json.dumps(postings)),
            )


def test_trades_on_warmup_bars_are_not_forward_evidence(tmp_path: Path) -> None:
    path = tmp_path / "ns.db"
    bars = [("06", "90"), ("07", "95"), ("08", "100"), ("09", "110"), ("10", "121"),
            ("11", "99"), ("12", "130")]
    fills = [
        ("06", "1", "-90", "0"), ("07", "-1", "95", "5"),  # warmup round trip: not counted
        ("08", "1", "-100", "0"),  # warmup entry, still held when the agent starts
        ("10", "-1", "121", "-21"),  # its exit is forward, the trade is not: not counted
        ("10", "1", "-121", "0"),  # forward entry
        ("11", "-1", "99", "22"),  # forward exit at a loss (the ledger posts pnl = -gross)
    ]
    _store(path, bars, fills)

    evidence = forward_evidence(path, "1000")  # agent records keep money as text

    base = Decimal("1015")  # 1000 - 90 + 95 - 100 + 110 (held unit marked at the 09:00 close)
    assert evidence["net_return"] == Decimal("1004") / base - 1  # 1026 at 10:00, 1004 from 11:00
    assert evidence["max_drawdown"] == Decimal("22") / Decimal("1026")
    assert evidence["closed_trades_count"] == 1
    assert evidence["win_rate"] == 0
    assert evidence["forward_days"] == 0
    assert evidence["marks_available"] is True


def test_an_agent_that_has_seen_no_bar_has_no_evidence(tmp_path: Path) -> None:
    path = tmp_path / "ns.db"
    _store(path, [], [])
    assert forward_evidence(path, Decimal("1000")) is None
    assert forward_evidence(tmp_path / "missing.db", Decimal("1000")) is None


def test_the_detail_page_sees_each_fill_with_its_price_fee_pnl_and_phase(tmp_path: Path) -> None:
    """The Agents page showed only the wallet's identity: no trade, price, fee or position."""
    path = tmp_path / "ns.db"
    _store(path, [("09", "100"), ("10", "110")], [])
    with sqlite3.connect(path) as db:
        for n, (hour, qty, postings) in enumerate([
            ("08", "1", [("cash", "-1010"), ("asset", "1000"), ("fee", "10")]),  # warmup
            ("10", "-1", [("cash", "1090"), ("asset", "-1000"), ("fee", "10"), ("pnl", "-100")]),
            ("10", "2", [("cash", "-2205"), ("asset", "2200"), ("fee", "5")]),
        ]):
            db.execute(
                "INSERT INTO ledger_transactions (transaction_id, timestamp_utc, pair,"
                " base_qty_delta, postings_json, prev_hash, entry_hash)"
                " VALUES (?, ?, 'btc_idr', ?, ?, 'p', 'e')",
                (f"tx{n}", f"2026-12-08T{hour}:00:00+00:00", qty,
                 json.dumps([{"account": a, "amount": v} for a, v in postings])),
            )
        gate = {"gate": [{"reason": "VETOED", "probability": 0.2}]}
        db.execute(
            "INSERT INTO state_snapshots (revision, feed_cursor, state_json,"
            " state_sha256, last_transaction_id, created_at_utc) VALUES"
            " (1, 'c', ?, 'h', 'tx2', '2026-12-08T10:00:01+00:00')",
            (json.dumps(gate),),
        )

    activity = agent_activity(path)

    assert activity["held_qty"] == "2" and activity["fills_total"] == 3
    newest, sold, bought = activity["fills"]  # newest first
    assert (bought["side"], Decimal(bought["price"]), bought["phase"]) == ("BUY", 1000, "WARMUP")
    assert (sold["side"], Decimal(sold["price"]), sold["fee"]) == ("SELL", 1100, "10")
    assert Decimal(sold["gross_pnl"]) == 100 and sold["phase"] == "FORWARD"
    assert Decimal(newest["price"]) == 1100 and newest["gross_pnl"] is None
    assert activity["gate_decisions"] == [{"reason": "VETOED", "probability": 0.2}]
    assert agent_activity(tmp_path / "missing.db") is None


def test_the_detail_page_gets_price_wallet_per_bar_and_the_open_position(tmp_path: Path) -> None:
    """A newbie owner needs to see the price, the trades on it and what is held now."""
    path = tmp_path / "ns.db"
    _store(path, [("09", "100"), ("10", "110")], [])
    with sqlite3.connect(path) as db:
        db.execute(
            "INSERT INTO ledger_transactions (transaction_id, timestamp_utc, pair,"
            " base_qty_delta, postings_json, prev_hash, entry_hash)"
            " VALUES ('tx0', '2026-12-08T10:00:00+00:00', 'btc_idr', '2', ?, 'p', 'e')",
            (json.dumps([{"account": "cash", "amount": "-205"},
                         {"account": "fee", "amount": "5"}]),),
        )
        exits = {"exit_state": {"positions": [{"entry_price": "100", "stop_loss": "98",
                                               "take_profit": None, "bars_held": 1}]}}
        db.execute(
            "INSERT INTO state_snapshots (revision, feed_cursor, state_json,"
            " state_sha256, last_transaction_id, created_at_utc) VALUES"
            " (1, 'c', ?, 'h', 'tx0', '2026-12-08T10:00:01+00:00')",
            (json.dumps(exits),),
        )

    activity = agent_activity(path)

    first, last = activity["bars"]  # oldest first
    assert activity["base"] == first  # the last warmup bar (09:00) is where forward returns start
    assert agent_activity(path, chart_bars=1)["bars"] == [last]
    assert (first["close"], first["qty"], first["cash_delta"]) == ("100", "0", "0")
    assert (last["close"], last["qty"], last["cash_delta"]) == ("110", "2", "-205")
    position = activity["position"]
    assert (position["cost"], position["value"], position["unrealized_pnl"]) == ("205", "220", "15")
    assert (position["stop_loss"], position["take_profit"]) == ("98", None)
    assert position["bars_held"] == 1


def test_views_are_served_again_until_the_feed_writes_to_the_store(tmp_path: Path) -> None:
    path = tmp_path / "ns.db"
    _store(path, [("08", "100"), ("10", "110")], [])
    first = forward_evidence(path, "1000")
    first["mutated_by_a_caller"] = True  # a caller's change must not leak into the cache
    again = forward_evidence(path, "1000")
    assert "mutated_by_a_caller" not in again
    reads = []
    original = sqlite3.connect
    try:
        sqlite3.connect = lambda *a, **k: reads.append(a) or original(*a, **k)  # type: ignore[assignment]
        forward_evidence(path, "1000")
        agent_activity(path)
        agent_activity(path)
        assert len(reads) == 1  # the evidence came from the cache; activity read once
        with original(path) as db:  # the feed writes a new bar: the next read sees it
            data = {"observation": {"close_time": "2026-12-08T11:00:00Z", "close": "121"}}
            db.execute(
                "INSERT INTO events_inbox VALUES ('env9', 'evt9', 'h', 9, 'ACKNOWLEDGED', 0, ?, ?,"
                " 'x')", (json.dumps(data), "2026-12-08T09:30:00+00:00"),
            )
        assert agent_activity(path)["bars"][-1]["close"] == "121"
        assert len(reads) == 2
    finally:
        sqlite3.connect = original  # type: ignore[assignment]


def _late_store(path: Path) -> None:
    """Agent started 09:30; down 10:01-13:05, so the 11:00 and 12:00 bars came in late."""
    ExecutionStateStore(path, namespace="ns", initial_cash=Decimal("1000"))
    rows = [("09", "100", "09:30"), ("10", "100", "10:01"), ("11", "100", "13:05"),
            ("12", "110", "13:05"), ("13", "120", "13:05"), ("14", "120", "14:01")]
    fills = [("10", "1", "-100", "0"), ("11", "-1", "100", "0"),  # forward round trip
             ("11", "1", "-100", "0"), ("13", "-1", "120", "-20")]  # entered on a late bar
    with sqlite3.connect(path) as db:
        for n, (hour, close, processed) in enumerate(rows):
            data = {"observation": {"close_time": f"2026-12-08T{hour}:00:00Z", "close": close}}
            db.execute(
                "INSERT INTO events_inbox VALUES (?, ?, 'h', ?, 'ACKNOWLEDGED', 0, ?, ?, ?)",
                (f"env{n}", f"evt{n}", n, json.dumps(data),
                 f"2026-12-08T{processed}:00+00:00", "x"),
            )
        for n, (hour, qty, cash, pnl) in enumerate(fills):
            postings = [{"account": "cash", "amount": cash}, {"account": "pnl", "amount": pnl}]
            db.execute(
                "INSERT INTO ledger_transactions (transaction_id, timestamp_utc, base_qty_delta,"
                " postings_json, prev_hash, entry_hash) VALUES (?, ?, ?, ?, 'p', 'e')",
                (f"tx{n}", f"2026-12-08T{hour}:00:00+00:00", qty, json.dumps(postings)),
            )


def test_bars_processed_long_after_they_closed_are_flagged_and_their_trades_not_counted(
    tmp_path: Path,
) -> None:
    """Catch-up after an outage fills at bar prices, not the live book: not forward trades."""
    path = tmp_path / "ns.db"
    _late_store(path)
    evidence = forward_evidence(path, "1000")
    assert evidence["catch_up_bars"] == 2
    assert evidence["catch_up_trades"] == 2  # the 10:00 trade exits on a late bar, the other enters
    assert evidence["closed_trades_count"] == 0


def test_evidence_is_split_into_segments_by_the_code_version_that_produced_it(
    tmp_path: Path,
) -> None:
    root = tmp_path / "agents"
    (root / "stores").mkdir(parents=True)
    path = root / "stores" / "ns.db"
    _store(path, [("09", "100"), ("10", "110"), ("11", "100"), ("12", "130")],
           [("10", "1", "-110", "0"), ("11", "-1", "100", "10"),
            ("12", "1", "-130", "0")])
    with sqlite3.connect(root / "agents.sqlite") as db:
        db.execute(
            "CREATE TABLE agent_code_versions (seq INTEGER PRIMARY KEY AUTOINCREMENT, namespace"
            " TEXT, git_sha TEXT, from_bar_close_utc TEXT, recorded_at_utc TEXT)"
        )
        db.executemany(
            "INSERT INTO agent_code_versions (namespace, git_sha, from_bar_close_utc,"
            " recorded_at_utc) VALUES (?, ?, ?, 'x')",
            [("ns", "sha-a", "2026-12-08T09:00:00+00:00"),
             ("other", "sha-z", "2026-12-08T09:00:00+00:00"),
             ("ns", "sha-b", "2026-12-08T12:00:00+00:00")],
        )
    evidence = forward_evidence(path, "1000")
    assert evidence["code_version"] == "sha-b"
    assert evidence["code_segments"] == [
        {"git_sha": "sha-a", "from": "2026-12-08T09:00:00+00:00", "forward_bars": 2,
         "closed_trades_count": 1},
        {"git_sha": "sha-b", "from": "2026-12-08T12:00:00+00:00", "forward_bars": 1,
         "closed_trades_count": 0},
    ]
    assert forward_evidence(tmp_path / "ns.db", "1000") is None  # missing store, as before


def test_a_store_without_code_versions_says_so(tmp_path: Path) -> None:
    path = tmp_path / "ns.db"
    _store(path, [("09", "100"), ("10", "110")], [])
    evidence = forward_evidence(path, "1000")
    assert evidence["code_version"] is None and evidence["code_segments"] == []


def _versions_root(tmp_path: Path, rows: list[tuple[str, str]]) -> Path:
    root = tmp_path / "agents"
    (root / "stores").mkdir(parents=True)
    path = root / "stores" / "ns.db"
    _store(path, [("09", "100"), ("10", "110"), ("11", "100"), ("12", "130")],
           [("10", "1", "-110", "0"), ("11", "-1", "100", "10")])
    with closing(sqlite3.connect(root / "agents.sqlite")) as db, db:
        db.execute(
            "CREATE TABLE agent_code_versions (seq INTEGER PRIMARY KEY AUTOINCREMENT, namespace"
            " TEXT, git_sha TEXT, from_bar_close_utc TEXT, recorded_at_utc TEXT)"
        )
        db.executemany(
            "INSERT INTO agent_code_versions (namespace, git_sha, from_bar_close_utc,"
            " recorded_at_utc) VALUES ('ns', ?, ?, 'x')", rows,
        )
    return path


def test_forward_bars_before_the_first_recorded_version_form_an_unrecorded_segment(
    tmp_path: Path,
) -> None:
    path = _versions_root(tmp_path, [("sha-b", "2026-12-08T11:00:00+00:00")])
    segments = forward_evidence(path, "1000")["code_segments"]
    assert segments == [
        {"git_sha": None, "from": "2026-12-08T10:00:00+00:00", "forward_bars": 1,
         "closed_trades_count": 1},
        {"git_sha": "sha-b", "from": "2026-12-08T11:00:00+00:00", "forward_bars": 2,
         "closed_trades_count": 0},
    ]
    assert sum(s["forward_bars"] for s in segments) == 3  # every forward bar is in one segment


def test_an_unreadable_version_registry_is_named_and_never_cached(tmp_path: Path) -> None:
    path = _versions_root(tmp_path, [("sha-a", "2026-12-08T09:00:00+00:00")])
    registry = path.parent.parent / "agents.sqlite"
    good = registry.read_bytes()
    registry.write_bytes(b"not a database" * 100)
    evidence = forward_evidence(path, "1000")
    assert evidence["code_segments"] is None
    assert evidence["code_segments_unavailable"].startswith("AGENT_CODE_VERSIONS_UNREADABLE")
    registry.write_bytes(good)  # the store did not change, yet the next read is fresh
    assert forward_evidence(path, "1000")["code_version"] == "sha-a"
