"""Task 2.4 gap-closure: qualification evidence producers (D2/G3).

Contract:
- Fee/slippage samples, regime coverage and per-candidate incident history are
  built ONLY from real forward data (forward trades / IncidentStore), never
  from seeds or invented constants.
- Without data each producer returns {"status": "UNAVAILABLE", "reason": ...}
  with a named reason; never zeros or guessed values.
- Incident wiring reuses the existing qualification reader
  (paper.promotion.check_qualification_decision); no API redesign.

All trades below are synthetic test fixtures standing in for forward data.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from decimal import Decimal
from types import SimpleNamespace

from indodax_lab.api.services.incidents import Condition, IncidentStore
from indodax_lab.evaluation import qualification_producers as qp
from indodax_lab.paper.promotion import check_qualification_decision
from indodax_lab.paper.shadow_store import ShadowStateStore

NOW = datetime(2026, 9, 21, 12, 0, 0, tzinfo=UTC)


def _trade(trade_id, candidate, entry_offset_days, exit_offset_days, **extra):
    entry = NOW - timedelta(days=entry_offset_days)
    exit_ = NOW - timedelta(days=exit_offset_days)
    base = {
        "trade_id": trade_id,
        "strategy_id": candidate,
        "pair": "btc_idr",
        "entry_price": "100000000",
        "exit_price": "101000000",
        "qty": "0.01",
        "buy_fee": "3000",
        "sell_fee": "3030",
        "entry_ts": entry.isoformat(),
        "exit_ts": exit_.isoformat(),
    }
    base.update(extra)
    return base


def test_fee_samples_from_forward_trades():
    trades = [_trade(f"t{i}", "cand-A", 95, 90 - i) for i in range(3)]
    out = qp.fee_slippage_samples("cand-A", trades)
    assert out["status"] == "AVAILABLE"
    assert out["count"] == 3
    assert len(out["samples"]) == 3
    first = out["samples"][0]
    assert first["total_fee"] == "6030"
    assert Decimal(first["total_fee"]) > 0


def test_fee_samples_empty_is_unavailable_not_zero():
    out = qp.fee_slippage_samples("cand-A", [])
    assert out["status"] == "UNAVAILABLE"
    assert "no_closed_trades" in out["reason"]
    assert "samples" not in out


def test_fee_samples_missing_fee_fields_is_unavailable():
    trades = [_trade("t1", "cand-A", 95, 90)]
    del trades[0]["buy_fee"]
    out = qp.fee_slippage_samples("cand-A", trades)
    assert out["status"] == "UNAVAILABLE"
    assert "fee" in out["reason"].lower()


def test_slippage_without_intended_price_is_unavailable():
    trades = [_trade("t1", "cand-A", 95, 90)]
    out = qp.slippage_samples("cand-A", trades)
    assert out["status"] == "UNAVAILABLE"
    assert "intended" in out["reason"].lower()


def test_slippage_with_intended_price_is_available():
    trades = [_trade("t1", "cand-A", 95, 90, intended_entry_price="99900000")]
    out = qp.slippage_samples("cand-A", trades)
    assert out["status"] == "AVAILABLE"
    assert out["count"] == 1


def test_regime_coverage_counts_labeled_trades():
    trades = [
        _trade("t1", "cand-A", 95, 90, regime="bull"),
        _trade("t2", "cand-A", 89, 80, regime="bull"),
        _trade("t3", "cand-A", 79, 70, regime="sideways"),
    ]
    out = qp.regime_coverage("cand-A", trades)
    assert out["status"] == "AVAILABLE"
    assert out["coverage"] == {"bull": 2, "sideways": 1}
    assert out["unlabeled_count"] == 0


def test_regime_coverage_without_labels_is_unavailable():
    trades = [_trade("t1", "cand-A", 95, 90)]
    out = qp.regime_coverage("cand-A", trades)
    assert out["status"] == "UNAVAILABLE"
    assert "regime" in out["reason"].lower()


def test_incident_history_links_only_candidate(tmp_path):
    store = IncidentStore(tmp_path / "incidents.sqlite3")
    mine = store.open_incident(
        Condition(
            key="recon",
            severity="CRITICAL",
            title="Reconciliation mismatch",
            subsystem="reconciler",
            detail={"candidate_id": "cand-A"},
        ),
        NOW - timedelta(days=10),
    )
    store.open_incident(
        Condition(
            key="venue",
            severity="WARN",
            title="Venue degraded",
            subsystem="venue",
            detail={"candidate_id": "cand-B"},
        ),
        NOW - timedelta(days=9),
    )
    out = qp.candidate_incident_history("cand-A", store)
    assert out["status"] == "AVAILABLE"
    assert mine in [row["id"] for row in out["linked"]]
    assert len(out["linked"]) == 1
    assert out["unresolved_count"] == 1
    assert len(out["incident_refs"]) == 1


def test_incident_history_resolved_not_unresolved(tmp_path):
    store = IncidentStore(tmp_path / "incidents.sqlite3")
    iid = store.open_incident(
        Condition(
            key="recon",
            severity="CRITICAL",
            title="Reconciliation mismatch",
            subsystem="reconciler",
            detail={"strategy_id": "cand-A"},
        ),
        NOW - timedelta(days=10),
    )
    store.close_incident(iid, NOW - timedelta(days=5), {"observed": "ok"})
    out = qp.candidate_incident_history("cand-A", store)
    assert out["status"] == "AVAILABLE"
    assert out["unresolved_count"] == 0
    assert out["incident_refs"] == ()


def test_incident_history_empty_store_is_unavailable(tmp_path):
    store = IncidentStore(tmp_path / "incidents.sqlite3")
    out = qp.candidate_incident_history("cand-A", store)
    assert out["status"] == "UNAVAILABLE"
    assert "no_observations" in out["reason"]


def test_forward_window_stats_elapsed_days():
    trades = [
        _trade("t1", "cand-A", 95, 90),
        _trade("t2", "cand-A", 50, 5),
    ]
    out = qp.forward_window_stats("cand-A", trades)
    assert out["status"] == "AVAILABLE"
    assert out["closed_forward_trades"] == 2
    assert out["elapsed_days"] >= 90


def test_forward_window_stats_no_timestamps_is_unavailable():
    trades = [_trade("t1", "cand-A", 95, 90)]
    for key in ("entry_ts", "exit_ts"):
        del trades[0][key]
    out = qp.forward_window_stats("cand-A", trades)
    assert out["status"] == "UNAVAILABLE"


def test_load_forward_trades_missing_checkpoint_is_unavailable(tmp_path):
    out = qp.load_forward_trades(tmp_path / "shadow.sqlite3", "cand-A")
    assert out["status"] == "UNAVAILABLE"
    assert "checkpoint" in out["reason"].lower()


def test_load_forward_trades_filters_candidate(tmp_path):
    path = tmp_path / "shadow.sqlite3"
    ShadowStateStore(path).save_checkpoint(
        {
            "closed_trades": [
                {
                    "trade_id": "t1",
                    "strategy_id": "cand-A",
                    "pair": "btc_idr",
                    "buy_fee": 3000.0,
                    "sell_fee": 3030.0,
                },
                {
                    "trade_id": "t2",
                    "strategy_id": "cand-B",
                    "pair": "eth_idr",
                    "buy_fee": 100.0,
                    "sell_fee": 100.0,
                },
            ]
        },
        event_id="e1",
        event_type="PAPER_EXIT",
    )
    out = qp.load_forward_trades(path, "cand-A")
    assert out["status"] == "AVAILABLE"
    assert [t["trade_id"] for t in out["trades"]] == ["t1"]


def test_evidence_wiring_blocks_hidden_unresolved_incident(tmp_path):
    store = IncidentStore(tmp_path / "incidents.sqlite3")
    store.open_incident(
        Condition(
            key="recon",
            severity="CRITICAL",
            title="Reconciliation mismatch",
            subsystem="reconciler",
            detail={"candidate_id": "cand-A"},
        ),
        NOW - timedelta(days=10),
    )
    decision = SimpleNamespace(
        qualified=True,
        elapsed_days=100,
        closed_forward_trades=120,
        incident_refs=(),
        rejection_reasons=(),
    )
    assert check_qualification_decision(decision) is True
    evidence = qp.build_qualification_evidence(
        "cand-A", closed_trades=[_trade("t1", "cand-A", 95, 90)], incident_store=store
    )
    assert qp.check_qualification_with_evidence(decision, evidence) is False


def test_evidence_wiring_blocks_when_incidents_unknown(tmp_path):
    """Review 2.2/2.4 #3: unknown incident history blocks, never passes silent."""
    store = IncidentStore(tmp_path / "incidents.sqlite3")
    decision = SimpleNamespace(
        qualified=True,
        elapsed_days=100,
        closed_forward_trades=120,
        incident_refs=(),
        rejection_reasons=(),
    )
    evidence = qp.build_qualification_evidence(
        "cand-A", closed_trades=[_trade("t1", "cand-A", 95, 90)], incident_store=store
    )
    assert evidence["incident_history"]["status"] == "UNAVAILABLE"
    assert qp.check_qualification_with_evidence(decision, evidence) is False


