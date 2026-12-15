"""PM-11: Indodax TAPIv2 read client, trading venue and env-selected factory (no network)."""

from __future__ import annotations

import hashlib
import hmac
import logging
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path
from urllib.parse import parse_qsl, urlparse

import pytest
import requests

from indodax_lab.backtest.costs import OrderRole, OrderSide
from indodax_lab.execution import indodax_v2
from indodax_lab.execution.indodax_readonly import (
    IndodaxReadOnlyClient,
    VenueAuthenticationError,
    VenueProtocolError,
    VenueReadError,
)
from indodax_lab.execution.indodax_v2 import (
    IndodaxV2ReadClient,
    IndodaxV2TradingVenue,
    make_read_client,
    make_trading_venue,
)
from indodax_lab.execution.oms import OmsOrder, OmsOrderState
from indodax_lab.execution.venue import (
    TradingVenue,
    UncertainVenueSubmissionError,
    VenueRejectError,
)

_T0 = datetime(2026, 12, 15, 3, 0, 0, tzinfo=UTC)
_KEY = "v2-key"
_SECRET = "v2-secret"
_CLOCK = 1_765_767_600_000
_NOT_JSON = object()


class FakeResponse:
    def __init__(self, payload=None, status_code: int = 200, headers=None):
        self._payload = payload
        self.status_code = status_code
        self.headers = headers or {}

    def json(self):
        if self._payload is _NOT_JSON:
            raise ValueError("not json")
        return self._payload


class FakeSession:
    def __init__(self, responses):
        self.responses = list(responses)
        self.calls: list[dict] = []

    def request(self, method, url, *, headers, data, timeout):
        self.calls.append(
            {"method": method, "url": url, "headers": headers, "data": data, "timeout": timeout}
        )
        item = self.responses.pop(0)
        if isinstance(item, Exception):
            raise item
        return item


def _sha256(secret: str, text: str) -> str:
    return hmac.new(secret.encode(), text.encode(), hashlib.sha256).hexdigest()


def _reader(*responses, max_attempts: int = 1) -> tuple[IndodaxV2ReadClient, FakeSession]:
    session = FakeSession(responses)
    client = IndodaxV2ReadClient(
        _KEY, _SECRET, session=session, clock_ms=lambda: _CLOCK,
        max_attempts=max_attempts, sleep_fn=lambda _: None,
    )
    return client, session


def _venue(*responses) -> tuple[IndodaxV2TradingVenue, FakeSession]:
    session = FakeSession(responses)
    venue = IndodaxV2TradingVenue(_KEY, _SECRET, http_session=session, clock_ms=lambda: _CLOCK)
    venue._reader.max_attempts = 1  # one scripted response per lookup
    return venue, session


def _order(**over) -> OmsOrder:
    base = {
        "internal_order_id": "ord_1", "client_order_id": "c-c07_btc_idr_1765767600",
        "pair": "btc_idr", "side": OrderSide.BUY, "desired_qty": Decimal("0.00012345"),
        "limit_price": Decimal("1500000000"), "order_type": "limit", "time_in_force": "GTC",
        "state": OmsOrderState.NEW, "created_at": _T0, "updated_at": _T0,
    }
    base.update(over)
    return OmsOrder(**base)


def _order_row(order_id="6423", status="NEW", executed="0", **over) -> dict:
    row = {
        "orderId": order_id, "fullOrderId": f"btcidr-limit-{order_id}", "symbol": "btcidr",
        "clientOrderId": "c-1", "side": "BUY", "type": "LIMIT", "status": status,
        "price": "1500000000", "origQty": "0.001", "executedQty": executed,
        "submitTime": 1_765_767_600_000, "finishTime": 0,
    }
    row.update(over)
    return row


# --------------------------------------------------------------------------- signing / headers


def test_get_signs_the_exact_query_with_sha256_and_v2_headers() -> None:
    client, session = _reader(FakeResponse([]))
    client.get_open_orders("btc_idr")
    call = session.calls[0]
    url = urlparse(call["url"])
    assert call["method"] == "GET" and call["data"] is None
    assert f"{url.scheme}://{url.netloc}{url.path}" == "https://api.indodax.com/api/v2/openOrders"
    assert url.query == f"symbol=btcidr&timestamp={_CLOCK}&recvWindow=5000"
    assert call["headers"]["X-APIKEY"] == _KEY
    assert call["headers"]["Sign"] == _sha256(_SECRET, url.query)
    assert call["headers"]["Accept"] == "application/json"
    assert "Key" not in call["headers"]


