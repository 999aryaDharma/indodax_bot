"""Indodax Trade API v2 read client and the env-selected client factory.

Auth is HMAC-SHA256 over the exact query (GET/DELETE) or form body (POST) with ``X-APIKEY`` and
``Sign`` headers against ``https://api.indodax.com``. The write-capable venue lives in
``indodax_v2_trading`` and is imported lazily, so read-only processes never load a writer
(CR-20261215, PM-11).
"""

from __future__ import annotations

import hashlib
import hmac
import os
from collections.abc import Mapping, Sequence
from datetime import UTC
from email.utils import parsedate_to_datetime
from typing import TYPE_CHECKING, Any
from urllib.parse import urlencode

from indodax_lab.execution.indodax_readonly import (
    IndodaxReadOnlyClient,
    VenueAccountSnapshot,
    VenueAuthenticationError,
    VenueBalance,
    VenueFill,
    VenueOrder,
    VenueProtocolError,
    VenueReadError,
    _decimal,
    _pair,
    _required_text,
    _symbol,
)

if TYPE_CHECKING:
    from indodax_lab.execution.venue import TradingVenue

#: 4xx codes meaning "the venue did not accept the write". Anything else is uncertain.
_REJECT_CODES = frozenset(
    {-1002, -1003, -1016, -1021, -1022, -1102, 1109, -1111, -1121, -1130, -2010, -2014, -2015}
)
_AUTH_CODES = frozenset({"-1002", "-1022", "-2014", "-2015"})


class _Payload(dict):
    """Decoded JSON object that remembers the HTTP ``Date`` header it arrived with."""

    http_date: str | None = None


def _error_text(payload: Mapping[str, Any]) -> str:
    """Venue error text lives in ``msg`` or ``error`` (probed: ``{"code": 1109, "error": ..}``)."""

    return str(payload.get("msg") or payload.get("error") or "")


def _canonical_order_id(raw: Any, pair: str, field_name: str) -> str:
    """Numeric ``orderId``; full ids (``btcidr-limit-6423``) must carry this pair's symbol."""

    text = _required_text(raw, field_name)
    if text.isdecimal():
        return text
    prefix, _, number = text.rpartition("-")  # the type may itself contain a dash
    symbol, _, kind = prefix.partition("-")
    if not number.isdecimal() or not kind or symbol.lower() != _symbol(pair):
        raise VenueProtocolError(f"INDODAX_ORDER_ID_INVALID:{field_name}")
    return number


def _row(payload: Mapping[str, Any]) -> Mapping[str, Any]:
    data = payload.get("data")
    return data if isinstance(data, Mapping) else payload