def test_evidence_wiring_passes_when_monitored_and_clean(tmp_path):
    """Monitored store, nothing linked to the candidate: clean passes."""
    from indodax_lab.api.services.incidents import Condition

    store = IncidentStore(tmp_path / "incidents.sqlite3")
    store.open_incident(
        Condition(
            key="disk",
            severity="WARNING",
            title="Disk warm",
            subsystem="ops",
            detail={"candidate_id": "other-cand"},
        ),
        NOW - timedelta(days=3),
    )
    decision = SimpleNamespace(
        qualified=True,
        elapsed_days=100,
        closed_forward_trades=120,
        incident_refs=(),
        rejection_reasons=(),
    )
    evidence = qp.build_qualification_evidence(
        "cand-A", closed_trades=[_trade("t1", "cand-A", 95, 90)], incident_store=store
    )
    assert evidence["incident_history"]["status"] == "AVAILABLE"
    assert qp.check_qualification_with_evidence(decision, evidence) is True


def test_naive_timestamps_are_refused_not_assumed_utc():
    """Review 2.2/2.4 #2: naive timestamps yield UNAVAILABLE, not assumed UTC."""
    trade = _trade("t1", "cand-A", 95, 90)
    trade["entry_ts"] = "2026-06-01T00:00:00"
    trade["exit_ts"] = "2026-09-01T00:00:00"
    out = qp.forward_window_stats("cand-A", [trade])
    assert out["status"] == "UNAVAILABLE"


