"""Compare evidence: per-experiment gross performance + realized-equity curve, or why not."""

from indodax_lab.web.research_api import compare_evidence


def _report(trades, start="2025-01-01T00:00:00+00:00", end="2025-01-05T00:00:00+00:00"):
    return {
        "closed_trades": trades,
        "window_start": start,
        "window_end": end,
    }


def _trade(pnl, day):
    return {
        "realized_pnl": pnl, "qty": "1", "buy_price": "1000", "sell_price": "1100",
        "closed_at": f"2025-01-{day:02d}T12:00:00+00:00",
    }


def test_compare_evidence_reports_gross_metrics_and_a_curve() -> None:
    evidence = compare_evidence(
        "exp_a", "1000", lambda eid: _report([_trade("100", 2), _trade("-40", 4)])
    )
    assert evidence["performance"]["basis"] == "GROSS"
    assert evidence["performance"]["gross_pnl"]["value"] == "60"
    assert evidence["performance"]["sharpe"]["status"] == "UNAVAILABLE"
    curve = evidence["equity_curve"]
    assert curve["status"] == "AVAILABLE"
    assert [p["at"] for p in curve["points"]] == [
        "2025-01-01", "2025-01-02", "2025-01-03", "2025-01-04", "2025-01-05",
    ]
    assert [p["equity"] for p in curve["points"]] == ["1000", "1100", "1100", "1060", "1060"]
    assert "gross" in curve["reason"].lower()


def test_compare_evidence_labels_sharpe_gross_and_keeps_the_gate() -> None:
    evidence = compare_evidence(
        "exp_a", "1000", lambda eid: _report([_trade("100", 2)], end="2025-01-10T00:00:00+00:00")
    )
    sharpe = evidence["performance"]["sharpe"]
    assert sharpe["status"] == "UNAVAILABLE" and "30" in sharpe["reason"]


def test_compare_evidence_is_unavailable_never_raised_when_the_report_cannot_be_read() -> None:
    def boom(eid):
        raise KeyError(eid)

    evidence = compare_evidence("missing", "1000", boom)
    assert evidence["performance"]["status"] == "UNAVAILABLE"
    assert evidence["equity_curve"]["status"] == "UNAVAILABLE"
    assert evidence["equity_curve"]["points"] == []


def test_compare_evidence_is_unavailable_when_a_trade_has_no_close_time() -> None:
    report = _report(
        [{"realized_pnl": "10", "closed_at": None}],
    )
    evidence = compare_evidence("exp_a", "1000", lambda eid: report)
    assert evidence["performance"]["status"] == "UNAVAILABLE"
    assert evidence["equity_curve"] == {
        "status": "UNAVAILABLE",
        "reason": "EXPERIMENT_REPORT_UNREADABLE",
        "points": [],
    }


def test_compare_evidence_is_unavailable_when_the_window_is_unknown() -> None:
    report = _report([_trade("100", 2)], start=None, end=None)
    evidence = compare_evidence("exp_a", "1000", lambda eid: report)
    assert evidence["performance"]["status"] == "UNAVAILABLE"
    assert evidence["equity_curve"]["points"] == []
