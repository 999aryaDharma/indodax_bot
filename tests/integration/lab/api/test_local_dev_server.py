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


def test_preview_with_readonly_credentials_reads_account(monkeypatch) -> None:
    from datetime import UTC, datetime
    from decimal import Decimal

    from indodax_lab.execution.indodax_readonly import (
        IndodaxReadOnlyClient,
        VenueAccountSnapshot,
        VenueBalance,
    )

    mock_snapshot = VenueAccountSnapshot(
        server_time=datetime.now(UTC),
        balances={
            "idr": VenueBalance(currency="idr", available=Decimal("5000000"), hold=Decimal("0")),
            "btc": VenueBalance(currency="btc", available=Decimal("0.15"), hold=Decimal("0.05")),
        },
    )
    monkeypatch.setattr(IndodaxReadOnlyClient, "get_account_snapshot", lambda self: mock_snapshot)

    app = create_local_dev_app(api_key="test_api_key", secret_key="test_secret_key")
    with TestClient(app) as client:
        portfolio = client.get("/api/v1/production/portfolio")
        assert portfolio.status_code == 200
        data = portfolio.json()["data"]
        assert data["balance_authority"] == "AVAILABLE"
        assert len(data["balances"]) == 2
        assert data["quote_available"] == "5000000"
        assert data["quote_currency"] == "idr"
        # Verify read-only boundary is maintained: no mutations allowed
        assert client.post("/api/v1/production/commands/kill-switch", json={}).status_code == 404


def test_preview_with_env_credentials(monkeypatch) -> None:
    from datetime import UTC, datetime
    from decimal import Decimal

    from indodax_lab.execution.indodax_readonly import (
        IndodaxReadOnlyClient,
        VenueAccountSnapshot,
        VenueBalance,
    )

    mock_snapshot = VenueAccountSnapshot(
        server_time=datetime.now(UTC),
        balances={
            "idr": VenueBalance(currency="idr", available=Decimal("1230000"), hold=Decimal("0")),
        },
    )
    monkeypatch.setattr(IndodaxReadOnlyClient, "get_account_snapshot", lambda self: mock_snapshot)
    monkeypatch.setenv("INDODAX_VIEW_API_KEY", "env_key")
    monkeypatch.setenv("INDODAX_VIEW_SECRET_KEY", "env_secret")

    app = create_local_dev_app()
    with TestClient(app) as client:
        portfolio = client.get("/api/v1/production/portfolio")
        assert portfolio.status_code == 200
        data = portfolio.json()["data"]
        assert data["balance_authority"] == "AVAILABLE"
        assert data["quote_available"] == "1230000"

