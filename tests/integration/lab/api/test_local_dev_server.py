"""Local preview must never manufacture Production or qualification evidence."""

from fastapi.testclient import TestClient

from scripts.dev_server import create_local_dev_app


def test_preview_has_no_synthetic_production_authority() -> None:
    app = create_local_dev_app()
    with TestClient(app) as client:
        portfolio = client.get("/api/v1/production/portfolio")
        assert portfolio.status_code == 200
        data = portfolio.json()["data"]
        assert data["balance_authority"] == "UNAVAILABLE"
        assert data["balances"] == []
        assert data["quote_available"] is None
        overview = client.get("/api/v1/production/overview").json()["data"]
        assert overview["mode"] is None


def test_preview_is_read_only_and_does_not_seed_research() -> None:
    app = create_local_dev_app()
    with TestClient(app) as client:
        assert client.post("/api/v1/production/commands/kill-switch", json={}).status_code == 404
        assert client.get("/research/tournament").status_code == 404
