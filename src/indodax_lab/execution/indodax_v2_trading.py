"""Indodax Trade API v2 write venue: limit/GTC submit and cancel (CR-20261215, PM-11).

Imported lazily by ``indodax_v2.make_trading_venue`` so read-only processes never load it.
It exposes only order placement and cancellation; there is no other balance-moving capability.
"""

from __future__ import annotations

import logging
from collections.abc import Callable, Mapping, Sequence
from datetime import UTC, datetime
from decimal import Decimal
from typing import Any

import requests

from indodax_lab.backtest.costs import OrderSide
from indodax_lab.execution.indodax_readonly import (
    VenueOrder,
    VenueProtocolError,
    VenueReadError,
    _symbol,
)
from indodax_lab.execution.indodax_trading import IndodaxTradingVenue
from indodax_lab.execution.indodax_v2 import (
    _REJECT_CODES,
    IndodaxV2ReadClient,
    _canonical_order_id,
    _error_text,
    _row,
)
from indodax_lab.execution.oms import OmsOrder
from indodax_lab.execution.venue import UncertainVenueSubmissionError, VenueRejectError

logger = logging.getLogger("indodax_v2")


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
        method, url, headers, body = reader._signed_request(method, "/api/v2/order", params)
        try:
            resp = reader._session.request(
                method, url, headers=dict(headers), data=body, timeout=reader.timeout_seconds,
                allow_redirects=False,  # a followed redirect turns the POST into a body-less GET
            )
        except requests.Timeout as exc:
            logger.error("IndodaxV2: timeout during %s for %s", action, target)
            raise UncertainVenueSubmissionError(f"{action}_TIMEOUT:{target}") from exc
        except requests.RequestException as exc:
            logger.error("IndodaxV2: transport error during %s for %s: %s", action, target, exc)
            raise UncertainVenueSubmissionError(f"{action}_TRANSPORT_ERROR:{target}") from exc

        status = resp.status_code
        if 300 <= status < 400:
            logger.error("IndodaxV2: HTTP %d redirect during %s for %s", status, action, target)
            raise UncertainVenueSubmissionError(f"{action}_REDIRECT_{status}:{target}")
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
            msg = _error_text(data)[:200]
            if code_int in rejects:
                raise VenueRejectError(f"{action}_REJECT:{code_int}:{msg}")
            logger.error("IndodaxV2: HTTP %d code=%s during %s: %s", status, code, action, msg)
            raise UncertainVenueSubmissionError(
                f"{action}_HTTP_ERROR_{status}:code={code_int}:{target}:{msg}"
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
        # ValueError (invalid pair) is inconclusive too: the legacy venue never raised from here.
        try:
            return call()
        except (VenueReadError, ValueError) as exc:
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