def test_history_endpoints_are_signed_with_sha256_against_the_v2_base() -> None:
    client, session = _reader(FakeResponse({"data": []}), FakeResponse({"data": []}))
    client.get_order_history("btc_idr", limit=10)
    client.get_trade_fills("btc_idr", limit=10)
    for call in session.calls:
        url = urlparse(call["url"])
        assert url.netloc == "api.indodax.com"
        assert call["headers"]["Sign"] == _sha256(_SECRET, url.query)


def test_post_signs_the_exact_form_body_and_sends_it_unchanged() -> None:
    venue, session = _venue(FakeResponse({"orderId": "6423", "fullOrderId": "btcidr-limit-6423"}))
    venue.submit_order(_order())
    call = session.calls[0]
    assert call["method"] == "POST"
    assert call["url"] == "https://api.indodax.com/api/v2/order"
    assert call["headers"]["Sign"] == _sha256(_SECRET, call["data"])
    assert call["headers"]["X-APIKEY"] == _KEY
    assert call["headers"]["Content-Type"] == "application/x-www-form-urlencoded"
    params = dict(parse_qsl(call["data"]))
    assert params["symbol"] == "btcidr" and params["side"] == "BUY" and params["type"] == "LIMIT"
    assert params["price"] == "1500000000" and params["quantity"] == "0.00012345"
    assert params["newClientOrderId"] == "c-c07_btc_idr_1765767600"
    assert params["timeInForce"] == "GTC"
    assert params["timestamp"] == str(_CLOCK) and params["recvWindow"] == "5000"


def test_delete_signs_the_exact_query_and_orderid_wins_over_client_id() -> None:
    venue, session = _venue(
        FakeResponse({"orderId": "6423"}), FakeResponse(_order_row(status="CANCELLED"))
    )
    venue.cancel_order(pair="btc_idr", venue_order_id="6423", client_order_id="c-1")
    call = session.calls[0]
    url = urlparse(call["url"])
    assert call["method"] == "DELETE" and call["data"] is None
    assert url.path == "/api/v2/order"
    assert dict(parse_qsl(url.query))["orderId"] == "6423"
    assert "origClientOrderId" not in url.query
    assert call["headers"]["Sign"] == _sha256(_SECRET, url.query)


def test_cancel_by_client_id_uses_orig_client_order_id() -> None:
    venue, session = _venue(
        FakeResponse({"orderId": "6423"}), FakeResponse(_order_row(status="CANCELLED"))
    )
    venue.cancel_order(pair="btc_idr", client_order_id="c-1")
    query = dict(parse_qsl(urlparse(session.calls[0]["url"]).query))
    assert query["origClientOrderId"] == "c-1" and "orderId" not in query


# --------------------------------------------------------------------------- read parsing


def test_account_snapshot_uses_the_http_date_header_not_the_local_clock() -> None:
    client, _ = _reader(
        FakeResponse(
            {"canTrade": True, "canWithdraw": False, "uid": "1", "balances": [
                {"asset": "IDR", "free": "90000.5", "locked": "10000"},
                {"asset": "BTC", "free": "0.001", "locked": "0.0002"},
            ]},
            headers={"Date": "Tue, 15 Dec 2026 03:00:05 GMT"},
        )
    )
    snap = client.get_account_snapshot()
    assert snap.server_time == datetime(2026, 12, 15, 3, 0, 5, tzinfo=UTC)
    assert snap.balances["idr"].available == Decimal("90000.5")
    assert snap.balances["idr"].hold == Decimal("10000")
    assert snap.balances["btc"].total == Decimal("0.0012")


@pytest.mark.parametrize(
    "headers", [{}, {"Date": "not a date"}, {"Date": "Tue, 15 Dec 2026 03:00:05"}]
)
def test_account_snapshot_without_a_usable_date_header_is_a_protocol_error(headers) -> None:
    client, _ = _reader(FakeResponse({"balances": []}, headers=headers))
    with pytest.raises(VenueProtocolError):
        client.get_account_snapshot()


def test_open_orders_parse_bare_list_and_data_wrapper_with_numeric_ids() -> None:
    client, _ = _reader(
        FakeResponse([_order_row("11")]), FakeResponse({"data": [_order_row("12")]})
    )
    (a,) = client.get_open_orders("btc_idr")
    (b,) = client.get_open_orders("btc_idr")
    assert (a.order_id, b.order_id) == ("11", "12")
    assert a.original_qty == Decimal("0.001") and a.remaining_qty == Decimal("0.001")
    assert a.status == "NEW" and a.side == OrderSide.BUY and a.finished_at is None


