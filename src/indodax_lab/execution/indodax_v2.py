"""Indodax Trade API v2 adapter: read client, trading venue and the env-selected factory.

Auth is HMAC-SHA256 over the exact query (GET/DELETE) or form body (POST) with ``X-APIKEY`` and
``Sign`` headers against ``https://api.indodax.com``. Orders are limit/GTC only. This module has
no balance-moving capability beyond placing and cancelling orders (CR-20261215, PM-11).
"""

from __future__ import annotations

import hashlib
import hmac
import logging
import os
from collections.abc import Callable, Mapping, Sequence
from datetime import UTC, datetime
from decimal import Decimal
from email.utils import parsedate_to_datetime
from typing import Any
from urllib.parse import urlencode

import requests

from indodax_lab.backtest.costs import OrderSide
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
from indodax_lab.execution.indodax_trading import IndodaxTradingVenue
from indodax_lab.execution.oms import OmsOrder
from indodax_lab.execution.venue import (
    TradingVenue,
    UncertainVenueSubmissionError,
    VenueRejectError,
)

logger = logging.getLogger("indodax_v2")

#: 4xx codes meaning "the venue did not accept the write". Anything else is uncertain.
_REJECT_CODES = frozenset(
    {-1002, -1003, -1016, -1021, -1022, -1102, 1109, -1111, -1121, -1130, -2010, -2014, -2015}
)
_AUTH_CODES = frozenset({"-1002", "-1022", "-2014", "-2015"})


class _Payload(dict):
    """Decoded JSON object that remembers the HTTP ``Date`` header it arrived with."""

    http_date: str | None = None


def _canonical_order_id(raw: Any, pair: str, field_name: str) -> str:
    """Numeric ``orderId``; full ids (``btcidr-limit-6423``) must carry this pair's symbol."""

    text = _required_text(raw, field_name)
    if text.isdigit():
        return text
    symbol, _, rest = text.partition("-")
    kind, _, number = rest.partition("-")
    if symbol.lower() != _symbol(pair) or not kind or not number.isdigit():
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

    def _sign(self, encoded_params: str) -> str:
        return hmac.new(
            self._secret_key.encode("utf-8"),
            encoded_params.encode("utf-8"),
            hashlib.sha256,
        ).hexdigest()

    def _json_payload(self, response: Any) -> Mapping[str, Any]:  # type: ignore[override]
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
        message = str(payload.get("msg", "request_failed"))
        marker = f"INDODAX_API_ERROR:http={status_code}:code={code}:message={message}"
        if status_code in {401, 403} or str(code) in _AUTH_CODES:
            raise VenueAuthenticationError(marker)
        raise VenueReadError(marker)

    def _get(self, path: str, params: Sequence[tuple[str, Any]]) -> Mapping[str, Any]:
        def _build_request() -> tuple[str, str, Mapping[str, str], str | None]:
            encoded = urlencode(
                [
                    *[(key, str(value)) for key, value in params],
                    ("timestamp", str(self._timestamp_ms())),
                    ("recvWindow", str(self.recv_window_ms)),
                ]
            )
            headers = {
                "Accept": "application/json",
                "X-APIKEY": self._api_key,
                "Sign": self._sign(encoded),
            }
            return "GET", f"{self.trade_api_v2_url}{path}?{encoded}", headers, None

        return self._execute_request_with_retry(_build_request)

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

    # get_order_history / get_trade_fills are inherited: they call _v2_get (now SHA256 on the v2
    # base) and these parsers. ``order_id`` filters pass through as the caller gives them: the
    # venue filters myTrades by the FULL id (``btcidr-limit-6423``), not the numeric one.
    @staticmethod
    def _parse_v2_order(pair: str, row: Mapping[str, Any]) -> VenueOrder:
        fixed = dict(row)
        fixed["orderId"] = _canonical_order_id(row.get("orderId"), pair, "order.orderId")
        if "oriQty" not in fixed:  # histories say oriQty, get/openOrders say origQty
            fixed["oriQty"] = row.get("origQty")
        if str(fixed.get("finishTime", "")).strip() in {"", "0"}:
            fixed.pop("finishTime", None)
        return IndodaxReadOnlyClient._parse_v2_order(pair, fixed)

    @staticmethod
    def _parse_v2_fill(pair: str, row: Mapping[str, Any]) -> VenueFill:
        fixed = dict(row)
        fixed["orderId"] = _canonical_order_id(row.get("orderId"), pair, "fill.orderId")
        return IndodaxReadOnlyClient._parse_v2_fill(pair, fixed)


