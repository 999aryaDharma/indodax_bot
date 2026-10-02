"""Production composition root: read-only, Tailscale-gated, no invented authorities."""

from __future__ import annotations

from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from indodax_lab.api.production_runtime import ProductionRuntimeConfig, build_production_app
from indodax_lab.execution.indodax_readonly import VenueAccountSnapshot, VenueBalance
from indodax_lab.execution.state_store import ExecutionStateStore

BASE = "/api/v1/production"
OPERATOR = {"Tailscale-User-Login": "operator@example.com"}
LOOPBACK = ("127.0.0.1", 50000)


class ReadOnlyFake:
    def __init__(self) -> None:
        self.calls: list[str] = []

    def get_account_snapshot(self) -> VenueAccountSnapshot:
        self.calls.append("get_account_snapshot")
        return VenueAccountSnapshot(
            server_time=datetime.now(UTC),
            balances={"idr": VenueBalance("idr", Decimal("250000"), Decimal("0"))},
        )

    def get_open_orders(self, pair: str):
        self.calls.append("get_open_orders")
        return ()

    def get_trade_fills(self, pair: str, **kwargs):
        self.calls.append("get_trade_fills")
        return ()


def _config(root: Path) -> ProductionRuntimeConfig:
    return ProductionRuntimeConfig(
        namespace="production",
        state_root=root,
        allowed_logins=("operator@example.com",),
    )


def _peer(app, host_port: tuple[str, int]):
    """Present the ASGI app with a chosen TCP peer, as a reverse proxy on the host would."""

    async def wrapped(scope, receive, send):
        if scope["type"] == "http":
            scope = {**scope, "client": host_port}
        await app(scope, receive, send)

    return wrapped


def _api(root: Path, fake: ReadOnlyFake | None = None) -> TestClient:
    app = build_production_app(_config(root), fake or ReadOnlyFake())
    return TestClient(_peer(app, LOOPBACK))


def test_config_requires_state_root_and_an_allow_list(tmp_path: Path) -> None:
    with pytest.raises(ValueError, match="PRODUCTION_STATE_ROOT_REQUIRED"):
        ProductionRuntimeConfig.from_env({"INDODAX_ALLOWED_LOGINS": "a@b.c"})
    with pytest.raises(ValueError, match="ALLOWED_LOGINS_REQUIRED"):
        ProductionRuntimeConfig.from_env({"INDODAX_PRODUCTION_STATE_ROOT": str(tmp_path)})
    config = ProductionRuntimeConfig.from_env(
        {
            "INDODAX_PRODUCTION_STATE_ROOT": str(tmp_path),
            "INDODAX_ALLOWED_LOGINS": " Operator@Example.com , ,other@example.com",
        }
    )
    assert config.namespace == "production"
    assert config.allowed_logins == ("Operator@Example.com", "other@example.com")


def test_config_refuses_non_production_namespaces(tmp_path: Path) -> None:
    config = ProductionRuntimeConfig(
        namespace="shadow-1", state_root=tmp_path, allowed_logins=("a@b.c",)
    )
    with pytest.raises(ValueError, match="PRODUCTION_NAMESPACE_REQUIRED"):
        build_production_app(config, ReadOnlyFake())


def test_reads_need_an_allow_listed_tailscale_login(tmp_path: Path) -> None:
    with _api(tmp_path) as api:
        assert api.get(f"{BASE}/overview").status_code in {401, 403}
        stranger = {"Tailscale-User-Login": "stranger@x.io"}
        assert api.get(f"{BASE}/overview", headers=stranger).status_code in {401, 403}
        assert api.get(f"{BASE}/overview", headers=OPERATOR).status_code == 200


def test_headers_from_a_non_loopback_peer_are_not_trusted(tmp_path: Path) -> None:
    app = build_production_app(_config(tmp_path), ReadOnlyFake())
    with TestClient(_peer(app, ("203.0.113.9", 4000))) as api:
        assert api.get(f"{BASE}/overview", headers=OPERATOR).status_code in {401, 403}


def test_commands_are_not_mounted_and_the_console_is_read_only(tmp_path: Path) -> None:
    with _api(tmp_path) as api:
        denied = api.post(
            f"{BASE}/commands/kill-switch",
            headers=OPERATOR,
            json={"request_id": "r", "reason": "x" * 12, "expected_revision": 1},
        )
        assert denied.status_code in {404, 405}
        state = api.get(f"{BASE}/command-state", headers=OPERATOR).json()["data"]
        assert state["can_control"] is False
        assert state["command_scope"] is None


def test_balances_are_read_from_the_view_only_venue_account(tmp_path: Path) -> None:
    fake = ReadOnlyFake()
    with _api(tmp_path, fake) as api:
        body = api.get(f"{BASE}/portfolio", headers=OPERATOR).json()["data"]
    assert body["quote_available"] == "250000"
    assert set(fake.calls) <= {"get_account_snapshot", "get_open_orders", "get_trade_fills"}