def test_get_order_by_id_and_by_client_id() -> None:
    client, session = _reader(
        FakeResponse(_order_row("6423", status="PARTIALLY_FILLED", executed="0.0004")),
        FakeResponse(_order_row("6423")),
    )
    order = client.get_order("btc_idr", "6423")
    assert order.executed_qty == Decimal("0.0004") and order.remaining_qty == Decimal("0.0006")
    assert order.order_id == "6423" and order.status == "PARTIALLY_FILLED"
    client.get_order_by_client_order_id("btc_idr", "c-1")
    first = dict(parse_qsl(urlparse(session.calls[0]["url"]).query))
    second = dict(parse_qsl(urlparse(session.calls[1]["url"]).query))
    assert first["orderId"] == "6423" and first["symbol"] == "btcidr"
    assert second["origClientOrderId"] == "c-1"


def test_history_and_fills_normalise_full_order_ids_to_the_numeric_id() -> None:
    history_row = _order_row(orderId="btcidr-limit-6423", oriQty="0.001", status="FILLED",
                             executedQty="0.001")
    history_row.pop("origQty")
    fill_row = {
        "tradeId": "t-1", "orderId": "btcidr-limit-6423", "symbol": "btcidr", "isBuyer": True,
        "isMaker": False, "qty": "0.001", "quoteQty": "1500000", "price": "1500000000",
        "commission": "0.000003", "commissionAsset": "BTC", "time": 1_765_767_700_000,
    }
    client, _ = _reader(FakeResponse({"data": [history_row]}), FakeResponse({"data": [fill_row]}))
    (order,) = client.get_order_history("btc_idr", limit=10)
    (fill,) = client.get_trade_fills("btc_idr", limit=10)
    assert order.order_id == "6423" and order.status == "FILLED"
    assert fill.order_id == "6423" and fill.role == OrderRole.TAKER
    assert fill.commission_asset == "btc" and fill.side == OrderSide.BUY


def test_a_full_order_id_for_another_symbol_is_a_protocol_error() -> None:
    fill_row = {
        "tradeId": "t-1", "orderId": "ethidr-limit-6423", "symbol": "btcidr", "isBuyer": True,
        "isMaker": False, "qty": "0.001", "quoteQty": "1", "price": "1", "commission": "0",
        "commissionAsset": "idr", "time": 1_765_767_700_000,
    }
    client, _ = _reader(FakeResponse({"data": [fill_row]}))
    with pytest.raises(VenueProtocolError):
        client.get_trade_fills("btc_idr", limit=10)


def test_v2_errors_map_to_read_exceptions() -> None:
    client, _ = _reader(
        FakeResponse({"code": -1002, "msg": "Invalid credentials."}, status_code=401),
        FakeResponse({"code": -1121, "msg": "Invalid symbol."}, status_code=400),
    )
    with pytest.raises(VenueAuthenticationError, match="-1002"):
        client.get_open_orders("btc_idr")
    with pytest.raises(VenueReadError, match="-1121"):
        client.get_open_orders("btc_idr")


def test_read_retries_resign_with_a_fresh_timestamp() -> None:
    ticks = iter([_CLOCK, _CLOCK + 1500])
    session = FakeSession([FakeResponse({"code": -1001, "msg": "x"}, status_code=500),
                           FakeResponse([])])
    client = IndodaxV2ReadClient(_KEY, _SECRET, session=session, clock_ms=lambda: next(ticks),
                                 max_attempts=2, sleep_fn=lambda _: None)
    client.get_open_orders("btc_idr")
    queries = [urlparse(c["url"]).query for c in session.calls]
    assert queries[0] != queries[1]
    assert session.calls[1]["headers"]["Sign"] == _sha256(_SECRET, queries[1])


def test_the_read_client_is_a_read_only_client_with_no_write_method() -> None:
    client, _ = _reader()
    assert isinstance(client, IndodaxReadOnlyClient)
    for name in ("submit_order", "cancel_order", "place_order", "create_order"):
        assert not hasattr(client, name)
    assert "<redacted>" in repr(client) and _SECRET not in repr(client)


# --------------------------------------------------------------------------- submit


