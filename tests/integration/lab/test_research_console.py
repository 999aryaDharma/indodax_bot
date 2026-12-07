"""The homelab L2 console backend serves Research reads and refuses every write."""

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


def test_console_is_read_only(tmp_path: Path) -> None:
    with TestClient(_module().build_app(tmp_path)) as client:
        for method in ("POST", "PUT", "PATCH", "DELETE"):
            response = client.request(method, "/research/experiments")
            assert response.status_code == 405, method
            assert response.json() == {"detail": "READ_ONLY_CONSOLE"}
        assert client.get("/research/agents").status_code == 200