def test_unavailable_evidence_projects_to_none_not_zero():
    """Review 2.2/2.4 #1: unknown stays unknown in the projected fields."""
    fields = qp.as_qualification_fields(
        {
            "forward_window": {"status": "UNAVAILABLE", "reason": "x"},
            "incident_history": {"status": "UNAVAILABLE", "reason": "y"},
        }
    )
    assert fields.elapsed_days is None
    assert fields.closed_forward_trades is None
    assert fields.incidents_unknown is True


# -- I4 (audit 2026-12-10): wired to the AgentFactory stores ------------------------------------


def _agent_store(path, fills, late_hours=()):
    import json
    import sqlite3

    from indodax_lab.execution.state_store import ExecutionStateStore

    ExecutionStateStore(path, namespace="ns", initial_cash=Decimal("1000"))
    with sqlite3.connect(path) as db:
        data = {"observation": {"close_time": "2026-12-08T09:00:00Z", "close": "100"}}
        db.execute(
            "INSERT INTO events_inbox VALUES ('env0', 'evt0', 'h', 0, 'ACKNOWLEDGED', 0, ?, ?, ?)",
            (json.dumps(data), "2026-12-08T09:30:00+00:00", "x"),
        )
        for n, hour in enumerate(sorted({h for h, _, _ in fills if h >= "10"}), start=1):
            # Forward bars: processed a minute after the close, or hours later (catch-up).
            data = {"observation": {"close_time": f"2026-12-08T{hour}:00:00Z", "close": "100"}}
            processed = f"2026-12-08T{hour}:01:00+00:00"
            if hour in late_hours:
                processed = "2026-12-08T23:00:00+00:00"
            db.execute(
                "INSERT INTO events_inbox VALUES (?, ?, 'h', ?, 'ACKNOWLEDGED', 0, ?, ?, ?)",
                (f"env{n}", f"evt{n}", n, json.dumps(data), processed, "x"),
            )
        for n, (hour, qty, fee) in enumerate(fills):
            db.execute(
                "INSERT INTO ledger_transactions (transaction_id, timestamp_utc, pair,"
                " base_qty_delta, postings_json, prev_hash, entry_hash)"
                " VALUES (?, ?, 'btc_idr', ?, ?, 'p', 'e')",
                (f"tx{n}", f"2026-12-08T{hour}:00:00+00:00", qty,
                 json.dumps([{"account": "fee", "amount": fee}])),
            )


