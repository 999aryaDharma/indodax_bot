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
