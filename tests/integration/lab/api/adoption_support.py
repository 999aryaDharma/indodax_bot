"""Shared fakes for adoption command/read tests: fake venue, temp SQLite, no network or keys."""

from __future__ import annotations

from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path
from typing import Any

from fastapi.testclient import TestClient

from indodax_lab.api.app import create_app
from indodax_lab.api.auth import ActorClass, Principal
from indodax_lab.api.capabilities import Capability
from indodax_lab.api.contracts.production import ReleaseView, ResourceEvidence
from indodax_lab.execution.indodax_readonly import (
    VenueAccountSnapshot,
    VenueBalance,
    VenueOrder,
)
from indodax_lab.execution.oms import OrderSide
from indodax_lab.portfolio.adoption import AdoptionStore

PROPOSE = "/api/v1/production/commands/adoption/propose"
DECIDE = "/api/v1/production/commands/adoption/decide"

OPERATOR = Principal(
    subject="operator-1",
    actor_class=ActorClass.OPERATOR,
    capabilities=frozenset({Capability.PRODUCTION_CONTROL, Capability.PRODUCTION_READ}),
)
VIEWER = Principal(
    subject="viewer-1",
    actor_class=ActorClass.OPERATOR,
    capabilities=frozenset({Capability.PRODUCTION_READ}),
)


class FakeVenue:
    authority = "production.indodax.account"

    def __init__(
        self,
        balances: dict[str, VenueBalance] | None = None,
        open_orders: dict[str, tuple[VenueOrder, ...]] | None = None,
    ) -> None:
        self.balances = balances or {
            "idr": VenueBalance("idr", Decimal("1000000"), Decimal("0")),
            "btc": VenueBalance("btc", Decimal("0.05"), Decimal("0")),
        }
        self.open_orders = open_orders or {}
        self.queried_pairs: list[str] = []

    def get_account_snapshot(self) -> VenueAccountSnapshot:
        return VenueAccountSnapshot(server_time=datetime.now(UTC), balances=self.balances)

    def get_open_orders(self, pair: str) -> tuple[VenueOrder, ...]:
        self.queried_pairs.append(pair)
        return self.open_orders.get(pair, ())


class VenueWithoutOpenOrders:
    authority = "production.indodax.account"

    def get_account_snapshot(self) -> VenueAccountSnapshot:
        return VenueAccountSnapshot(
            server_time=datetime.now(UTC),
            balances={"btc": VenueBalance("btc", Decimal("0.05"), Decimal("0"))},
        )


def open_order(pair: str = "btc_idr") -> VenueOrder:
    now = datetime.now(UTC)
    return VenueOrder(
        order_id="o-1",
        client_order_id=None,
        pair=pair,
        side=OrderSide.SELL,
        order_type="limit",
        status="OPEN",
        price=Decimal("1000000000"),
        original_qty=Decimal("0.01"),
        executed_qty=Decimal("0"),
        remaining_qty=Decimal("0.01"),
        submitted_at=now,
    )


def evidence(source: str) -> ResourceEvidence:
    now = datetime.now(UTC)
    return ResourceEvidence(
        status="AVAILABLE",
        source=source,
        source_revision="sandbox-1",
        as_of=now,
        source_updated_at=now,
        freshness="FRESH",
    )


def make_client(
    tmp_path: Path,
    *,
    venue: Any | None = None,
    store: AdoptionStore | None | str = "default",
    principal: Principal | None = OPERATOR,
    release_id: str | None = "rel-prod-v1",
) -> tuple[TestClient, AdoptionStore | None]:
    adoption_store = AdoptionStore(tmp_path / "adoption.db") if store == "default" else store
    app = create_app(
        production_namespace="production_main",
        production_state_root=tmp_path,
        venue_account_source=venue if venue is not None else FakeVenue(),
        release_reader=(
            lambda: ReleaseView(
                evidence=evidence("production.release_registry"),
                status="AVAILABLE",
                verified=True,
                release_id=release_id,
            )
        )
        if release_id
        else None,
        enable_commands=True,
        adoption_store=adoption_store,
    )
    if principal is not None:
        app.state.principal_resolver = lambda request: principal
    return TestClient(app), adoption_store


def propose_body(request_id: str = "req-p1", revision: int = 0, **overrides: Any) -> dict:
    body = {
        "request_id": request_id,
        "reason": "Adopt BTC under baseline strategy",
        "expected_revision": revision,
        "assignments": [
            {
                "pair": "btc_idr",
                "asset": "btc",
                "strategy_id": "s1",
                "quantity": "0.01",
            }
        ],
        "mark_prices": {"btc_idr": "1000000000"},
    }
    body.update(overrides)
    return body


def decide_body(proposal: dict, request_id: str = "req-d1", **overrides: Any) -> dict:
    body = {
        "request_id": request_id,
        "reason": "Reviewed and approved",
        "expected_revision": proposal["snapshot_revision"],
        "proposal_id": proposal["proposal_id"],
        "decision": "APPROVE",
        "proposal_hash": proposal["proposal_hash"],
    }
    body.update(overrides)
    return body


def accepted_proposal(client: TestClient, **overrides: Any) -> dict:
    response = client.post(PROPOSE, json=propose_body(**overrides))
    assert response.status_code == 200, response.text
    receipt = response.json()
    assert receipt["status"] == "ACCEPTED", receipt
    return receipt["data"]
