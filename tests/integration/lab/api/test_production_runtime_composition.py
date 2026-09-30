from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient
from starlette.datastructures import Headers
from starlette.requests import Request

from indodax_lab.api.contracts.production import (
    AuditView,
    FillsView,
    ReconciliationView,
    ReleaseView,
    ResourceEvidence,
)
from indodax_lab.execution.indodax_readonly import VenueAccountSnapshot, VenueBalance
from indodax_lab.runtimes.production.control_plane import (
    create_production_app_from_env,
    main,
)


class FakeReadOnlyClient:
    def __init__(self, api_key: str, secret_key: str) -> None:
        self.api_key = api_key
        self.secret_key = secret_key

    def get_account_snapshot(self) -> VenueAccountSnapshot:
        if hasattr(self, "venue_calls"):
            self.venue_calls.append(True)
        return VenueAccountSnapshot(
            server_time=datetime(2026, 9, 24, tzinfo=UTC),
            balances={"idr": VenueBalance("idr", Decimal("10"), Decimal("0"))},
        )


def _environment(**overrides: str) -> dict[str, str]:
    values = {
        "INDODAX_VIEW_API_KEY": "test-api-key",
        "INDODAX_VIEW_SECRET_KEY": "test-secret-key",
        "PRODUCTION_NAMESPACE": "production",
        "PRODUCTION_STATE_ROOT": str(Path.cwd() / "fake-production-state"),
        "PRODUCTION_OPERATOR_ALLOWLIST": "arya@example.com",
    }
    values.update(overrides)
    return values


def test_api_07_2_composes_only_view_client_from_explicit_production_configuration() -> None:
    app = create_production_app_from_env(_environment(), client_factory=FakeReadOnlyClient)

    service = app.state.resolve_production_service()
    snapshot = service.venue_account_source.get_account_snapshot()
    request = SimpleNamespace(
        client=SimpleNamespace(host="127.0.0.1"),
        headers=Headers({"Tailscale-User-Login": "arya@example.com"}),
    )
    principal = app.state.principal_resolver(request)

    assert snapshot.balances["idr"].available == Decimal("10")
    assert service.production_namespace == "production"
    assert principal is not None
    assert principal.capabilities == {"production.read"}
    assert "test-api-key" not in repr(service.venue_account_source)
    assert "test-secret-key" not in repr(service.venue_account_source)

    resolver = app.state.principal_resolver
    app.state.principal_resolver = lambda request: resolver(
        Request({**request.scope, "client": ("127.0.0.1", 1234)})
    )
    response = TestClient(app).get(
        "/api/v1/production/portfolio",
        headers={"Tailscale-User-Login": "arya@example.com"},
    )
    assert response.status_code == 200
    assert "test-api-key" not in response.text
    assert "test-secret-key" not in response.text


@pytest.mark.parametrize(
    "override",
    [
        {"INDODAX_VIEW_API_KEY": ""},
        {"INDODAX_VIEW_SECRET_KEY": ""},
        {"PRODUCTION_NAMESPACE": "research_shadow"},
        {"PRODUCTION_NAMESPACE": "production_main"},
        {"PRODUCTION_OPERATOR_ALLOWLIST": ""},
    ],
)
def test_api_07_3_invalid_runtime_configuration_fails_before_venue_request(override) -> None:
    venue_calls: list[bool] = []

    def factory(api_key: str, secret_key: str):
        client = FakeReadOnlyClient(api_key, secret_key)
        client.venue_calls = venue_calls
        return client

    with pytest.raises(ValueError):
        create_production_app_from_env(_environment(**override), client_factory=factory)

    assert venue_calls == []


def test_api_07_4_asgi_entrypoint_binds_loopback_without_proxy_header_rewrite(monkeypatch) -> None:
    monkeypatch.setenv("INDODAX_VIEW_API_KEY", "test-api-key")
    monkeypatch.setenv("INDODAX_VIEW_SECRET_KEY", "test-secret-key")
    monkeypatch.setenv("PRODUCTION_NAMESPACE", "production")
    monkeypatch.setenv("PRODUCTION_STATE_ROOT", str(Path.cwd() / "fake-production-state"))
    monkeypatch.setenv("PRODUCTION_OPERATOR_ALLOWLIST", "arya@example.com")
    monkeypatch.setenv("PRODUCTION_API_PORT", "8123")
    called: dict[str, object] = {}
    monkeypatch.setattr("uvicorn.run", lambda app, **kwargs: called.update(app=app, **kwargs))

    main()

    assert called["host"] == "127.0.0.1"
    assert called["port"] == 8123
    assert called["proxy_headers"] is False


def test_dashboard_snapshot_reads_account_once_and_keeps_missing_authorities_unavailable() -> None:
    calls: list[bool] = []

    def factory(**kwargs):
        client = FakeReadOnlyClient(**kwargs)
        client.venue_calls = calls
        return client

    app = create_production_app_from_env(_environment(), client_factory=factory)
    app.state.resolve_production_service().clock = lambda: datetime(2026, 9, 24, tzinfo=UTC)
    resolver = app.state.principal_resolver
    app.state.principal_resolver = lambda request: resolver(
        Request({**request.scope, "client": ("127.0.0.1", 1234)})
    )
    response = TestClient(app).get(
        "/api/v1/production/snapshot",
        headers={"Tailscale-User-Login": "arya@example.com"},
    )
    assert response.status_code == 200
    assert calls == [True]
    data = response.json()["data"]
    assert data["portfolio"]["balance_authority"] == "AVAILABLE"
    assert data["portfolio"]["quote_available"] == "10"
    assert data["overview"]["mode"] is None
    for name in ("reconciliation", "release", "audit", "positions", "risk"):
        assert data[name]["evidence"]["status"] == "UNAVAILABLE"


