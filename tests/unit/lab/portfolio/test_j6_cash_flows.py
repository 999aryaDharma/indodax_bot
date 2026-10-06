"""J6-3 external cash flows (Risk Policy v1.1, owner-delegated 2026-10-05).

TDD for Task 3.5 slice-2: credited flow = net received after transfer fees;
non-IDR flows need a venue rate at credit time (else UNKNOWN blocks entry);
reconciliation + dedup are mandatory before peak adjustment.
"""

from __future__ import annotations

from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path

import pytest

from indodax_lab.backtest.costs import OrderSide
from indodax_lab.backtest.ledger import Position
from indodax_lab.contracts.decision import SignalIntent
from indodax_lab.portfolio.allocation import (
    AllocationError,
    AllocationPolicy,
    AllocationStore,
    SharedAllocationManager,
)
from indodax_lab.portfolio.constructor import PortfolioState

NOW = datetime(2025, 1, 1, 12, 0, 0, tzinfo=UTC)


def _policy(**overrides: object) -> AllocationPolicy:
    params: dict[str, object] = {
        "policy_id": "test-j6-3",
        "version": "1",
        "max_risk_per_trade": Decimal("4000"),
        "max_global_risk": Decimal("10000"),
        "max_cluster_risk": Decimal("8000"),
        "cluster_pairs": ("btc_idr", "eth_idr", "sol_idr"),
        "max_daily_loss": Decimal("15000"),
        "max_pair_slots": 2,
        "max_pair_exposure_fraction": Decimal("0.80"),
        "max_total_exposure_fraction": Decimal("1.0"),
        "absolute_drawdown_allowance": Decimal("100000"),
        "min_order_notional": Decimal("10000"),
        "is_qualified": True,
        "cash_flow_rule_reviewed": True,
    }
    params.update(overrides)
    return AllocationPolicy(**params)


def _manager(store: AllocationStore | None = None) -> SharedAllocationManager:
    if store is None:
        return SharedAllocationManager(
            active_policy=_policy(), initial_equity=Decimal("500000"), start_time=NOW
        )
    return SharedAllocationManager(
        store=store, active_policy=_policy(),
        initial_equity=Decimal("500000"), start_time=NOW,
    )


def _buy_intent(intent_id: str = "j6-3-buy") -> SignalIntent:
    return SignalIntent(
        intent_id=intent_id,
        decision_ts=NOW,
        pair="btc_idr",
        side=OrderSide.BUY,
        desired_qty=Decimal("0.1"),
        limit_price=Decimal("100000"),
        stop_loss=Decimal("90000"),
        strategy_id="agent-c07",
    )


def _state(cash: str = "500000") -> PortfolioState:
    return PortfolioState(
        valuation_currency="IDR",
        cash_balance=Decimal(cash),
        mark_prices={"btc_idr": Decimal("100000")},
        revision=1,
    )


def _sell_state() -> PortfolioState:
    return PortfolioState(
        valuation_currency="IDR",
        cash_balance=Decimal("400000"),
        positions=(
            Position(
                pair="btc_idr", base_qty=Decimal("0.5"), cost_basis=Decimal("50000")
            ),
        ),
        mark_prices={"btc_idr": Decimal("100000")},
        revision=1,
    )


def test_credited_flow_is_net_of_transfer_fee() -> None:
    """Transfer fees are not equity basis: peak grows by net received only."""
    manager = _manager()
    manager.record_verified_cash_flow(
        flow_id="dep-fee",
        amount=Decimal("100000"),
        transfer_fee=Decimal("2500"),
        timestamp_utc=NOW,
    )
    assert manager.adjusted_peak_equity == Decimal("597500")


def test_duplicate_flow_id_adjusts_peak_once(tmp_path: Path) -> None:
    """Dedup before peak adjust: replaying a flow_id never double-counts."""
    store = AllocationStore(tmp_path / "j6-3-dedup.db")
    manager = _manager(store)
    manager.record_verified_cash_flow(
        flow_id="dep-1", amount=Decimal("100000"), timestamp_utc=NOW
    )
    assert manager.adjusted_peak_equity == Decimal("600000")
    manager.record_verified_cash_flow(
        flow_id="dep-1", amount=Decimal("100000"), timestamp_utc=NOW
    )
    assert manager.adjusted_peak_equity == Decimal("600000")
    assert store.get_total_cash_flows() == Decimal("100000")


def test_negative_transfer_fee_rejected() -> None:
    manager = _manager()
    with pytest.raises(AllocationError, match="CASH_FLOW_FEE_INVALID"):
        manager.record_verified_cash_flow(
            flow_id="dep-bad-fee",
            amount=Decimal("100000"),
            transfer_fee=Decimal("-1"),
            timestamp_utc=NOW,
        )
    assert manager.adjusted_peak_equity == Decimal("500000")


