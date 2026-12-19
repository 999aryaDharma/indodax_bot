"""Hybrid local mode: REAL read-only account data with LOCAL sandbox controls.

A recording fake stands in for the Indodax read-only client: no network, no credentials.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from decimal import Decimal
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from indodax_lab.execution.indodax_readonly import (
    VenueAccountSnapshot,
    VenueBalance,
    VenueFill,
    VenueOrder,
    _validate_time_window,
)
from indodax_lab.execution.oms import OrderSide
from scripts.dev_server import build_parser, create_selected_app
from scripts.local_live_production import (
    SANDBOX_HEADER,
    LiveFillsReader,
    create_live_app,
)

BASE = "/api/v1/production"
READ_METHODS = {"get_account_snapshot", "get_open_orders", "get_trade_fills"}


class RecordingClient:
    """Exposes only read methods, like IndodaxReadOnlyClient, and records every call."""

    def __init__(self) -> None:
        self.calls: list[tuple[str, tuple]] = []
        self.open_orders: dict[str, tuple[VenueOrder, ...]] = {}
        self.fill_errors: set[str] = set()
        self.balances = {
            "idr": VenueBalance("idr", Decimal("1500000"), Decimal("0")),
            "btc": VenueBalance("btc", Decimal("0.05"), Decimal("0")),
            "eth": VenueBalance("eth", Decimal("0"), Decimal("0")),
        }

    def get_account_snapshot(self) -> VenueAccountSnapshot:
        self.calls.append(("get_account_snapshot", ()))
        return VenueAccountSnapshot(server_time=datetime.now(UTC), balances=self.balances)

    def get_open_orders(self, pair: str) -> tuple[VenueOrder, ...]:
        self.calls.append(("get_open_orders", (pair,)))
        return self.open_orders.get(pair, ())

    def get_trade_fills(self, pair: str, **kwargs):
        self.calls.append(("get_trade_fills", (pair,)))
        # Enforce the real client's window rule (Indodax allows at most 7 days per request).
        _validate_time_window(kwargs.get("start_time_ms"), kwargs.get("end_time_ms"))
        if pair in self.fill_errors:
            raise RuntimeError("venue refused")
        return (
            VenueFill(
                fill_id=f"{pair}-f1",
                order_id="o-1",
                client_order_id=None,
                pair=pair,
                side=OrderSide.BUY,
                role=None,  # type: ignore[arg-type]
                qty=Decimal("0.01"),
                quote_qty=Decimal("10000000"),
                price=Decimal("1000000000"),
                commission=Decimal("1000"),
                commission_asset="idr",
                timestamp=datetime.now(UTC) - timedelta(days=1),
            ),
        )

    def names(self) -> list[str]:
        return [name for name, _ in self.calls]


@pytest.fixture()
def client_and_api(tmp_path: Path):
    fake = RecordingClient()
    with TestClient(create_live_app(fake, state_root=tmp_path)) as api:
        yield fake, api


def test_balances_come_from_the_real_read_only_account(client_and_api) -> None:
    fake, api = client_and_api
    data = api.get(f"{BASE}/portfolio").json()["data"]

    assert data["balance_authority"] == "AVAILABLE"
    assert {b["currency"] for b in data["balances"]} == {"idr", "btc", "eth"}
    assert data["quote_available"] == "1500000"
    assert "get_account_snapshot" in fake.names()


def test_controls_are_labelled_as_a_local_sandbox_everywhere(client_and_api) -> None:
    _, api = client_and_api
    state = api.get(f"{BASE}/command-state").json()["data"]

    assert state["command_scope"] == "LOCAL_SANDBOX"
    assert state["can_control"] is True
    assert api.get(f"{BASE}/overview").headers[SANDBOX_HEADER[0]] == SANDBOX_HEADER[1]


def test_sandbox_commands_never_call_anything_but_read_methods(client_and_api) -> None:
    fake, api = client_and_api
    pause = api.post(
        f"{BASE}/commands/pause-entry",
        json={"request_id": "live-pause", "reason": "sandbox pause", "expected_revision": 1},
    ).json()
    assert pause["status"] == "APPLIED"
    kill = api.post(
        f"{BASE}/commands/kill-switch",
        json={"request_id": "live-kill", "reason": "sandbox kill", "expected_revision": 2},
    ).json()
    assert kill["status"] == "APPLIED"

    assert set(fake.names()) <= READ_METHODS
    assert not any(hasattr(fake, name) for name in ("place_order", "cancel_order", "withdraw"))


def test_state_without_a_local_authority_stays_unavailable_not_invented(client_and_api) -> None:
    _, api = client_and_api
    for path in ("/orders/page", "/positions", "/reconciliation", "/release", "/audit"):
        body = api.get(f"{BASE}{path}").json()
        assert body["data"]["evidence"]["status"] == "UNAVAILABLE", path


def test_fills_are_real_for_held_assets_only_and_cached(client_and_api) -> None:
    fake, api = client_and_api
    first = api.get(f"{BASE}/fills/page").json()
    assert first["data"]["evidence"]["status"] in {"AVAILABLE", "PARTIAL"}
    rows = first["data"]["data"]
    assert [row["pair"] for row in rows] == ["btc_idr"]
    assert rows[0]["fill_id"] == "btc_idr-f1"
    assert rows[0]["price"] == "1000000000" and rows[0]["fee"] == "1000"

    asked = [args[0] for name, args in fake.calls if name == "get_trade_fills"]
    assert asked == ["btc_idr"]  # not idr_idr, not the zero-balance eth

    api.get(f"{BASE}/fills/page")
    assert [a[0] for n, a in fake.calls if n == "get_trade_fills"] == ["btc_idr"]


def test_fills_of_the_traded_pairs_stay_after_the_position_closes() -> None:
    """A sold position leaves a zero balance; its own fills must not vanish with it."""
    fake = RecordingClient()
    view = LiveFillsReader(fake, pairs=("btc_idr", "eth_idr"))()
    asked = [args[0] for name, args in fake.calls if name == "get_trade_fills"]
    assert asked == ["btc_idr", "eth_idr"]  # btc is held and traded: asked once
    assert view.evidence.status == "AVAILABLE"


def test_fills_reader_refreshes_after_its_ttl_and_reports_partial_failures() -> None:
    fake = RecordingClient()
    fake.balances["sol"] = VenueBalance("sol", Decimal("3"), Decimal("0"))
    fake.fill_errors.add("sol_idr")
    now = [datetime(2026, 10, 1, 12, 0, tzinfo=UTC)]
    reader = LiveFillsReader(fake, now=lambda: now[0], ttl_seconds=20)

    first = reader()
    assert first.evidence.status == "PARTIAL"
    assert "sol_idr" in (first.evidence.reason or "")
    assert [row["pair"] for row in first.data] == ["btc_idr"]
    assert first.evidence.freshness == "FRESH" and first.evidence.source_revision

    reader()
    assert fake.names().count("get_account_snapshot") == 1
    now[0] += timedelta(seconds=21)
    reader()
    assert fake.names().count("get_account_snapshot") == 2


def test_adoption_proposes_against_the_real_snapshot_and_open_orders(client_and_api) -> None:
    fake, api = client_and_api
    body = {
        "request_id": "live-propose",
        "reason": "adopt real BTC under sandbox ownership",
        "expected_revision": 0,
        "assignments": [
            {"pair": "btc_idr", "asset": "btc", "strategy_id": "local-s1", "quantity": "0.01"}
        ],
        "mark_prices": {"btc_idr": "1000000000"},
    }
    receipt = api.post(f"{BASE}/commands/adoption/propose", json=body).json()

    assert receipt["status"] == "ACCEPTED", receipt
    assert "get_open_orders" in fake.names()
    assert set(fake.names()) <= READ_METHODS


def test_a_real_open_order_blocks_adoption(client_and_api) -> None:
    fake, api = client_and_api
    fake.open_orders["btc_idr"] = (
        VenueOrder(
            order_id="o-9",
            client_order_id=None,
            pair="btc_idr",
            side=OrderSide.SELL,
            order_type="limit",
            status="OPEN",
            price=Decimal("1000000000"),
            original_qty=Decimal("0.01"),
            executed_qty=Decimal("0"),
            remaining_qty=Decimal("0.01"),
            submitted_at=datetime.now(UTC),
        ),
    )
    receipt = api.post(
        f"{BASE}/commands/adoption/propose",
        json={
            "request_id": "live-blocked",
            "reason": "adopt while an order is open",
            "expected_revision": 0,
            "assignments": [
                {"pair": "btc_idr", "asset": "btc", "strategy_id": "local-s1", "quantity": "0.01"}
            ],
            "mark_prices": {"btc_idr": "1000000000"},
        },
    ).json()

    assert receipt["status"] == "BLOCKED"
    assert any(i.startswith("UNRESOLVED_EXISTING_ORDERS") for i in receipt["validation_issues"])


def test_live_flag_needs_credentials_and_excludes_demo(monkeypatch) -> None:
    for name in (
        "INDODAX_VIEW_API_KEY",
        "INDODAX_VIEW_SECRET_KEY",
        "INDODAX_API_KEY",
        "INDODAX_SECRET_KEY",
    ):
        monkeypatch.delenv(name, raising=False)

    with pytest.raises(SystemExit, match="credentials"):
        create_selected_app(build_parser().parse_args(["--live"]))
    with pytest.raises(SystemExit):
        create_selected_app(build_parser().parse_args(["--live", "--demo"]))


def test_live_flag_builds_the_hybrid_app_from_view_keys(monkeypatch) -> None:
    from indodax_lab.execution.indodax_readonly import IndodaxReadOnlyClient

    monkeypatch.setattr(
        IndodaxReadOnlyClient,
        "get_account_snapshot",
        lambda self: VenueAccountSnapshot(
            server_time=datetime.now(UTC),
            balances={"idr": VenueBalance("idr", Decimal("42"), Decimal("0"))},
        ),
    )
    args = build_parser().parse_args(["--live", "--api-key", "k", "--secret-key", "s"])
    with TestClient(create_selected_app(args)) as api:
        assert api.get(f"{BASE}/portfolio").json()["data"]["quote_available"] == "42"
        assert api.get(f"{BASE}/command-state").json()["data"]["command_scope"] == "LOCAL_SANDBOX"
        assert "api_key" not in api.get(f"{BASE}/portfolio").text.lower()


def test_fills_window_respects_the_exchange_seven_day_limit() -> None:
    fake = RecordingClient()
    view = LiveFillsReader(fake)()

    assert view.evidence.status == "AVAILABLE", view.evidence.reason
    assert [row["pair"] for row in view.data] == ["btc_idr"]


SIGNAL = f"{BASE}/sandbox/simulate-signal"


def _signal(**overrides) -> dict:
    body = {
        "pair": "btc_idr",
        "side": "buy",
        "quantity": "0.001",
        "entry_price": "1000000000",
        "stop_loss": "980000000",
        "take_profit": "1040000000",
        "strategy_id": "local-ta-ml",
        "agent_kind": "TA+ML",
        "rationale": ["sandbox test signal"],
        "ttl_seconds": 600,
    }
    return {**body, **overrides}


def test_live_sandbox_starts_with_an_empty_but_available_inbox(client_and_api) -> None:
    _, api = client_and_api
    body = api.get(f"{BASE}/approvals").json()
    assert body["status"] == "AVAILABLE"
    assert body["data"]["pending"] == []


def test_a_simulated_signal_becomes_a_pending_proposal_that_can_be_approved(client_and_api) -> None:
    fake, api = client_and_api
    created = api.post(SIGNAL, json=_signal()).json()
    assert created["proposal_id"].startswith("prop_")

    [item] = api.get(f"{BASE}/approvals").json()["data"]["pending"]
    assert item["strategy_id"] == "local-ta-ml" and item["stop_loss"] == "980000000"

    receipt = api.post(
        f"{BASE}/commands/approvals/decide",
        json={
            "request_id": "live-approve",
            "reason": "Sandbox approval check",
            "expected_revision": 1,
            "proposal_id": item["proposal_id"],
            "decision": "APPROVE",
            "proposal_hash": item["proposal_hash"],
        },
    ).json()
    assert receipt["status"] == "APPLIED"
    assert set(fake.names()) <= READ_METHODS  # nothing ever reaches the exchange


def test_a_simulated_signal_with_a_stop_on_the_wrong_side_is_refused(client_and_api) -> None:
    _, api = client_and_api
    response = api.post(SIGNAL, json=_signal(stop_loss="1010000000"))
    assert response.status_code == 422
    assert api.get(f"{BASE}/approvals").json()["data"]["pending"] == []


def test_simulate_signal_exists_only_in_the_sandbox_apps(tmp_path: Path) -> None:
    from scripts.local_demo_production import create_demo_app

    with TestClient(create_demo_app(tmp_path)) as demo:
        assert demo.post(SIGNAL, json=_signal()).status_code in {404, 405}


def test_the_telegram_runner_starts_and_stops_with_the_app(tmp_path: Path) -> None:
    class Runner:
        def __init__(self) -> None:
            self.events: list[str] = []
            self.bridge = type("Bridge", (), {})()

        def start(self, interval: float = 1.0) -> None:
            self.events.append("start")

        def stop(self) -> None:
            self.events.append("stop")

    runner = Runner()
    with TestClient(create_live_app(RecordingClient(), state_root=tmp_path, telegram=runner)):
        assert runner.events == ["start"]
    assert runner.events == ["start", "stop"]
    assert runner.bridge.sandbox is True and callable(runner.bridge.approval_gate)


def test_sandbox_agents_follow_simulated_signals_and_may_share_a_pair(client_and_api) -> None:
    _, api = client_and_api
    assert api.get(f"{BASE}/agents").json()["data"]["data"] == []

    api.post(SIGNAL, json=_signal(strategy_id="sbx-ta", agent_kind="TA"))
    api.post(SIGNAL, json=_signal(strategy_id="sbx-dl", agent_kind="TA+DL"))
    api.post(SIGNAL, json=_signal(strategy_id="sbx-ta", agent_kind="TA"))  # same agent again

    body = api.get(f"{BASE}/agents").json()
    assert body["status"] == "AVAILABLE"
    rows = {row["strategy_id"]: row for row in body["data"]["data"]}
    assert set(rows) == {"sbx-ta", "sbx-dl"}
    assert rows["sbx-ta"]["pair"] == rows["sbx-dl"]["pair"] == "btc_idr"
    assert rows["sbx-dl"]["kind"] == "TA+DL"
    assert rows["sbx-ta"]["pending_approvals"] == 2


def test_live_sandbox_reports_the_real_requests_it_made(client_and_api) -> None:
    _, api = client_and_api
    assert api.get(f"{BASE}/venue-health").json()["data"]["evidence"]["reason"] == (
        "NO_REQUESTS_OBSERVED"
    )
    api.get(f"{BASE}/portfolio")
    data = api.get(f"{BASE}/venue-health").json()["data"]
    assert data["requests_total"] >= 1 and data["errors_total"] == 0
    assert {m["method"] for m in data["by_method"]} <= READ_METHODS
