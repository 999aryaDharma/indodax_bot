"""The catalog states what exists versus what the governed registries hold, without loading it."""

from __future__ import annotations

from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from scripts.dev_research_server import create_local_research_app
from scripts.seed_local_research import seed_research_workspace


@pytest.fixture()
def catalog(tmp_path: Path) -> dict:
    root = tmp_path / "research"
    seed_research_workspace(root)
    app = create_local_research_app(root, enable_experiments=True, enable_lifecycle=True)
    with TestClient(app) as client:
        return client.get("/research/catalog").json()["data"]


def test_seeded_strategies_are_registered_and_the_rest_say_why_not(catalog: dict) -> None:
    by_id = {row["strategy_id"]: row for row in catalog["strategies"]}
    assert by_id["C07"]["state"] == "REGISTERED"
    assert by_id["C02"]["state"] == "REGISTERED"
    assert by_id["C01"]["state"] == "EXECUTABLE_NOT_REGISTERED"  # runnable, not published in the seeded root
    assert by_id["S08"]["state"] == "CATALOG_ONLY"
    assert "order book" in by_id["S08"]["reason"]
    assert by_id["C04"]["state"] == "CATALOG_ONLY" and by_id["C04"]["reason"]


def test_trained_artifacts_are_listed_with_hashes_and_never_claimed_registered(catalog: dict) -> None:
    models = catalog["models"]
    assert models, "models/artifacts holds exported artifacts"
    # The seeded root registers no model, so nothing may be claimed registered or runnable, and
    # every row carries the exact reason it is not (ADR-015 states).
    assert all(row["state"] in {"CONVERTIBLE_NOT_REGISTERED", "NOT_CONVERTED"} for row in models)
    with_weights = [row for row in models if row["files"]]
    assert with_weights
    assert all(len(f["sha256"]) == 64 for row in with_weights for f in row["files"])
    assert all(row["reason"] for row in models)
