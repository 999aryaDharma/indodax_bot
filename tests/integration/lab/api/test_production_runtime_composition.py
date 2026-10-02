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
    for name in ("INDODAX_API_KEY", "INDODAX_SECRET_KEY"):
        monkeypatch.delenv(name, raising=False)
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


# ---- read-only observation of Production state (consolidated from the former duplicate root) ---

import hashlib  # noqa: E402

from indodax_lab.control.mode import DurableModeStore, ExecutionMode  # noqa: E402
from indodax_lab.execution.state_store import ExecutionStateStore  # noqa: E402

BASE = "/api/v1/production"
OPERATOR = {"Tailscale-User-Login": "arya@example.com"}


class ReadOnlyFake(FakeReadOnlyClient):
    def __init__(self, api_key: str = "k", secret_key: str = "s") -> None:
        super().__init__(api_key, secret_key)
        self.calls: list[str] = []

    def get_account_snapshot(self) -> VenueAccountSnapshot:
        self.calls.append("get_account_snapshot")
        return super().get_account_snapshot()

    def get_open_orders(self, pair: str):
        self.calls.append("get_open_orders")
        return ()

    def get_trade_fills(self, pair: str, **kwargs):
        self.calls.append("get_trade_fills")
        return ()


def _peer(app, host_port):
    async def wrapped(scope, receive, send):
        if scope["type"] == "http":
            scope = {**scope, "client": host_port}
        await app(scope, receive, send)

    return wrapped


def _served(root: Path, fake=None, peer=("127.0.0.1", 50000), **env):
    client = fake or ReadOnlyFake()
    app = create_production_app_from_env(
        _environment(PRODUCTION_STATE_ROOT=str(root), **env), client_factory=lambda **kw: client
    )
    return TestClient(_peer(app, peer)), app