class IndodaxV2ReadClient(IndodaxReadOnlyClient):
    """TAPIv2 read client: same surface and return types as the legacy client, no write path."""

    TRADE_API_V2_URL = "https://api.indodax.com"

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        kwargs.setdefault("trade_api_v2_url", self.TRADE_API_V2_URL)
        super().__init__(*args, **kwargs)
        # A redirect would forward X-APIKEY/Sign to another host: a real Session raises instead.
        self._session.max_redirects = 0

    def _sign(self, encoded_params: str) -> str:
        return hmac.new(
            self._secret_key.encode("utf-8"),
            encoded_params.encode("utf-8"),
            hashlib.sha256,
        ).hexdigest()

    def _json_payload(self, response: Any) -> Mapping[str, Any]:  # type: ignore[override]
        if 300 <= response.status_code < 400:
            raise VenueReadError(f"INDODAX_UNEXPECTED_REDIRECT:http={response.status_code}")
        try:
            raw = response.json()
        except (ValueError, TypeError) as exc:
            raise VenueProtocolError("INDODAX_RESPONSE_NOT_JSON") from exc
        if isinstance(raw, list):
            raw = {"data": raw}
        if not isinstance(raw, Mapping):
            raise VenueProtocolError("INDODAX_RESPONSE_NOT_OBJECT")
        payload = _Payload(raw)
        payload.http_date = (getattr(response, "headers", None) or {}).get("Date")
        return payload

    @staticmethod
    def _raise_api_error(status_code: int, payload: Mapping[str, Any]) -> None:
        code = payload.get("code", "unknown")
        message = _error_text(payload) or "request_failed"
        marker = f"INDODAX_API_ERROR:http={status_code}:code={code}:message={message}"
        if status_code in {401, 403} or str(code) in _AUTH_CODES:
            raise VenueAuthenticationError(marker)
        raise VenueReadError(marker)

    def _signed_request(
        self, method: str, path: str, params: Sequence[tuple[str, Any]]
    ) -> tuple[str, str, Mapping[str, str], str | None]:
        """(method, url, headers, body) signed over the exact query (GET/DELETE) or body (POST)."""

        encoded = urlencode(
            [
                *[(key, str(value)) for key, value in params],
                ("timestamp", str(self._timestamp_ms())),
                ("recvWindow", str(self.recv_window_ms)),
            ]
        )
        headers = {"Accept": "application/json", "X-APIKEY": self._api_key,
                   "Sign": self._sign(encoded)}
        url = f"{self.trade_api_v2_url}{path}"
        if method == "POST":
            headers["Content-Type"] = "application/x-www-form-urlencoded"
            return method, url, headers, encoded
        return method, f"{url}?{encoded}", headers, None

    def _get(self, path: str, params: Sequence[tuple[str, Any]]) -> Mapping[str, Any]:
        return self._execute_request_with_retry(lambda: self._signed_request("GET", path, params))

    def get_account_snapshot(self) -> VenueAccountSnapshot:
        payload = self._get("/api/v2/account", ())
        rows = payload.get("balances")
        if not isinstance(rows, list):
            raise VenueProtocolError("INDODAX_BALANCE_PAYLOAD_INVALID")
        balances: dict[str, VenueBalance] = {}
        for row in rows:
            if not isinstance(row, Mapping):
                raise VenueProtocolError("INDODAX_BALANCE_PAYLOAD_INVALID")
            currency = _required_text(row.get("asset"), "balance.asset").lower()
            if currency in balances:
                raise VenueProtocolError(f"INDODAX_BALANCE_DUPLICATE:{currency}")
            balances[currency] = VenueBalance(
                currency=currency,
                available=_decimal(row.get("free"), f"balance.{currency}.free"),
                hold=_decimal(row.get("locked"), f"balance.{currency}.locked"),
            )
        # Reconciliation freshness depends on the venue's clock: never substitute the local one.
        header = getattr(payload, "http_date", None)
        if not header:
            raise VenueProtocolError("INDODAX_DATE_HEADER_MISSING")
        try:
            server_time = parsedate_to_datetime(header)
        except (TypeError, ValueError, IndexError) as exc:
            raise VenueProtocolError("INDODAX_DATE_HEADER_INVALID") from exc
        if server_time.tzinfo is None:
            raise VenueProtocolError("INDODAX_DATE_HEADER_INVALID")
        return VenueAccountSnapshot(
            server_time=server_time.astimezone(UTC),
            balances=dict(sorted(balances.items())),
        )

    def get_open_orders(self, pair: str) -> tuple[VenueOrder, ...]:
        canonical_pair = _pair(pair)
        rows = self._get("/api/v2/openOrders", [("symbol", _symbol(canonical_pair))]).get("data")
        if not isinstance(rows, list) or any(not isinstance(r, Mapping) for r in rows):
            raise VenueProtocolError("INDODAX_OPEN_ORDERS_INVALID")
        return tuple(self._parse_v2_order(canonical_pair, row) for row in rows)

    def get_order(self, pair: str, order_id: str) -> VenueOrder:
        canonical_pair = _pair(pair)
        if not order_id:
            raise ValueError("ORDER_ID_REQUIRED")
        payload = self._get(
            "/api/v2/order", (("symbol", _symbol(canonical_pair)), ("orderId", order_id))
        )
        return self._parse_v2_order(canonical_pair, _row(payload))

    def get_order_by_client_order_id(self, pair: str, client_order_id: str) -> VenueOrder:
        canonical_pair = _pair(pair)
        if not client_order_id:
            raise ValueError("CLIENT_ORDER_ID_REQUIRED")
        payload = self._get(
            "/api/v2/order",
            (("symbol", _symbol(canonical_pair)), ("origClientOrderId", client_order_id)),
        )
        return self._parse_v2_order(canonical_pair, _row(payload))

    def get_trade_fills(
        self, pair: str, *, order_id: str | None = None, **kwargs: Any
    ) -> tuple[VenueFill, ...]:
        # myTrades filters by the FULL id (``btcidr-limit-6423``); a numeric id is a 1109 error.
        if order_id and order_id.isdecimal():
            raise ValueError("ORDER_ID_FILTER_NEEDS_THE_FULL_ORDER_ID")
        return super().get_trade_fills(pair, order_id=order_id, **kwargs)

    # get_order_history is inherited: it calls _v2_get (SHA256 on the v2 base via _sign) and
    # these parsers. Rows come in two shapes: GET /order and openOrders carry ``time``, an int
    # ``orderId`` and ``origQty``; histories carry ``submitTime``/``finishTime``, a full
    # ``orderId`` and ``oriQty``.
    @staticmethod
    def _parse_v2_order(pair: str, row: Mapping[str, Any]) -> VenueOrder:
        fixed = dict(row)
        fixed["orderId"] = _canonical_order_id(row.get("orderId"), pair, "order.orderId")
        if "oriQty" not in fixed:
            fixed["oriQty"] = row.get("origQty")
        if not fixed.get("submitTime"):
            fixed["submitTime"] = row.get("time")
        if str(fixed.get("finishTime", "")).strip() in {"", "0"}:
            fixed.pop("finishTime", None)
        return IndodaxReadOnlyClient._parse_v2_order(pair, fixed)

    @staticmethod
    def _parse_v2_fill(pair: str, row: Mapping[str, Any]) -> VenueFill:
        fixed = dict(row)
        fixed["orderId"] = _canonical_order_id(row.get("orderId"), pair, "fill.orderId")
        return IndodaxReadOnlyClient._parse_v2_fill(pair, fixed)


