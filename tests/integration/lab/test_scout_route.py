"""The console serves the scout's newest report, and says so plainly before the first run."""

from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path

from fastapi.testclient import TestClient

from indodax_lab.universe.scout import write_report
from scripts.dev_research_server import create_local_research_app
from scripts.seed_local_research import seed_research_workspace


def test_the_console_serves_the_newest_scout_report(tmp_path: Path) -> None:
    root = tmp_path / "research"
    seed_research_workspace(root)
    app = create_local_research_app(root, enable_experiments=True, enable_lifecycle=True)
    with TestClient(app) as client:
        assert client.get("/research/scout").json() == {
            "status": "UNAVAILABLE", "reason": "SCOUT_NOT_RUN_YET"}
        as_of = datetime(2026, 12, 9, tzinfo=UTC).isoformat()
        report = {"policy_version": "scout_v1", "as_of": as_of,
                  "universe": {"pairs_listed": 0, "evaluated": 0, "excluded": {}}, "prospects": []}
        write_report(root / "scout", report)
        served = client.get("/research/scout").json()
    assert served["status"] == "AVAILABLE"
    assert served["data"]["policy_version"] == "scout_v1" and served["data"]["runs"] == 1