class IndodaxV2TradingVenue(IndodaxTradingVenue):
    """TAPIv2 write venue: limit/GTC submit and cancel, with the legacy fail-closed semantics.

    Subclasses the legacy venue on purpose: ``isinstance(venue, IndodaxTradingClient)`` is the
    write-permit and SHADOW-isolation gate in ``OrderRouter`` and ``TradingPipeline``. All four
    protocol methods are overridden; none of the legacy /tapi code path is reachable.
    """

    def __init__(
        self,
        api_key: str,
        secret_key: str,
        *,
        http_session: requests.Session | None = None,
        request_timeout_seconds: float = 10.0,
        recv_window_ms: int = 5000,
        clock_ms: Any | None = None,
    ) -> None:
        super().__init__(
            api_key,
            secret_key,
            http_session=http_session,
            request_timeout_seconds=request_timeout_seconds,
            recv_window_ms=recv_window_ms,
        )
        # The reader owns signing, the monotonic timestamp and the (read-only) lookups.
        self._reader = IndodaxV2ReadClient(
            self._api_key,
            self._secret_key,
            session=self._session,
            recv_window_ms=recv_window_ms,
            timeout_seconds=request_timeout_seconds,
            clock_ms=clock_ms,
        )

    def __repr__(self) -> str:
        return f"{self.__class__.__name__}(api_key=<redacted>, secret_key=<redacted>)"

    def _write(
        self,
        method: str,
        params: Sequence[tuple[str, Any]],
        *,
        action: str,
        target: str,
        rejects: frozenset[int],
    ) -> Mapping[str, Any]:
        """One signed write, never retried. Returns the response row that carries ``orderId``."""

        reader = self._reader
        encoded = urlencode(
            [
                *[(key, str(value)) for key, value in params],
                ("timestamp", str(reader._timestamp_ms())),
                ("recvWindow", str(reader.recv_window_ms)),
            ]
        )
        url = f"{reader.trade_api_v2_url}/api/v2/order"
        headers = {
            "Accept": "application/json",
            "X-APIKEY": reader._api_key,
            "Sign": reader._sign(encoded),
        }
        body: str | None = None
        if method == "POST":
            headers["Content-Type"] = "application/x-www-form-urlencoded"
            body = encoded
        else:
            url = f"{url}?{encoded}"
        try:
            resp = reader._session.request(
                method, url, headers=headers, data=body, timeout=reader.timeout_seconds
            )
        except requests.Timeout as exc:
            logger.error("IndodaxV2: timeout during %s for %s", action, target)
            raise UncertainVenueSubmissionError(f"{action}_TIMEOUT:{target}") from exc
        except requests.RequestException as exc:
            logger.error("IndodaxV2: transport error during %s for %s: %s", action, target, exc)
            raise UncertainVenueSubmissionError(f"{action}_TRANSPORT_ERROR:{target}") from exc

        status = resp.status_code
        if status >= 500:
            logger.error("IndodaxV2: HTTP %d during %s for %s", status, action, target)
            raise UncertainVenueSubmissionError(f"{action}_HTTP_ERROR_{status}:{target}")
        try:
            data = resp.json()
        except Exception as exc:  # noqa: BLE001 - any undecodable body leaves the write unknown
            raise UncertainVenueSubmissionError(f"{action}_INVALID_JSON_RESPONSE:{status}") from exc
        if not isinstance(data, Mapping):
            raise UncertainVenueSubmissionError(f"{action}_INVALID_JSON_RESPONSE:{status}")

        if status >= 400:
            code = data.get("code")
            try:
                code_int = None if isinstance(code, bool) or code is None else int(code)
            except (TypeError, ValueError):
                code_int = None
            msg = str(data.get("msg", ""))[:200]
            if code_int in rejects:
                raise VenueRejectError(f"{action}_REJECT:{code_int}:{msg}")
            logger.error("IndodaxV2: HTTP %d code=%s during %s: %s", status, code, action, msg)
            raise UncertainVenueSubmissionError(
                f"{action}_HTTP_ERROR_{status}:code={code_int}:{target}"
            )
        row = _row(data)
        if not row.get("orderId"):
            raise UncertainVenueSubmissionError(f"{action}_MISSING_ORDER_ID:{target}")
        return row

    def submit_order(self, order: OmsOrder) -> VenueOrder:
        if order.limit_price is None or order.limit_price <= Decimal("0"):
            raise ValueError(
                f"UNSUPPORTED_ORDER_SEMANTICS:ORDER_LIMIT_PRICE_REQUIRED:{order.client_order_id} - "
                "Production Indodax venue requires order_type=limit and positive limit_price"
            )
        if order.order_type.lower() != "limit" or str(order.time_in_force).upper() != "GTC":
            raise ValueError(
                f"UNSUPPORTED_ORDER_SEMANTICS:{order.order_type}:{order.time_in_force} - "
                "Production Indodax venue requires order_type=limit and time_in_force=GTC"
            )
        price_str = str(order.limit_price)
        row = self._write(
            "POST",
            (
                ("symbol", _symbol(order.pair)),
                ("side", "BUY" if order.side == OrderSide.BUY else "SELL"),
                ("type", "LIMIT"),
                ("price", price_str),
                ("quantity", str(order.desired_qty)),
                ("newClientOrderId", order.client_order_id),
                ("timeInForce", "GTC"),
            ),
            action="SUBMIT",
            target=order.client_order_id,
            rejects=_REJECT_CODES,
        )
        try:
            venue_order_id = _canonical_order_id(row.get("orderId"), order.pair, "orderId")
        except VenueProtocolError as exc:
            raise UncertainVenueSubmissionError("SUBMIT_INVALID_ORDER_ID") from exc
        return VenueOrder(
            order_id=venue_order_id,
            client_order_id=order.client_order_id,
            pair=order.pair,
            side=order.side,
            order_type="limit",
            price=Decimal(price_str),
            original_qty=order.desired_qty,
            remaining_qty=order.desired_qty,
            executed_qty=Decimal("0"),
            status="open",
            submitted_at=datetime.now(UTC),
        )

    def cancel_order(
        self,
        *,
        pair: str,
        venue_order_id: str | None = None,
        client_order_id: str | None = None,
        side: OrderSide | str | None = None,
    ) -> VenueOrder:
        # ``side`` is accepted for protocol parity: v2 cancels by id and needs no side.
        if not venue_order_id and not client_order_id:
            raise ValueError("VENUE_ORDER_ID_OR_CLIENT_ORDER_ID_REQUIRED")
        target = str(venue_order_id or client_order_id)
        id_param = (
            ("orderId", venue_order_id)
            if venue_order_id
            else ("origClientOrderId", client_order_id)
        )
        self._write(
            "DELETE",
            (("symbol", _symbol(pair)), id_param),
            action="CANCEL",
            target=target,
            rejects=_REJECT_CODES | {-2013},
        )
        # Ground truth after cancel captures a fill that raced the cancel.
        final_order = self._find_order(pair, venue_order_id, client_order_id)
        if final_order is not None:
            return final_order
        # Fail closed: never synthesize a 0-fill CANCELLED order from an acknowledgement alone.
        raise UncertainVenueSubmissionError(
            f"CANCEL_ACKNOWLEDGED_BUT_STATE_INCONCLUSIVE:{target}"
        )

    def _find_order(
        self, pair: str, venue_order_id: str | None, client_order_id: str | None
    ) -> VenueOrder | None:
        found = self.get_order(pair, venue_order_id) if venue_order_id else None
        if found is None and client_order_id:
            found = self.get_order_by_client_order_id(pair, client_order_id)
        return found

    def _lookup(self, call: Callable[[], VenueOrder], what: str) -> VenueOrder | None:
        # -2013 is "not found OR not yet available": inconclusive, never VenueOrderNotFoundError.
        try:
            return call()
        except VenueReadError as exc:
            logger.warning("IndodaxV2: %s lookup inconclusive: %s", what, exc)
            return None

    def get_order(self, pair: str, venue_order_id: str) -> VenueOrder | None:
        if not venue_order_id:
            return None
        return self._lookup(
            lambda: self._reader.get_order(pair, venue_order_id), f"getOrder({venue_order_id})"
        )

    def get_order_by_client_order_id(self, pair: str, client_order_id: str) -> VenueOrder | None:
        if not client_order_id:
            return None
        return self._lookup(
            lambda: self._reader.get_order_by_client_order_id(pair, client_order_id),
            f"getOrderByClientOrderId({client_order_id})",
        )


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
    """Trading venue for ``INDODAX_API_VERSION`` = v2 (default) | legacy."""

    if _api_version(env) == "v2":
        return IndodaxV2TradingVenue(api_key, secret_key, **kwargs)
    return IndodaxTradingVenue(api_key, secret_key, **kwargs)