def _api_version(env: Mapping[str, str] | None) -> str:
    source = os.environ if env is None else env
    value = (source.get("INDODAX_API_VERSION") or "v2").strip().lower()
    if value not in {"v2", "legacy"}:
        raise ValueError(f"INVALID_INDODAX_API_VERSION:{value}")
    return value


def make_read_client(
    api_key: str, secret_key: str, *, env: Mapping[str, str] | None = None, **kwargs: Any
) -> IndodaxReadOnlyClient:
    """Read client for ``INDODAX_API_VERSION`` = v2 (default) | legacy."""

    if _api_version(env) == "v2":
        return IndodaxV2ReadClient(api_key, secret_key, **kwargs)
    return IndodaxReadOnlyClient(api_key, secret_key, **kwargs)


def make_trading_venue(
    api_key: str, secret_key: str, *, env: Mapping[str, str] | None = None, **kwargs: Any
) -> TradingVenue:
    """Trading venue for ``INDODAX_API_VERSION`` = v2 (default) | legacy (lazy writer import)."""

    if _api_version(env) == "v2":
        from indodax_lab.execution.indodax_v2_trading import IndodaxV2TradingVenue

        return IndodaxV2TradingVenue(api_key, secret_key, **kwargs)
    from indodax_lab.execution.indodax_trading import IndodaxTradingVenue

    return IndodaxTradingVenue(api_key, secret_key, **kwargs)