def test_submit_returns_the_canonical_numeric_order_id() -> None:
    venue, _ = _venue(FakeResponse({"orderId": 6423, "fullOrderId": "btcidr-limit-6423"}))
    placed = venue.submit_order(_order())
    assert placed.order_id == "6423"
    assert placed.client_order_id == "c-c07_btc_idr_1765767600"
    assert placed.original_qty == Decimal("0.00012345") and placed.executed_qty == Decimal("0")
    assert placed.price == Decimal("1500000000") and placed.status == "OPEN"
    assert isinstance(venue, TradingVenue)


def test_a_sell_order_is_sent_as_sell() -> None:
    venue, session = _venue(FakeResponse({"orderId": "7"}))
    venue.submit_order(_order(side=OrderSide.SELL))
    assert dict(parse_qsl(session.calls[0]["data"]))["side"] == "SELL"


@pytest.mark.parametrize(
    "over",
    [{"order_type": "market"}, {"time_in_force": "IOC"}, {"time_in_force": "MOC"},
     {"limit_price": None}, {"limit_price": Decimal("0")}],
)
def test_unsupported_order_semantics_make_no_http_call(over) -> None:
    venue, session = _venue()
    with pytest.raises(ValueError, match="UNSUPPORTED_ORDER_SEMANTICS"):
        venue.submit_order(_order().model_copy(update=over))  # bypasses OmsOrder validation
    assert session.calls == []


_UNCERTAIN = {
    "timeout": requests.Timeout("slow"),
    "transport": requests.ConnectionError("down"),
    "http_500": FakeResponse({"code": -1001, "msg": "internal"}, status_code=500),
    "http_503_html": FakeResponse(_NOT_JSON, status_code=503),
    "code_-1000": FakeResponse({"code": -1000, "msg": "unknown"}, status_code=400),
    "code_-1001_4xx": FakeResponse({"code": -1001, "msg": "internal"}, status_code=400),
    "non_json_200": FakeResponse(_NOT_JSON, status_code=200),
    "non_object_200": FakeResponse(["x"], status_code=200),
    "2xx_without_order_id": FakeResponse({"status": "NEW"}, status_code=200),
    "4xx_without_code": FakeResponse({"msg": "weird"}, status_code=400),
    "4xx_non_json": FakeResponse(_NOT_JSON, status_code=404),
    "4xx_undocumented_code": FakeResponse({"code": -1099, "msg": "missing"}, status_code=404),
    "bad_full_order_id": FakeResponse({"orderId": "ethidr-limit-1"}, status_code=200),
}

_REJECT_CODES = [-1002, -1003, -1016, -1021, -1022, -1102, 1109, -1111, -1121, -1130, -2010,
                 -2014, -2015]


@pytest.mark.parametrize("case", sorted(_UNCERTAIN))
def test_submit_uncertain_outcomes_raise_uncertain_and_never_retry(case) -> None:
    venue, session = _venue(_UNCERTAIN[case])
    with pytest.raises(UncertainVenueSubmissionError):
        venue.submit_order(_order())
    assert len(session.calls) == 1


@pytest.mark.parametrize("code", _REJECT_CODES)
def test_submit_documented_4xx_codes_are_definitive_rejects(code) -> None:
    status = 429 if code == -1003 else (401 if code in (-1002, -1022) else 400)
    venue, session = _venue(
        FakeResponse({"code": code, "msg": "No permission."}, status_code=status)
    )
    with pytest.raises(VenueRejectError, match=f"{code}:No permission"):
        venue.submit_order(_order())
    assert len(session.calls) == 1


def test_submit_minus_2013_is_not_a_documented_reject_for_a_write() -> None:
    venue, _ = _venue(FakeResponse({"code": -2013, "msg": "nf"}, status_code=404))
    with pytest.raises(UncertainVenueSubmissionError):
        venue.submit_order(_order())


# --------------------------------------------------------------------------- cancel


@pytest.mark.parametrize("case", sorted(set(_UNCERTAIN) - {"bad_full_order_id"}))
def test_cancel_uncertain_outcomes_raise_uncertain(case) -> None:
    venue, session = _venue(_UNCERTAIN[case])
    with pytest.raises(UncertainVenueSubmissionError):
        venue.cancel_order(pair="btc_idr", venue_order_id="6423")
    assert len(session.calls) == 1


@pytest.mark.parametrize("code", [*_REJECT_CODES, -2013])
def test_cancel_documented_4xx_codes_are_definitive_rejects(code) -> None:
    status = 404 if code == -2013 else (429 if code == -1003 else 400)
    venue, _ = _venue(FakeResponse({"code": code, "msg": "nope"}, status_code=status))
    with pytest.raises(VenueRejectError, match=f"{code}:nope"):
        venue.cancel_order(pair="btc_idr", venue_order_id="6423")


