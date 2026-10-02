"""Order rows expose the client order id the OMS snapshot already carries, never invented fields."""

from __future__ import annotations

from decimal import Decimal
from pathlib import Path
from types import SimpleNamespace

from adoption_support import VIEWER, FakeVenue
from fastapi.testclient import TestClient

from indodax_lab.api.app import create_app


class Store:
    namespace = "production_main"

    def __init__(self, root: Path, orders: dict) -> None:
        self.db_path = root / "production.sqlite3"
        self._orders = orders

    def restore(self, **_kwargs):
        return SimpleNamespace(
            namespace=self.namespace, revision=3, positions={}, orders=self._orders
        )


def order(**extra) -> dict:
    return {
        "venue_order_id": "v-1",
        "pair": "btc_idr",
        "side": "buy",
        "desired_qty": Decimal("0.01"),
        "filled_qty": Decimal("0.005"),
        "state": "PARTIALLY_FILLED",
        **extra,
    }


def rows(tmp_path: Path, orders: dict) -> list[dict]:
    app = create_app(
        production_namespace="production_main",
        production_state_root=tmp_path,
        venue_account_source=FakeVenue(),
        execution_store=Store(tmp_path, orders),
    )
    app.state.principal_resolver = lambda request: VIEWER
    return TestClient(app).get("/api/v1/production/orders/page").json()["data"]["data"]


def test_client_order_id_is_exposed_when_the_oms_snapshot_has_it(tmp_path: Path) -> None:
    data = rows(tmp_path, {"oms-1": order(client_order_id="cl_7f3a91c2")})

    assert data[0]["client_order_id"] == "cl_7f3a91c2"
    assert data[0]["internal_order_id"] == "oms-1"


def test_missing_client_order_id_stays_null_and_nothing_else_is_invented(tmp_path: Path) -> None:
    data = rows(tmp_path, {"oms-1": order()})

    assert data[0]["client_order_id"] is None
    assert set(data[0]) == {
        "internal_order_id",
        "client_order_id",
        "venue_order_id",
        "pair",
        "side",
        "desired_qty",
        "filled_qty",
        "state",
        "limit_price",
        "average_fill_price",
        "created_at",
        "updated_at",
    }
    assert all(data[0][key] is None for key in ("limit_price", "average_fill_price", "created_at", "updated_at"))
