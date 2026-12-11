"""Venue health: what this process actually observed from Indodax, never a guess."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from decimal import Decimal

import pytest
from adoption_support import VIEWER, FakeVenue
from fastapi.testclient import TestClient

from indodax_lab.api.app import create_app
from indodax_lab.api.services.venue_health import InstrumentedVenueClient, VenueHealthRecorder
from indodax_lab.execution.indodax_readonly import VenueAccountSnapshot, VenueBalance

HEALTH = "/api/v1/production/venue-health"


class Clock:
    def __init__(self) -> None:
        self.now = datetime(2026, 10, 2, 3, 0, tzinfo=UTC)
        self.mono = 100.0

    def wall(self) -> datetime:
        return self.now

    def tick(self, seconds: float) -> None:
        self.now += timedelta(seconds=seconds)
        self.mono += seconds


class Inner:
    def __init__(self, clock: Clock, latency: float = 0.1) -> None:
        self.clock, self.latency = clock, latency
        self.fail_next: Exception | None = None

    def get_account_snapshot(self) -> VenueAccountSnapshot:
        self.clock.tick(self.latency)
        if self.fail_next is not None:
            error, self.fail_next = self.fail_next, None
            raise error
        return VenueAccountSnapshot(
            server_time=self.clock.now,
            balances={"idr": VenueBalance("idr", Decimal("1"), Decimal("0"))},
        )

    def get_open_orders(self, pair: str):
        self.clock.tick(self.latency)
        return ()

    def get_trade_fills(self, pair: str, **kwargs):
        self.clock.tick(self.latency)
        return ()

    def get_order(self, pair: str, order_id: str):
        self.clock.tick(self.latency)
        return ("order", pair, order_id)

    def get_order_by_client_order_id(self, pair: str, client_order_id: str):
        self.clock.tick(self.latency)
        return ("client_order", pair, client_order_id)

    def place_order(self, *args, **kwargs):  # must never be reachable through the wrapper
        raise AssertionError("trading call leaked")


def make(clock: Clock | None = None, **kw):
    clock = clock or Clock()
    recorder = VenueHealthRecorder(now=clock.wall, monotonic=lambda: clock.mono, **kw)
    inner = Inner(clock)
    return clock, recorder, inner, InstrumentedVenueClient(
        inner, recorder, timer=lambda: clock.mono
    )


def test_successful_calls_are_counted_per_method_with_latency() -> None:
    _, recorder, _, client = make()
    client.get_account_snapshot()
    client.get_account_snapshot()
    client.get_open_orders("btc_idr")

    summary = recorder.summary()
    assert summary["requests_total"] == 3 and summary["errors_total"] == 0
    assert summary["error_rate"] == Decimal(0)
    methods = {m["method"]: m for m in summary["by_method"]}
    assert methods["get_account_snapshot"]["count"] == 2
    assert methods["get_open_orders"]["count"] == 1
    assert 90 <= summary["latency_p50_ms"] <= 110


def test_errors_are_classified_without_keeping_the_message() -> None:
    _, recorder, inner, client = make()
    inner.fail_next = RuntimeError("secret=abc123 blocked by venue")
    with pytest.raises(RuntimeError):
        client.get_account_snapshot()

    summary = recorder.summary()
    assert summary["errors_total"] == 1
    assert summary["last_error_kind"] == "RuntimeError"
    assert "abc123" not in repr(summary)
    assert summary["last_error_at"] is not None
    assert summary["last_success_at"] is None


def test_old_calls_fall_out_of_the_window() -> None:
    clock, recorder, _, client = make(window_seconds=60)
    client.get_account_snapshot()
    clock.tick(120)
    client.get_open_orders("btc_idr")
    assert recorder.summary()["requests_total"] == 1


def test_the_window_is_bounded() -> None:
    _, recorder, _, client = make(max_samples=5)
    for _ in range(20):
        client.get_open_orders("btc_idr")
    assert recorder.summary()["requests_total"] == 5


def test_single_order_reads_pass_through_and_are_recorded() -> None:
    # UNKNOWN-state recovery reads one order; through the wrapper it must work, not vanish.
    _, recorder, _, client = make()
    assert client.get_order("btc_idr", "42") == ("order", "btc_idr", "42")
    assert client.get_order_by_client_order_id("btc_idr", "c-1") == (
        "client_order", "btc_idr", "c-1"
    )
    methods = {m["method"] for m in recorder.summary()["by_method"]}
    assert methods == {"get_order", "get_order_by_client_order_id"}


def test_only_read_methods_pass_through_the_wrapper() -> None:
    _, _, _, client = make()
    assert not hasattr(client, "place_order")
    assert not hasattr(client, "cancel_order")


def test_an_idle_recorder_reports_no_observations_instead_of_a_healthy_zero() -> None:
    _, recorder, _, _ = make()
    summary = recorder.summary()
    assert summary["requests_total"] == 0
    assert summary["error_rate"] is None and summary["latency_p50_ms"] is None


# ---- API -----------------------------------------------------------------------------------


def _client(tmp_path, recorder=None):
    app = create_app(
        production_namespace="production_main",
        production_state_root=tmp_path,
        venue_account_source=FakeVenue(),
        venue_health=recorder,
    )
    app.state.principal_resolver = lambda request: VIEWER
    return TestClient(app)


def test_endpoint_is_unavailable_without_a_recorder(tmp_path) -> None:
    body = _client(tmp_path).get(HEALTH).json()
    assert body["status"] == "UNAVAILABLE"
    assert body["data"]["evidence"]["reason"] == "VENUE_HEALTH_NOT_CONFIGURED"


def test_endpoint_reports_observed_activity_and_an_honest_unknown_permission_scope(
    tmp_path,
) -> None:
    _, recorder, inner, client = make()
    client.get_account_snapshot()
    inner.fail_next = TimeoutError("slow")
    with pytest.raises(TimeoutError):
        client.get_account_snapshot()
    data = _client(tmp_path, recorder).get(HEALTH).json()["data"]

    assert data["evidence"]["status"] == "AVAILABLE"
    assert data["requests_total"] == 2 and data["errors_total"] == 1
    assert Decimal(data["error_rate"]) == Decimal("0.5")
    assert data["last_error_kind"] == "TimeoutError"
    assert data["permission_scope"] == "UNAVAILABLE"
    assert data["permission_scope_reason"]
    assert {m["method"] for m in data["by_method"]} == {"get_account_snapshot"}


def test_endpoint_with_no_traffic_is_partial_not_healthy(tmp_path) -> None:
    _, recorder, _, _ = make()
    data = _client(tmp_path, recorder).get(HEALTH).json()["data"]
    assert data["evidence"]["status"] == "PARTIAL"
    assert data["evidence"]["reason"] == "NO_REQUESTS_OBSERVED"
    assert data["requests_total"] == 0 and data["error_rate"] is None


def test_old_observations_are_reported_stale_not_fresh(tmp_path) -> None:
    clock, recorder, _, client = make(window_seconds=3600)
    client.get_account_snapshot()
    clock.tick(1200)  # twenty minutes without any request; still inside the window
    app_clock_now = clock.now

    import indodax_lab.api.routers.production as production

    original = production.datetime
    class _Frozen(datetime):
        @classmethod
        def now(cls, tz=None):
            return app_clock_now

    production.datetime = _Frozen
    try:
        data = _client(tmp_path, recorder).get(HEALTH).json()["data"]
    finally:
        production.datetime = original
    assert data["evidence"]["freshness"] == "STALE"