def test_agent_store_forward_round_trips_feed_fee_samples(tmp_path):
    path = tmp_path / "ns.db"
    _agent_store(path, [
        ("08", "1", "10"), ("10", "-1", "11"),  # warmup entry: not a forward trade
        ("11", "2", "5"), ("12", "-1", "3"), ("13", "-1", "2"),  # forward, closed in two sells
        ("14", "1", "4"),  # still open: not a closed trade
    ])
    loaded = qp.agent_forward_trades(path, "cand-A")
    assert loaded["status"] == "AVAILABLE"
    # Two closing sells, two trades (the Tournament's count); the entry fee is shared pro rata.
    assert [(t["buy_fee"], t["sell_fee"]) for t in loaded["trades"]] == [("2.5", "3"), ("2.5", "2")]
    evidence = qp.agent_qualification_evidence(path, "cand-A")
    assert evidence["fee_samples"]["samples"][0]["total_fee"] == "5.5"
    # Virtual-wallet fees from the simulated schedule, never venue fee evidence.
    assert evidence["fee_samples"]["source"] == "SHADOW_SIMULATED_SCHEDULE"
    # Nothing in the store says which regime a trade lived in, or what price was intended.
    assert evidence["regime_coverage"]["reason"] == "REGIME_COVERAGE_UNKNOWN:no_regime_labels"
    assert evidence["slippage_samples"]["status"] == "UNAVAILABLE"
    assert evidence["incident_history"]["reason"] == "INCIDENT_HISTORY_UNKNOWN:no_store"


def test_agent_store_without_forward_trades_is_unavailable(tmp_path):
    assert qp.agent_forward_trades(tmp_path / "missing.db", "c")["reason"] == (
        "FORWARD_TRADES_UNKNOWN:agent_store_missing"
    )
    path = tmp_path / "ns.db"
    _agent_store(path, [("08", "1", "10"), ("10", "-1", "11")])
    assert qp.agent_forward_trades(path, "c")["reason"] == (
        "FORWARD_TRADES_UNKNOWN:no_closed_forward_trades"
    )


def test_the_agent_detail_view_carries_qualification_evidence(tmp_path):
    from indodax_lab.web.research_services import DurableAgentAdapter
    from tests.unit.lab.paper.test_tournament_qualification import (
        SHA_A,
        _agent_manifest,
        _make_factory,
    )

    factory = _make_factory(tmp_path / "agents")
    factory.register(_agent_manifest("agent_eth", candidate_id="cand_1", sha=SHA_A))
    detail = DurableAgentAdapter(factory).get("agent_eth")
    evidence = detail["qualification_evidence"]
    assert evidence["candidate_id"] == "cand_1"
    for section in ("fee_samples", "regime_coverage", "incident_history", "forward_window"):
        assert evidence[section]["status"] == "UNAVAILABLE"
    assert evidence["forward_trades_source"]["status"] == "UNAVAILABLE"


def test_agent_trades_on_catch_up_bars_are_counted_apart_like_the_tournament(tmp_path):
    """Review fix: one G3 count per page, the same rule as paper.agent_evidence."""
    from indodax_lab.paper.agent_evidence import forward_evidence

    path = tmp_path / "ns.db"
    _agent_store(path, [
        ("10", "1", "1"), ("11", "-1", "1"),  # live round trip: counted
        ("12", "1", "2"), ("13", "-1", "2"),  # exit filled on a catch-up bar: apart
        ("14", "2", "2"), ("15", "-1", "1"), ("16", "-1", "1"),  # two closing sells: two trades
    ], late_hours={"13"})
    loaded = qp.agent_forward_trades(path, "cand-A")
    assert [t["entry_ts"][11:13] for t in loaded["trades"]] == ["10", "14", "14"]
    assert loaded["catch_up_trades"] == 1
    tournament = forward_evidence(path, "1000")
    assert tournament["closed_trades_count"] == len(loaded["trades"])
    assert tournament["catch_up_trades"] == loaded["catch_up_trades"]
