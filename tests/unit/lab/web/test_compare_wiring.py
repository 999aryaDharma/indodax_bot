"""Compare read path: reproducibility checks plus per-experiment gross evidence, or why not."""

from types import SimpleNamespace

from indodax_lab.evaluation.experiment_service import ComparisonReport
from indodax_lab.web.research_services import DurableExperimentAdapter


def _report(trades, start="2025-01-01T00:00:00+00:00", end="2025-01-05T00:00:00+00:00"):
    return {"closed_trades": trades, "window_start": start, "window_end": end}


def _trade(pnl, day):
    return {
        "realized_pnl": pnl,
        "closed_at": f"2025-01-{day:02d}T12:00:00+00:00",
    }


class _Record:
    def __init__(self, experiment_id: str, capital: str = "1000") -> None:
        self.experiment_id = experiment_id
        self.manifest = SimpleNamespace(capital=capital)

    def model_dump(self, mode: str = "json") -> dict:
        return {"experiment_id": self.experiment_id, "status": "SUCCESS"}


class _Service:
    def __init__(self, reports: dict) -> None:
        self.reports = reports

    def compare(self, experiment_ids: list) -> ComparisonReport:
        return ComparisonReport(
            experiment_ids=tuple(experiment_ids),
            digests=tuple("d" * 64 for _ in experiment_ids),
            equal=True,
            assumptions=(),
            reasons=(),
        )

    def get(self, experiment_id: str) -> _Record:
        if experiment_id not in self.reports:
            raise KeyError(experiment_id)
        return _Record(experiment_id)

    def trade_report(self, experiment_id: str) -> dict:
        report = self.reports[experiment_id]
        if isinstance(report, Exception):
            raise report
        return report


def test_compare_attaches_gross_evidence_and_never_fails_a_bad_report() -> None:
    service = _Service(
        {
            "exp_a": _report([_trade("100", 2), _trade("-40", 4)]),
            "exp_b": ValueError("RESULT_NOT_TERMINAL"),
        }
    )
    compared = DurableExperimentAdapter(service=service).compare(["exp_a", "exp_b"])  # type: ignore[arg-type]
    assert compared["equal"] is True
    good = compared["evidence"]["exp_a"]
    assert good["performance"]["gross_pnl"]["value"] == "60"
    assert good["performance"]["gross_pnl"]["status"] == "AVAILABLE"
    assert [p["equity"] for p in good["equity_curve"]["points"]] == [
        "1000",
        "1100",
        "1100",
        "1060",
        "1060",
    ]
    bad = compared["evidence"]["exp_b"]
    assert bad["performance"]["status"] == "UNAVAILABLE"
    assert bad["equity_curve"]["points"] == []


def test_compare_evidence_is_unavailable_when_the_experiment_cannot_be_read() -> None:
    adapter = DurableExperimentAdapter(service=_Service({}))  # type: ignore[arg-type]
    evidence = adapter.compare_evidence(["ghost"])
    assert evidence["ghost"]["performance"] == {
        "status": "UNAVAILABLE",
        "reason": "EXPERIMENT_NOT_READABLE",
    }
    assert evidence["ghost"]["equity_curve"]["points"] == []