def test_cancel_returns_the_post_cancel_ground_truth_including_partial_fills() -> None:
    venue, session = _venue(
        FakeResponse({"orderId": "6423"}),
        FakeResponse(_order_row(status="CANCELLED", executed="0.0004")),
    )
    final = venue.cancel_order(pair="btc_idr", venue_order_id="6423")
    assert final.status == "CANCELLED" and final.executed_qty == Decimal("0.0004")
    assert [c["method"] for c in session.calls] == ["DELETE", "GET"]


def test_cancel_acknowledged_but_lookup_inconclusive_is_uncertain() -> None:
    venue, _ = _venue(
        FakeResponse({"orderId": "6423"}),
        FakeResponse({"code": -2013, "msg": "Order not found or not yet available."}, 404),
        FakeResponse({"code": -2013, "msg": "Order not found or not yet available."}, 404),
    )
    with pytest.raises(UncertainVenueSubmissionError, match="INCONCLUSIVE"):
        venue.cancel_order(pair="btc_idr", venue_order_id="6423", client_order_id="c-1")


def test_cancel_requires_an_id() -> None:
    venue, session = _venue()
    with pytest.raises(ValueError, match="VENUE_ORDER_ID_OR_CLIENT_ORDER_ID_REQUIRED"):
        venue.cancel_order(pair="btc_idr")
    assert session.calls == []


# --------------------------------------------------------------------------- lookups


def test_lookup_minus_2013_is_none_with_a_warning_carrying_the_code(caplog) -> None:
    venue, _ = _venue(
        FakeResponse({"code": -2013, "msg": "Order not found or not yet available."}, 404),
        FakeResponse({"code": -2013, "msg": "Order not found or not yet available."}, 404),
    )
    with caplog.at_level(logging.WARNING):
        assert venue.get_order("btc_idr", "6423") is None
        assert venue.get_order_by_client_order_id("btc_idr", "c-1") is None
    assert caplog.text.count("-2013") >= 2
    assert all(r.levelno >= logging.WARNING for r in caplog.records)


def test_lookup_never_raises_order_not_found() -> None:
    from indodax_lab.execution.indodax_trading import VenueOrderNotFoundError

    venue, _ = _venue(FakeResponse({"code": -2013, "msg": "nf"}, 404))
    try:
        assert venue.get_order("btc_idr", "1") is None
    except VenueOrderNotFoundError:  # pragma: no cover - the assertion is the failure
        pytest.fail("-2013 is not confirmed proof")


@pytest.mark.parametrize(
    "response",
    [
        FakeResponse({"code": -2015, "msg": "No permission."}, 403),
        FakeResponse({"code": -1001, "msg": "internal"}, 500),
        FakeResponse(_NOT_JSON, 200),
        requests.ConnectionError("down"),
        FakeResponse({"symbol": "ethidr", "orderId": "1"}, 200),
    ],
)
def test_any_inconclusive_lookup_is_none_and_logged(response, caplog) -> None:
    venue, _ = _venue(response)
    with caplog.at_level(logging.WARNING):
        assert venue.get_order("btc_idr", "6423") is None
    assert caplog.records


def test_lookup_permission_error_logs_the_venue_message(caplog) -> None:
    venue, _ = _venue(FakeResponse({"code": -2015, "msg": "No permission."}, 403))
    with caplog.at_level(logging.WARNING):
        venue.get_order("btc_idr", "6423")
    assert "-2015" in caplog.text and "No permission." in caplog.text


def test_lookup_success_returns_the_order() -> None:
    venue, _ = _venue(FakeResponse(_order_row("6423", status="FILLED", executed="0.001")))
    order = venue.get_order("btc_idr", "6423")
    assert order is not None and order.status == "FILLED" and order.order_id == "6423"


def test_lookup_with_an_empty_id_makes_no_call() -> None:
    venue, session = _venue()
    assert venue.get_order("btc_idr", "") is None
    assert venue.get_order_by_client_order_id("btc_idr", "") is None
    assert session.calls == []


# --------------------------------------------------------------------------- factory


def test_factory_defaults_to_v2() -> None:
    assert isinstance(make_read_client("k", "s", env={}), IndodaxV2ReadClient)
    assert isinstance(make_trading_venue("k", "s", env={}), IndodaxV2TradingVenue)
    assert isinstance(make_read_client("k", "s", env={"INDODAX_API_VERSION": " V2 "}),
                      IndodaxV2ReadClient)


