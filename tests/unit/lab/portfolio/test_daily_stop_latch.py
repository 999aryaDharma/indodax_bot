"""J6-2 daily-stop latch (Risk Policy v1.1, owner-delegated 2026-10-05).

TDD for Task 3.5 slice-1: the daily-stop latch opens ONLY by explicit
operator approval (healthy reconciliation + zero UNKNOWN + next UTC day).
Silent auto-reset is rejected. J6-4 deterministic ordering is locked.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from decimal import Decimal
from pathlib import Path

import pytest

from indodax_lab.backtest.costs import OrderSide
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
        "policy_id": "test-daily-latch",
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


def _state(cash: str) -> PortfolioState:
    return PortfolioState(
        valuation_currency="IDR",
        cash_balance=Decimal(cash),
        mark_prices={"btc_idr": Decimal("100000")},
        revision=1,
    )


def _intent(
    strategy_id: str = "agent-c07",
    intent_id: str = "intent-1",
    qty: str = "0.1",
    side: OrderSide = OrderSide.BUY,
) -> SignalIntent:
    return SignalIntent(
        intent_id=intent_id,
        decision_ts=NOW,
        pair="btc_idr",
        side=side,
        desired_qty=Decimal(qty),
        limit_price=Decimal("100000"),
        stop_loss=Decimal("90000"),
        strategy_id=strategy_id,
    )


def _breached_manager() -> SharedAllocationManager:
    manager = SharedAllocationManager(
        active_policy=_policy(), initial_equity=Decimal("500000"), start_time=NOW
    )
    report = manager.evaluate_portfolio(_state("470000"), evaluation_time=NOW)
    assert report.is_daily_loss_breached is True
    return manager


def test_daily_breach_latches_and_blocks_entries() -> None:
    manager = _breached_manager()
    assert manager.daily_stop_latched is True

    res = manager.assess_intent(_intent(), _state("470000"), evaluation_time=NOW)
    assert res.approved is False
    assert res.reason_code == "DAILY_STOP_LATCHED"


def test_daily_latch_survives_next_day_without_approval() -> None:
    """J6-2: date roll never silently opens the latch."""
    manager = _breached_manager()
    next_day = NOW + timedelta(days=1)
    report = manager.evaluate_portfolio(_state("500000"), evaluation_time=next_day)
    assert manager.daily_start_date == next_day.date()
    assert report.daily_stop_latched is True
    assert manager.daily_stop_latched is True
    res = manager.assess_intent(_intent(), _state("500000"), evaluation_time=next_day)
    assert res.approved is False
    assert res.reason_code == "DAILY_STOP_LATCHED"


def test_daily_reset_requires_explicit_approval() -> None:
    manager = _breached_manager()
    next_day = NOW + timedelta(days=1)

    with pytest.raises(AllocationError, match="DAILY_RESET_RECONCILIATION_UNHEALTHY"):
        manager.approve_daily_stop_reset(
            reconciliation_healthy=False,
            unknown_count=0,
            approval_ref="op-1",
            as_of=next_day,
        )
    with pytest.raises(AllocationError, match="DAILY_RESET_UNKNOWN_PRESENT"):
        manager.approve_daily_stop_reset(
            reconciliation_healthy=True,
            unknown_count=2,
            approval_ref="op-1",
            as_of=next_day,
        )
    with pytest.raises(AllocationError, match="DAILY_RESET_SAME_DAY"):
        manager.approve_daily_stop_reset(
            reconciliation_healthy=True,
            unknown_count=0,
            approval_ref="op-1",
            as_of=NOW,
        )
    with pytest.raises(AllocationError, match="DAILY_RESET_APPROVAL_REF_REQUIRED"):
        manager.approve_daily_stop_reset(
            reconciliation_healthy=True,
            unknown_count=0,
            approval_ref="  ",
            as_of=next_day,
        )
    assert manager.daily_stop_latched is True

    manager.approve_daily_stop_reset(
        reconciliation_healthy=True,
        unknown_count=0,
        approval_ref="op-1",
        as_of=next_day,
    )
    assert manager.daily_stop_latched is False


def test_daily_latch_survives_restart(tmp_path: Path) -> None:
    db_path = tmp_path / "allocation.db"
    store = AllocationStore(db_path)
    manager = SharedAllocationManager(
        store=store, active_policy=_policy(),
        initial_equity=Decimal("500000"), start_time=NOW,
    )
    manager.evaluate_portfolio(_state("470000"), evaluation_time=NOW)
    assert manager.daily_stop_latched is True

    restarted = SharedAllocationManager(
        store=AllocationStore(db_path), start_time=NOW,
    )
    assert restarted.daily_stop_latched is True
    res = restarted.assess_intent(_intent(), _state("470000"), evaluation_time=NOW)
    assert res.approved is False
    assert res.reason_code == "DAILY_STOP_LATCHED"


def test_resume_refused_while_daily_latched() -> None:
    manager = _breached_manager()
    with pytest.raises(AllocationError, match="DAILY_STOP_LATCHED"):
        manager.resume_trading()


def test_deterministic_contention_order_locked() -> None:
    """J6-4: policy priority, then strategy id, then intent id — replay stable."""
    state = PortfolioState(
        valuation_currency="IDR",
        cash_balance=Decimal("30000"),
        mark_prices={"btc_idr": Decimal("100000"), "eth_idr": Decimal("100000")},
        revision=1,
    )
    policy = _policy(strategy_priorities={"strat-a": 10, "strat-b": 5})
    first = SharedAllocationManager(
        active_policy=policy, initial_equity=Decimal("30000"), start_time=NOW
    )
    second = SharedAllocationManager(
        active_policy=policy, initial_equity=Decimal("30000"), start_time=NOW
    )
    intents = [
        _intent(strategy_id="strat-b", intent_id="b-1"),
        _intent(strategy_id="strat-a", intent_id="a-1"),
    ]
    kwargs = {
        "evaluation_time": NOW,
        "estimated_fee_rate": Decimal("0.003"),
        "fee_precision": 0,
        "quantity_precision": 4,
    }
    seq_first = [a.intent_id for a in first.allocate_batch(intents, state, **kwargs)[0]]
    seq_second = [a.intent_id for a in second.allocate_batch(intents, state, **kwargs)[0]]
    assert seq_first == seq_second
    assert seq_first[0] == "a-1"


def test_exits_stay_eligible_while_latched() -> None:
    """Latch is no-new-entry: SELL (position reduction) is not blocked."""
    from indodax_lab.backtest.ledger import Position

    manager = _breached_manager()
    state = PortfolioState(
        valuation_currency="IDR",
        cash_balance=Decimal("400000"),
        positions=(Position(pair="btc_idr", base_qty=Decimal("0.5"),
                            cost_basis=Decimal("50000")),),
        mark_prices={"btc_idr": Decimal("100000")},
        revision=1,
    )
    res = manager.assess_intent(
        _intent(side=OrderSide.SELL), state, evaluation_time=NOW
    )
    assert res.reason_code != "DAILY_STOP_LATCHED"


def test_reset_rejects_naive_time() -> None:
    """The 'next UTC day' contract needs tz-aware UTC, not naive time."""
    manager = _breached_manager()
    with pytest.raises(AllocationError, match="DAILY_RESET_NON_UTC_TIME"):
        manager.approve_daily_stop_reset(
            reconciliation_healthy=True,
            unknown_count=0,
            approval_ref="op-1",
            as_of=datetime(2025, 1, 2, 12, 0, 0),
        )
    assert manager.daily_stop_latched is True
