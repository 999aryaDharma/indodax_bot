"""Allocation proposal defaults must come from an authority or be explicitly unavailable."""

from __future__ import annotations

from decimal import Decimal
from pathlib import Path

from adoption_support import OPERATOR, FakeVenue
from fastapi.testclient import TestClient

from indodax_lab.api.app import create_app
from indodax_lab.portfolio.allocation import AllocationPolicy, AllocationStore

PROPOSE = "/api/v1/production/commands/allocation/propose"


def _client(tmp_path: Path, allocation_store: AllocationStore | None = None) -> TestClient:
    app = create_app(
        production_namespace="production_main",
        production_state_root=tmp_path,
        venue_account_source=FakeVenue(),
        enable_commands=True,
        allocation_store=allocation_store,
    )
    app.state.principal_resolver = lambda request: OPERATOR
    return TestClient(app)


def _propose(client: TestClient) -> dict:
    response = client.post(
        PROPOSE,
        json={
            "request_id": "req-alloc",
            "reason": "defaults check",
            "expected_revision": 1,
            "purpose": "ALLOCATION_UPDATE",
            "policy_draft": {},
        },
    )
    assert response.status_code == 200, response.text
    return response.json()["data"]["defaults"]


def test_defaults_never_fabricate_equity_derived_values(tmp_path: Path) -> None:
    defaults = _propose(_client(tmp_path))

    assert defaults["adjusted_peak_equity"] is None
    assert defaults["active_floor"] is None
    assert defaults["distance_to_floor"] is None
    assert defaults["valuation_authority"] == "UNAVAILABLE"


def test_allowance_without_a_period_is_the_labelled_product_default(tmp_path: Path) -> None:
    defaults = _propose(_client(tmp_path))

    assert defaults["absolute_drawdown_allowance"] == "100000"
    assert defaults["absolute_drawdown_allowance_source"] == "PRODUCT_DEFAULT"


def test_allowance_comes_from_the_active_risk_period_when_one_exists(tmp_path: Path) -> None:
    store = AllocationStore(tmp_path / "alloc.db")
    store.activate_policy(
        AllocationPolicy(
            policy_id="policy-01",
            version="1",
            is_qualified=True,
            cash_flow_rule_reviewed=True,
            capital_ceiling=Decimal("1145000"),
        ),
        actor="operator-1",
        reason="Qualified sandbox policy",
        request_id="policy-init",
    )
    store.create_risk_period(
        initial_equity=Decimal("1250000"),
        policy_id="policy-01",
        release_ref=None,
        predecessor_period_id=None,
        actor="operator-1",
        reason="Init",
        request_id="req-init-period",
        revision=1,
        allowance=Decimal("150000"),
    )
    defaults = _propose(_client(tmp_path, store))

    assert defaults["absolute_drawdown_allowance"] == "150000"
    assert defaults["absolute_drawdown_allowance_source"] == "ACTIVE_RISK_PERIOD"
    assert defaults["adjusted_peak_equity"] is None
