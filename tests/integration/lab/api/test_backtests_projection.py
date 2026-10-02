"""Backtests are a read-only projection of experiments that finished with a stored result."""

from __future__ import annotations

from typing import Any

from fastapi.testclient import TestClient

from indodax_lab.web.research_api import ResearchReadRepository, create_research_app


class FakeExperimentAdapter:
    def __init__(self, experiments: list[dict[str, Any]]) -> None:
        self.experiments = experiments

    def list(self, limit: int = 50, cursor: str | None = None):
        ordered = sorted(self.experiments, key=lambda item: item["id"])
        if cursor:
            ordered = [item for item in ordered if item["id"] > cursor]
        page = ordered[:limit]
        next_cursor = page[-1]["id"] if len(ordered) > limit else None
        return page, next_cursor, len(self.experiments)

    def get(self, experiment_id: str):
        return next((e for e in self.experiments if e["id"] == experiment_id), None)


def experiment(index: int, status: str, with_result: bool = True) -> dict[str, Any]:
    return {
        "id": f"exp_{index:02d}",
        "experiment_id": f"exp_{index:02d}",
        "manifest": {"name": f"run {index}", "pairs": ["btc_idr"], "capital": "500000"},
        "plan_digest": f"digest{index}",
        "status": status,
        "result": {"metrics": {"net_return": f"0.0{index}"}} if with_result else None,
    }


def client(experiments: list[dict[str, Any]] | None) -> TestClient:
    adapter = FakeExperimentAdapter(experiments) if experiments is not None else None
    app = create_research_app(ResearchReadRepository(), experiment_adapter=adapter)
    return TestClient(app)


def test_backtests_lists_only_successful_experiments_with_a_result() -> None:
    api = client(
        [
            experiment(1, "SUCCESS"),
            experiment(2, "VALIDATED", with_result=False),
            experiment(3, "FAILED", with_result=False),
            experiment(4, "SUCCESS"),
            experiment(5, "SUCCESS", with_result=False),
        ]
    )
    body = api.get("/research/backtests").json()

    assert body["status"] == "AVAILABLE"
    data = body["data"]
    assert data["collection"] == "backtests"
    assert [item["id"] for item in data["items"]] == ["exp_01", "exp_04"]
    assert data["total_count"] == 2
    first = data["items"][0]
    assert first["experiment_id"] == "exp_01"
    assert first["name"] == "run 1"
    assert first["status"] == "SUCCESS"
    assert first["result"]["metrics"]["net_return"] == "0.01"


def test_backtests_pagination_is_applied_after_filtering() -> None:
    experiments = [
        experiment(i, "SUCCESS" if i % 2 else "VALIDATED", i % 2 == 1) for i in range(1, 8)
    ]
    api = client(experiments)

    first = api.get("/research/backtests?limit=2").json()["data"]
    assert [item["id"] for item in first["items"]] == ["exp_01", "exp_03"]
    assert first["next_cursor"] == "exp_03"

    second = api.get(f"/research/backtests?limit=2&cursor={first['next_cursor']}").json()["data"]
    assert [item["id"] for item in second["items"]] == ["exp_05", "exp_07"]
    assert second["next_cursor"] is None


def test_backtest_detail_is_the_finished_experiment_and_rejects_unfinished_ones() -> None:
    api = client([experiment(1, "SUCCESS"), experiment(2, "VALIDATED", with_result=False)])

    ok = api.get("/research/backtests/exp_01").json()
    assert ok["status"] == "AVAILABLE"
    assert ok["data"]["experiment_id"] == "exp_01"

    assert api.get("/research/backtests/exp_02").status_code == 404
    assert api.get("/research/backtests/missing").status_code == 404


def test_backtests_are_unavailable_without_an_experiment_source() -> None:
    api = client(None)

    response = api.get("/research/backtests")
    assert response.status_code == 503
    assert response.json()["detail"] == "RESEARCH_SOURCE_UNAVAILABLE"
    assert api.get("/research/backtests/exp_01").status_code == 503