def test_factory_legacy_selects_the_legacy_adapters() -> None:
    from indodax_lab.execution.indodax_trading import IndodaxTradingVenue

    env = {"INDODAX_API_VERSION": "legacy"}
    client = make_read_client("k", "s", env=env)
    assert type(client) is IndodaxReadOnlyClient
    assert isinstance(make_trading_venue("k", "s", env=env), IndodaxTradingVenue)


@pytest.mark.parametrize("value", ["v3", "v1", "tapi", "true"])
def test_factory_rejects_unknown_versions(value) -> None:
    with pytest.raises(ValueError, match="INDODAX_API_VERSION"):
        make_read_client("k", "s", env={"INDODAX_API_VERSION": value})
    with pytest.raises(ValueError, match="INDODAX_API_VERSION"):
        make_trading_venue("k", "s", env={"INDODAX_API_VERSION": value})


def test_factory_passes_client_kwargs_through() -> None:
    session = FakeSession([FakeResponse([])])
    client = make_read_client("k", "s", env={}, session=session, clock_ms=lambda: _CLOCK)
    client.get_open_orders("btc_idr")
    assert session.calls


# --------------------------------------------------------------------------- composition points


def test_resolve_unknown_and_reconcile_default_to_v2_and_honour_legacy() -> None:
    from indodax_lab.cli.resolve_unknown import _view_reader

    env = {"INDODAX_VIEW_API_KEY": "k", "INDODAX_VIEW_SECRET_KEY": "s"}
    assert isinstance(_view_reader(env), IndodaxV2ReadClient)
    legacy = _view_reader({**env, "INDODAX_API_VERSION": "legacy"})
    assert type(legacy) is IndodaxReadOnlyClient


def test_the_console_builds_its_client_through_the_env_selected_factory(
    tmp_path, monkeypatch
) -> None:
    from indodax_lab.runtimes.production import control_plane

    built: list[type] = []

    def spy(api_key, secret_key, *, env=None, **kw):
        client = make_read_client(api_key, secret_key, env=env, **kw)
        built.append(type(client))
        return client

    monkeypatch.setattr(control_plane, "make_read_client", spy)
    env = {"INDODAX_VIEW_API_KEY": "k", "INDODAX_VIEW_SECRET_KEY": "s",
           "PRODUCTION_NAMESPACE": "production", "PRODUCTION_STATE_ROOT": str(tmp_path),
           "PRODUCTION_OPERATOR_ALLOWLIST": "a@b"}
    control_plane.create_production_app_from_env(env)
    control_plane.create_production_app_from_env({**env, "INDODAX_API_VERSION": "legacy"})
    assert built == [IndodaxV2ReadClient, IndodaxReadOnlyClient]
    with pytest.raises(ValueError, match="INDODAX_API_VERSION"):
        control_plane.create_production_app_from_env({**env, "INDODAX_API_VERSION": "v9"})


# --------------------------------------------------------------------------- authority gates


def test_the_v2_venue_is_still_a_real_writer_for_the_permit_and_shadow_gates(tmp_path) -> None:
    from indodax_lab.control.mode import ExecutionMode
    from indodax_lab.control.pipeline import TradingPipeline
    from indodax_lab.execution.indodax_trading import IndodaxTradingClient
    from indodax_lab.execution.oms_store import OmsStore
    from indodax_lab.execution.order_router import OrderRouter

    venue, session = _venue()
    assert isinstance(venue, IndodaxTradingClient)
    router = OrderRouter(oms_store=OmsStore(tmp_path / "oms.db"), venue=venue)
    assert router.enforce_production_semantics is True
    with pytest.raises(PermissionError, match="MISSING_WRITE_PERMIT"):
        router.submit_order(_order())
    assert session.calls == []
    with pytest.raises(RuntimeError, match="SHADOW_MODE_FORBIDS_LIVE_VENUE"):
        TradingPipeline(
            mode=ExecutionMode.SHADOW, gateway=None, constructor=None,
            risk_engine=None, oms_store=router.oms_store, order_router=router,
        )


# --------------------------------------------------------------------------- no withdraw surface


def test_module_has_no_withdraw_capital_or_fiat_surface() -> None:
    source = Path(indodax_v2.__file__).read_text(encoding="utf-8").lower()
    assert "/capital/" not in source and "/fiat/" not in source
    assert "withdraw" not in source
    for cls in (IndodaxV2ReadClient, IndodaxV2TradingVenue):
        assert not [n for n in dir(cls) if "withdraw" in n.lower() or "fiat" in n.lower()]
