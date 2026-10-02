"""The console shows the identity the backend resolved; it never invents profile fields."""

from __future__ import annotations

from pathlib import Path

from adoption_support import OPERATOR, VIEWER, FakeVenue
from fastapi.testclient import TestClient

from indodax_lab.api.app import create_app
from indodax_lab.api.auth import ActorClass, Principal
from indodax_lab.api.capabilities import Capability

SESSION = "/api/v1/production/session"


def client(tmp_path: Path, principal: Principal | None) -> TestClient:
    app = create_app(
        production_namespace="production_main",
        production_state_root=tmp_path,
        venue_account_source=FakeVenue(),
    )
    if principal is not None:
        app.state.principal_resolver = lambda request: principal
    return TestClient(app)


def test_session_reports_the_resolved_identity_and_sorted_capabilities(tmp_path: Path) -> None:
    body = client(tmp_path, OPERATOR).get(SESSION).json()

    assert body["status"] == "AVAILABLE"
    data = body["data"]
    assert data["subject"] == "operator-1"
    assert data["actor_class"] == "operator"
    assert data["capabilities"] == ["production.control", "production.read"]
    assert data["evidence"]["source"] == "production.identity"


def test_session_for_a_read_only_viewer_lists_only_read(tmp_path: Path) -> None:
    data = client(tmp_path, VIEWER).get(SESSION).json()["data"]

    assert data["capabilities"] == ["production.read"]


def test_session_exposes_nothing_beyond_identity_and_capabilities(tmp_path: Path) -> None:
    data = client(tmp_path, OPERATOR).get(SESSION).json()["data"]

    assert set(data) == {"evidence", "subject", "actor_class", "capabilities"}


def test_session_requires_production_read(tmp_path: Path) -> None:
    assert client(tmp_path, None).get(SESSION).status_code == 403
    research = Principal(
        subject="r",
        actor_class=ActorClass.RESEARCH,
        capabilities=frozenset({Capability.PRODUCTION_READ}),
    )
    assert client(tmp_path, research).get(SESSION).status_code == 403
