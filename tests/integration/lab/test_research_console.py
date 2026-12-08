"""The homelab console runs the Research Workbench; agent changes wait for the shadow feed."""

from __future__ import annotations

import importlib.util
from pathlib import Path

from fastapi.testclient import TestClient

SCRIPT = Path(__file__).resolve().parents[3] / "scripts" / "research_console.py"


def _module():
    spec = importlib.util.spec_from_file_location("research_console", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_console_takes_writes_but_queues_agent_changes(tmp_path: Path) -> None:
    with TestClient(_module().build_app(tmp_path)) as client:
        assert client.get("/research/agents").status_code == 200
        # A write reaches the Workbench (here refused as invalid, not as a read-only console).
        response = client.post("/research/experiments", json={})
        assert response.status_code != 405 and "READ_ONLY_CONSOLE" not in response.text
        # The console never writes the agent registry itself: nothing there to start.
        assert client.post("/research/agents/nobody/start").status_code == 404
    assert not (tmp_path / "agents" / "requests").exists()