def test_runtime_forwards_existing_owners_and_typed_readers_without_starting_writers():
    now = datetime(2026, 9, 24, tzinfo=UTC)
    calls = []
    owners = [SimpleNamespace(namespace="production") for _ in range(3)]

    def evidence(source):
        return ResourceEvidence(
            status="AVAILABLE",
            source=source,
            source_revision="rev-1",
            source_updated_at=now,
            freshness="FRESH",
        )

    def reader(view):
        def read():
            calls.append(view.evidence.source)
            return view

        return read

    app = create_production_app_from_env(
        _environment(),
        client_factory=FakeReadOnlyClient,
        mode_store=owners[0],
        execution_store=owners[1],
        risk_engine=owners[2],
        reconciliation_reader=reader(
            ReconciliationView(
                evidence=evidence("production.reconciliation"), healthy=True, mismatch_count=0
            )
        ),
        release_reader=reader(
            ReleaseView(
                evidence=evidence("production.release_registry"),
                status="AVAILABLE",
                release_id="r1",
                verified=True,
            )
        ),
        fills_reader=reader(
            FillsView(evidence=evidence("production.fill_history"), data=({"fill_id": "f1"},))
        ),
        audit_reader=reader(
            AuditView(evidence=evidence("production.audit"), last_event={"event_id": "a1"})
        ),
    )
    service = app.state.resolve_production_service()
    assert (service.mode_store, service.execution_store, service.risk_engine) == tuple(owners)
    assert calls == []
    service.clock = lambda: now
    resolver = app.state.principal_resolver
    app.state.principal_resolver = lambda request: resolver(
        Request({**request.scope, "client": ("127.0.0.1", 1234)})
    )
    client = TestClient(app)
    result = client.get(
        "/api/v1/production/snapshot", headers={"Tailscale-User-Login": "arya@example.com"}
    )
    assert result.status_code == 200
    data = result.json()["data"]
    assert data["reconciliation"]["healthy"] is True
    assert data["overview"]["release_id"] == "r1"
    assert data["fills"]["data"] == [{"fill_id": "f1"}]
    assert data["audit"]["last_event"] == {"event_id": "a1"}
    assert len(calls) == 4
    assert client.post("/api/v1/production/commands/kill-switch").status_code == 404


@pytest.mark.parametrize("name", ["mode_store", "execution_store", "risk_engine"])
def test_runtime_rejects_known_research_owner_before_constructing_client(name):
    def forbidden(**kwargs):
        raise AssertionError("must reject before constructing account client")

    with pytest.raises(ValueError, match="OPERATIONAL_OWNER_NAMESPACE_MISMATCH"):
        create_production_app_from_env(
            _environment(),
            client_factory=forbidden,
            **{name: SimpleNamespace(namespace="research")},
        )


@pytest.mark.parametrize("resource", ["fills", "audit"])
def test_corrupt_optional_payload_does_not_break_authenticated_snapshot(resource):
    now = datetime(2026, 9, 24, tzinfo=UTC)
    calls = []

    def factory(**kwargs):
        client = FakeReadOnlyClient(**kwargs)
        client.venue_calls = calls
        return client

    evidence = ResourceEvidence(
        status="AVAILABLE",
        source="production.fill_history" if resource == "fills" else "production.audit",
        source_revision="rev-1",
        source_updated_at=now,
        freshness="FRESH",
    )
    view = (
        FillsView(evidence=evidence, data=({"bad": object()},))
        if resource == "fills"
        else AuditView(evidence=evidence, last_event={"bad": object()})
    )
    execution = SimpleNamespace(
        namespace="production",
        db_path=Path(_environment()["PRODUCTION_STATE_ROOT"]) / "fake.db",
        restore=lambda: SimpleNamespace(
            namespace="production",
            revision=7,
            positions={},
            orders={
                "o1": {
                    "venue_order_id": None,
                    "pair": "btc_idr",
                    "side": "buy",
                    "desired_qty": Decimal("1"),
                    "filled_qty": Decimal("0"),
                    "state": "UNKNOWN",
                },
            },
        ),
    )
    app = create_production_app_from_env(
        _environment(),
        client_factory=factory,
        execution_store=execution,
        **{f"{resource}_reader": lambda: view},
    )
    service = app.state.resolve_production_service()
    service.clock = lambda: now
    resolver = app.state.principal_resolver
    app.state.principal_resolver = lambda request: resolver(
        Request({**request.scope, "client": ("127.0.0.1", 1234)})
    )
    response = TestClient(app).get(
        "/api/v1/production/snapshot", headers={"Tailscale-User-Login": "arya@example.com"}
    )
    assert response.status_code == 200
    result = response.json()["data"]
    assert result[resource]["evidence"]["status"] == "UNAVAILABLE"
    assert result[resource]["evidence"]["reason"] == "OPERATIONAL_AUTHORITY_UNAVAILABLE"
    assert result["portfolio"]["balance_authority"] == "AVAILABLE"
    assert result["portfolio"]["quote_available"] == "10"
    assert result["orders"]["data"][0]["state"] == "UNKNOWN"
    assert result["overview"]["unknown_orders_count"] == 1
    assert calls == [True]
