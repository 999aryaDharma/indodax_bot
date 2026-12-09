"""Backtests carry gross metrics computed from closed trades, never invented ones."""

from __future__ import annotations

from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from scripts.dev_research_server import create_local_research_app
from scripts.seed_local_research import seed_research_workspace


@pytest.fixture()
def client(tmp_path: Path):
    root = tmp_path / "research"
    seed_research_workspace(root)
    app = create_local_research_app(root, enable_experiments=True, enable_lifecycle=True)
    with TestClient(app) as test_client:
        yield test_client


def test_every_backtest_states_its_basis_and_marks_fees_unavailable(client: TestClient) -> None:
    items = client.get("/research/backtests").json()["data"]["items"]
    assert items, "the seeded workspace has a finished experiment"
    for item in items:
        performance = item["performance"]
        assert performance["basis"] == "GROSS"
        assert performance["fees"]["status"] == "UNAVAILABLE"
        assert performance["sharpe"]["status"] == "UNAVAILABLE"
        assert "closed_trades" in performance


def test_a_single_backtest_has_the_same_metrics(client: TestClient) -> None:
    first = client.get("/research/backtests").json()["data"]["items"][0]
    detail = client.get(f"/research/backtests/{first['id']}").json()["data"]
    assert detail["performance"] == first["performance"]
    assert detail["window"] == first["window"]


def test_a_backtest_report_shows_its_price_path_and_every_closed_trade(
    client: TestClient,
) -> None:
    first = client.get("/research/backtests").json()["data"]["items"][0]
    body = client.get(f"/research/backtests/{first['id']}/report").json()
    assert body["status"] == "AVAILABLE"
    report = body["data"]
    assert len(report["trades"]) == first["performance"]["closed_trades"]
    has_fees = report["fees"]["status"] == "ESTIMATED"
    assert has_fees or report["fees"]["reason"]
    assert all((trade["net_pnl"] is not None) == has_fees for trade in report["trades"])
    assert report["exit_reason"]["status"] == "UNAVAILABLE"
    for pair in report["pairs"]:
        prices = pair["prices"]
        assert prices["status"] == "AVAILABLE", prices
        assert 0 < len(prices["points"]) <= 1200
    # Built once: a second read is the cached object, equal.
    assert client.get(f"/research/backtests/{first['id']}/report").json() == body
    assert client.get("/research/backtests/missing/report").status_code == 404