def test_starting_never_creates_or_writes_production_state(tmp_path: Path) -> None:
    with _api(tmp_path) as api:
        for path in ("overview", "orders/page", "positions", "risk", "fills/page", "audit"):
            api.get(f"{BASE}/{path}", headers=OPERATOR)
    assert list(tmp_path.iterdir()) == []


def test_unwired_authorities_stay_unavailable_not_invented(tmp_path: Path) -> None:
    with _api(tmp_path) as api:
        for path in ("orders/page", "positions", "risk", "reconciliation", "release", "audit"):
            data = api.get(f"{BASE}/{path}", headers=OPERATOR).json()["data"]
            assert data["evidence"]["status"] == "UNAVAILABLE", path


def test_an_existing_execution_store_is_read_without_being_modified(tmp_path: Path) -> None:
    db = tmp_path / "execution_state.sqlite3"
    ExecutionStateStore(db, namespace="production")
    before = db.stat().st_mtime_ns
    with _api(tmp_path) as api:
        body = api.get(f"{BASE}/orders/page", headers=OPERATOR).json()["data"]
    assert body["evidence"]["status"] in {"AVAILABLE", "PARTIAL"}, body["evidence"]
    assert db.stat().st_mtime_ns == before


def test_venue_health_reflects_the_requests_the_runtime_really_made(tmp_path: Path) -> None:
    with _api(tmp_path) as api:
        api.get(f"{BASE}/portfolio", headers=OPERATOR)
        data = api.get(f"{BASE}/venue-health", headers=OPERATOR).json()["data"]
    assert data["requests_total"] >= 1
    assert data["permission_scope"] == "UNAVAILABLE"


# ---- review fixes: the read-only API must not write Production state or invent a mode ---------


def _digest(path: Path) -> str:
    import hashlib

    return hashlib.sha256(path.read_bytes()).hexdigest()


def _live_journal(path: Path) -> None:
    """A journal as a running Production writes it: requested SHADOW, effective not RECOVERY."""
    from indodax_lab.control.mode import DurableModeStore, ExecutionMode

    store = DurableModeStore(path, initial_mode=ExecutionMode.SHADOW)
    store.transition_to(ExecutionMode.MANUAL_APPROVAL, reason="operator", operator="owner")


def test_reading_never_modifies_the_execution_db_or_the_mode_journal(tmp_path: Path) -> None:
    db, journal = tmp_path / "execution_state.sqlite3", tmp_path / "mode.json"
    ExecutionStateStore(db, namespace="production")
    _live_journal(journal)
    before = (_digest(db), _digest(journal))

    with _api(tmp_path) as api:
        for path in ("overview", "mode", "orders/page", "positions", "risk"):
            assert api.get(f"{BASE}/{path}", headers=OPERATOR).status_code == 200

    assert (_digest(db), _digest(journal)) == before


def test_a_mistyped_namespace_fails_closed_without_inserting_into_the_live_db(
    tmp_path: Path,
) -> None:
    db = tmp_path / "execution_state.sqlite3"
    ExecutionStateStore(db, namespace="production_main")
    before = _digest(db)

    with _api(tmp_path) as api:  # config namespace is "production", the DB's is production_main
        data = api.get(f"{BASE}/orders/page", headers=OPERATOR).json()["data"]

    assert data["evidence"]["status"] == "UNAVAILABLE"
    assert _digest(db) == before


def test_mode_reports_what_is_persisted_and_never_a_synthesized_effective_mode(
    tmp_path: Path,
) -> None:
    _live_journal(tmp_path / "mode.json")
    with _api(tmp_path) as api:
        data = api.get(f"{BASE}/mode", headers=OPERATOR).json()["data"]
    assert data["evidence"]["status"] == "AVAILABLE"
    assert data["requested_mode"] == "MANUAL_APPROVAL"
    assert data["effective_mode"] is None


def test_the_kill_switch_is_only_reported_when_its_sentinel_makes_it_knowable(
    tmp_path: Path,
) -> None:
    ExecutionStateStore(tmp_path / "execution_state.sqlite3", namespace="production")
    with _api(tmp_path) as api:
        absent = api.get(f"{BASE}/risk", headers=OPERATOR).json()["data"]
    assert absent["evidence"]["status"] == "UNAVAILABLE"  # no sentinel: cannot claim "not tripped"

    (tmp_path / "kill_switch.sentinel").write_text("HALTED:test", encoding="utf-8")
    with _api(tmp_path) as api:
        tripped = api.get(f"{BASE}/risk", headers=OPERATOR).json()["data"]
    assert tripped["kill_switch_active"] is True


def test_a_read_only_mode_store_refuses_every_write() -> None:
    from indodax_lab.control.mode import DurableModeStore, ExecutionMode

    store = DurableModeStore(None, read_only=True)
    with pytest.raises(RuntimeError, match="MODE_STORE_READ_ONLY"):
        store.transition_to(ExecutionMode.SHADOW)


def test_no_sandbox_or_command_route_exists_in_the_production_composition(tmp_path: Path) -> None:
    app = build_production_app(_config(tmp_path), ReadOnlyFake())
    paths = [getattr(route, "path", "") for route in app.routes]
    assert not any("/sandbox" in path or "/commands" in path for path in paths)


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