def test_unreconciled_flow_never_adjusts_peak() -> None:
    manager = _manager()
    with pytest.raises(AllocationError, match="CASH_FLOW_UNRECONCILED"):
        manager.record_verified_cash_flow(
            flow_id="dep-unrec",
            amount=Decimal("100000"),
            reconciled=False,
            timestamp_utc=NOW,
        )
    assert manager.adjusted_peak_equity == Decimal("500000")


def test_non_idr_without_valuation_blocks_entry(tmp_path: Path) -> None:
    """No venue rate -> UNKNOWN flow: peak untouched, entries blocked, exits open."""
    store = AllocationStore(tmp_path / "j6-3-unknown.db")
    manager = _manager(store)
    with pytest.raises(AllocationError, match="CASH_FLOW_VALUATION_UNKNOWN"):
        manager.record_verified_cash_flow(
            flow_id="usd-1",
            amount=Decimal("10"),
            currency="USD",
            timestamp_utc=NOW,
        )
    assert manager.adjusted_peak_equity == Decimal("500000")

    res = manager.assess_intent(
        _buy_intent(),
        _state(),
        evaluation_time=NOW,
        estimated_fee_rate=Decimal("0.003"),
        fee_precision=0,
        quantity_precision=4,
    )
    assert res.approved is False
    assert res.reason_code == "CASH_FLOW_VALUATION_UNKNOWN"

    sell = SignalIntent(
        intent_id="j6-3-sell",
        decision_ts=NOW,
        pair="btc_idr",
        side=OrderSide.SELL,
        desired_qty=Decimal("0.1"),
        limit_price=Decimal("100000"),
        stop_loss=None,
        strategy_id="agent-c07",
    )
    sell_res = manager.assess_intent(sell, _sell_state(), evaluation_time=NOW)
    assert sell_res.reason_code != "CASH_FLOW_VALUATION_UNKNOWN"


def test_non_idr_with_valuation_rate_credits_idr(tmp_path: Path) -> None:
    store = AllocationStore(tmp_path / "j6-3-fx.db")
    manager = _manager(store)
    manager.record_verified_cash_flow(
        flow_id="usd-2",
        amount=Decimal("10"),
        currency="USD",
        valuation_rate=Decimal("16000"),
        timestamp_utc=NOW,
    )
    assert manager.adjusted_peak_equity == Decimal("660000")
    res = manager.assess_intent(
        _buy_intent(),
        _state(),
        evaluation_time=NOW,
        estimated_fee_rate=Decimal("0.003"),
        fee_precision=0,
        quantity_precision=4,
    )
    assert res.reason_code != "CASH_FLOW_VALUATION_UNKNOWN"


def test_resolve_unknown_cash_flow_unblocks_entry(tmp_path: Path) -> None:
    store = AllocationStore(tmp_path / "j6-3-resolve.db")
    manager = _manager(store)
    with pytest.raises(AllocationError, match="CASH_FLOW_VALUATION_UNKNOWN"):
        manager.record_verified_cash_flow(
            flow_id="usd-3", amount=Decimal("10"), currency="USD", timestamp_utc=NOW
        )
    manager.resolve_cash_flow_valuation("usd-3", Decimal("16000"))
    assert manager.adjusted_peak_equity == Decimal("660000")
    res = manager.assess_intent(
        _buy_intent(),
        _state(),
        evaluation_time=NOW,
        estimated_fee_rate=Decimal("0.003"),
        fee_precision=0,
        quantity_precision=4,
    )
    assert res.reason_code != "CASH_FLOW_VALUATION_UNKNOWN"


def test_unknown_cash_flow_survives_restart(tmp_path: Path) -> None:
    db_path = tmp_path / "j6-3-restart.db"
    manager = _manager(AllocationStore(db_path))
    with pytest.raises(AllocationError, match="CASH_FLOW_VALUATION_UNKNOWN"):
        manager.record_verified_cash_flow(
            flow_id="usd-4", amount=Decimal("10"), currency="USD", timestamp_utc=NOW
        )
    restarted = SharedAllocationManager(
        store=AllocationStore(db_path), start_time=NOW
    )
    res = restarted.assess_intent(
        _buy_intent(),
        _state(),
        evaluation_time=NOW,
        estimated_fee_rate=Decimal("0.003"),
        fee_precision=0,
        quantity_precision=4,
    )
    assert res.approved is False
    assert res.reason_code == "CASH_FLOW_VALUATION_UNKNOWN"
