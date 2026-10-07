"""J6-5 entry TTL / TIF / emergency exit (Risk Policy v1.1, 2026-10-05).

TDD for Task 3.5 slice-2: entry limit TTL 900s (v1.2; was 120s) unfilled -> cancel with no
automatic reprice (a reprice is a new proposal); TIF entry is GTC
(limit-first, no market chasing); emergency market exit needs explicit
approval and otherwise fails closed.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from unittest.mock import MagicMock

import pytest
from pydantic import ValidationError

from indodax_lab.backtest.costs import OrderSide
from indodax_lab.execution.entry_ttl import (
    ENTRY_LIMIT_TTL_SECONDS,
    ENTRY_PRICE_TOLERANCE,
    authorize_emergency_market_exit,
    check_entry_price_drift,
    is_entry_expired,
    resolve_expired_entry,
)
from indodax_lab.execution.indodax_trading import IndodaxTradingVenue
from indodax_lab.execution.oms import OmsOrder, OmsOrderState, OmsStateMachine
from indodax_lab.execution.oms_store import OmsStore
from indodax_lab.execution.order_router import OrderRouter

_T0 = datetime(2025, 1, 1, 12, 0, 0, tzinfo=UTC)


def _entry(internal_id: str = "entry-1", created_at: datetime = _T0) -> OmsOrder:
    return OmsStateMachine.create(
        internal_order_id=internal_id,
        client_order_id="c-entry-1",
        pair="btc_idr",
        side=OrderSide.BUY,
        desired_qty=Decimal("0.1"),
        created_at=created_at,
        limit_price=Decimal("100000"),
        order_type="limit",
        time_in_force="GTC",
    )


def test_entry_limit_ttl_is_900_seconds() -> None:
    """J6-5 v1.2 (P): unfilled entry limit expires after 15 minutes."""
    assert ENTRY_LIMIT_TTL_SECONDS == 900


def test_entry_ttl_boundary() -> None:
    assert is_entry_expired(_T0, _T0 + timedelta(seconds=899)) is False
    assert is_entry_expired(_T0, _T0 + timedelta(seconds=900)) is True
    assert is_entry_expired(_T0, _T0 + timedelta(seconds=901)) is True


def test_entry_price_tolerance_is_0_3_percent() -> None:
    """J6-5 v1.2: reject submit when best ask drifted > 0.3% from proposal."""
    assert ENTRY_PRICE_TOLERANCE == Decimal("0.003")
    check_entry_price_drift(Decimal("100000"), Decimal("100300"))  # exactly 0.3%
    check_entry_price_drift(Decimal("100000"), Decimal("99000"))  # cheaper: allowed
    with pytest.raises(ValueError, match="ENTRY_PRICE_DRIFT"):
        check_entry_price_drift(Decimal("100000"), Decimal("100301"))


def test_entry_price_drift_fails_closed_without_reference() -> None:
    with pytest.raises(ValueError, match="ENTRY_PRICE_REFERENCE_UNAVAILABLE"):
        check_entry_price_drift(Decimal("100000"), None)
    with pytest.raises(ValueError, match="ENTRY_PRICE_REFERENCE_UNAVAILABLE"):
        check_entry_price_drift(Decimal("100000"), Decimal("0"))


def test_expired_entry_resolves_to_cancel_never_reprice() -> None:
    """Expired entry -> cancel. Reprice is a new proposal, never an edit."""
    assert resolve_expired_entry(_T0, _T0 + timedelta(seconds=1000)) == "CANCEL"
    assert resolve_expired_entry(_T0, _T0 + timedelta(seconds=10)) == "HOLD"
    assert not hasattr(resolve_expired_entry, "reprice")
    import indodax_lab.execution.entry_ttl as entry_ttl

    assert not hasattr(entry_ttl, "reprice_entry")
    order = _entry()
    with pytest.raises(ValidationError):
        order.limit_price = Decimal("99999")  # frozen snapshot: no in-place reprice


def test_entry_requires_limit_gtc_no_http_on_violation(tmp_path: Path) -> None:
    """TIF entry is GTC limit-first; violations fail before any HTTP call."""
    mock_session = MagicMock()
    venue = IndodaxTradingVenue(
        api_key="test_api_key", secret_key="test_secret_key", http_session=mock_session
    )
    market = OmsOrder(
        internal_order_id="mkt-1",
        client_order_id="c-mkt-1",
        pair="btc_idr",
        side=OrderSide.BUY,
        desired_qty=Decimal("0.1"),
        limit_price=None,
        order_type="market",
        time_in_force="GTC",
        state=OmsOrderState.NEW,
        created_at=_T0,
        updated_at=_T0,
    )
    with pytest.raises(ValueError, match="UNSUPPORTED_ORDER_SEMANTICS"):
        venue.submit_order(market)
    assert mock_session.post.call_count == 0

    ioc = _entry("entry-ioc").model_copy(update={"time_in_force": "IOC"})
    with pytest.raises(ValueError, match="UNSUPPORTED_ORDER_SEMANTICS"):
        venue.submit_order(ioc)
    assert mock_session.post.call_count == 0

    router = OrderRouter(
        oms_store=OmsStore(tmp_path / "j6-5.db"),
        venue=MagicMock(),
        enforce_production_semantics=True,
    )
    with pytest.raises(ValueError, match="UNSUPPORTED_ORDER_SEMANTICS"):
        router.submit_order(ioc)


def test_router_refuses_stale_entry_before_any_venue_touch(tmp_path: Path) -> None:
    """Wiring (review #2): TTL expired at submit time fails closed, SELL passes."""
    from indodax_lab.execution.fake_venue import DeterministicFakeVenue
    from indodax_lab.execution.oms_store import OmsStore
    from indodax_lab.execution.order_router import OrderRouter

    venue = DeterministicFakeVenue()
    router = OrderRouter(oms_store=OmsStore(tmp_path / "ttl.db"), venue=venue)
    stale = _entry("entry-stale", created_at=_T0)
    with pytest.raises(ValueError, match="ENTRY_TTL_EXPIRED"):
        router.submit_order(stale, now=_T0 + timedelta(seconds=901))
    fresh = _entry("entry-fresh", created_at=_T0)
    router.oms_store.create_order(fresh, event_id="evt-ttl-fresh")
    submitted = router.submit_order(fresh, now=_T0 + timedelta(seconds=10))
    assert submitted.state != OmsOrderState.NEW
    assert len(venue.orders_by_client_id) == 1


def test_emergency_market_exit_requires_explicit_approval() -> None:
    """Fail-closed: no approval -> no market exit, only cancel + manual."""
    with pytest.raises(
        PermissionError, match="EMERGENCY_MARKET_EXIT_REQUIRES_APPROVAL"
    ):
        authorize_emergency_market_exit(approved=False, operator_ref="op-1")
    with pytest.raises(
        PermissionError, match="EMERGENCY_MARKET_EXIT_REQUIRES_APPROVAL"
    ):
        authorize_emergency_market_exit(approved=True, operator_ref="  ")
    grant = authorize_emergency_market_exit(
        approved=True, operator_ref="op-1", reason="venue outage hedge"
    )
    assert grant.operator_ref == "op-1"