def _digest(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _live_journal(path: Path) -> None:
    store = DurableModeStore(path, initial_mode=ExecutionMode.SHADOW)
    store.transition_to(ExecutionMode.MANUAL_APPROVAL, reason="operator", operator="owner")


def test_reads_need_an_allow_listed_login_from_a_loopback_peer(tmp_path: Path) -> None:
    api, _ = _served(tmp_path)
    with api:
        assert api.get(f"{BASE}/overview").status_code in {401, 403}
        stranger = {"Tailscale-User-Login": "stranger@x.io"}
        assert api.get(f"{BASE}/overview", headers=stranger).status_code in {401, 403}
        assert api.get(f"{BASE}/overview", headers=OPERATOR).status_code == 200
    remote, _ = _served(tmp_path, peer=("203.0.113.9", 4000))
    with remote:
        assert remote.get(f"{BASE}/overview", headers=OPERATOR).status_code in {401, 403}


def test_no_command_or_sandbox_route_exists_in_the_composition(tmp_path: Path) -> None:
    api, app = _served(tmp_path)
    paths = [getattr(route, "path", "") for route in app.routes]
    assert not any("/sandbox" in path or "/commands" in path for path in paths)
    with api:
        state = api.get(f"{BASE}/command-state", headers=OPERATOR).json()["data"]
    assert state["can_control"] is False


def test_nothing_under_src_imports_the_dev_scripts() -> None:
    root = Path(__file__).resolve().parents[4] / "src"
    offenders = [
        str(path)
        for path in root.rglob("*.py")
        if any(
            line.strip().startswith(("import scripts", "from scripts"))
            for line in path.read_text(encoding="utf-8").splitlines()
        )
    ]
    assert offenders == []


def test_serving_never_creates_production_state_and_unwired_sources_stay_unavailable(
    tmp_path: Path,
) -> None:
    api, _ = _served(tmp_path)
    with api:
        for path in ("overview", "orders/page", "positions", "risk", "fills/page", "audit"):
            api.get(f"{BASE}/{path}", headers=OPERATOR)
        for path in ("orders/page", "positions", "risk", "reconciliation", "release", "audit"):
            data = api.get(f"{BASE}/{path}", headers=OPERATOR).json()["data"]
            assert data["evidence"]["status"] == "UNAVAILABLE", path
    assert list(tmp_path.iterdir()) == []


def test_reading_never_modifies_the_execution_db_or_the_mode_journal(tmp_path: Path) -> None:
    db, journal = tmp_path / "execution_state.sqlite3", tmp_path / "mode.json"
    ExecutionStateStore(db, namespace="production")
    _live_journal(journal)
    before = (_digest(db), _digest(journal))

    api, _ = _served(tmp_path)
    with api:
        for path in ("overview", "mode", "orders/page", "positions", "risk"):
            assert api.get(f"{BASE}/{path}", headers=OPERATOR).status_code == 200
        orders = api.get(f"{BASE}/orders/page", headers=OPERATOR).json()["data"]
    assert orders["evidence"]["status"] in {"AVAILABLE", "PARTIAL"}
    assert (_digest(db), _digest(journal)) == before


def test_a_db_of_another_namespace_fails_closed_without_inserting(tmp_path: Path) -> None:
    db = tmp_path / "execution_state.sqlite3"
    ExecutionStateStore(db, namespace="production_main")
    before = _digest(db)
    api, _ = _served(tmp_path)
    with api:
        data = api.get(f"{BASE}/orders/page", headers=OPERATOR).json()["data"]
    assert data["evidence"]["status"] == "UNAVAILABLE"
    assert _digest(db) == before


def test_mode_reports_what_is_persisted_and_never_a_synthesized_effective_mode(
    tmp_path: Path,
) -> None:
    _live_journal(tmp_path / "mode.json")
    api, _ = _served(tmp_path)
    with api:
        data = api.get(f"{BASE}/mode", headers=OPERATOR).json()["data"]
    assert data["evidence"]["status"] == "AVAILABLE"
    assert data["requested_mode"] == "MANUAL_APPROVAL"
    assert data["effective_mode"] is None


def test_the_kill_switch_is_reported_only_when_its_sentinel_makes_it_knowable(
    tmp_path: Path,
) -> None:
    ExecutionStateStore(tmp_path / "execution_state.sqlite3", namespace="production")
    api, _ = _served(tmp_path)
    with api:
        absent = api.get(f"{BASE}/risk", headers=OPERATOR).json()["data"]
    assert absent["evidence"]["status"] == "UNAVAILABLE"
    (tmp_path / "kill_switch.sentinel").write_text("HALTED:test", encoding="utf-8")
    api, _ = _served(tmp_path)
    with api:
        tripped = api.get(f"{BASE}/risk", headers=OPERATOR).json()["data"]
    assert tripped["kill_switch_active"] is True


def test_a_read_only_mode_store_refuses_every_write() -> None:
    store = DurableModeStore(None, read_only=True)
    with pytest.raises(RuntimeError, match="MODE_STORE_READ_ONLY"):
        store.transition_to(ExecutionMode.SHADOW)


@pytest.mark.parametrize("name", ["INDODAX_API_KEY", "INDODAX_SECRET_KEY"])
def test_trading_credentials_in_the_environment_are_refused(tmp_path: Path, name: str) -> None:
    with pytest.raises(ValueError, match="TRADING_CREDENTIALS_PRESENT"):
        create_production_app_from_env(
            _environment(PRODUCTION_STATE_ROOT=str(tmp_path), **{name: "x" * 12}),
            client_factory=FakeReadOnlyClient,
        )


def test_venue_health_reflects_the_requests_the_composition_really_made(tmp_path: Path) -> None:
    fake = ReadOnlyFake()
    api, _ = _served(tmp_path, fake)
    with api:
        api.get(f"{BASE}/portfolio", headers=OPERATOR)
        data = api.get(f"{BASE}/venue-health", headers=OPERATOR).json()["data"]
    assert data["requests_total"] >= 1
    assert data["permission_scope"] == "UNAVAILABLE"
    assert set(fake.calls) <= {"get_account_snapshot", "get_open_orders", "get_trade_fills"}
