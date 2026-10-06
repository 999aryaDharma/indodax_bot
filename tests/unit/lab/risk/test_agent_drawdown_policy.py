"""J6-8 per-agent drawdown/retirement policy (Risk Policy v1.1) — RED."""

from __future__ import annotations

from decimal import Decimal

import pytest

from indodax_lab.risk.agent_drawdown_policy import (
    AGENT_DRAWDOWN_ALLOWANCE_IDR,
    FULL_RETIREMENT_REQUIRES_APPROVAL,
    RETURN_TO_SHADOW_CONSECUTIVE_MONTHS,
    ROLLING_WINDOW_TRADES,
    SLIPPAGE_REVIEW_MULTIPLE,
    ClosedTrade,
    exceeds_allowance,
    full_retirement_needs_approval,
    rolling_30_diagnostic,
    should_return_to_shadow,
)


def _trade(pnl: str, modelled: str = "100", observed: str = "100") -> ClosedTrade:
    return ClosedTrade(
        net_pnl_idr=Decimal(pnl),
        modelled_slippage_idr=Decimal(modelled),
        observed_slippage_idr=Decimal(observed),
    )


def test_allowance_is_idr_30000() -> None:
    assert AGENT_DRAWDOWN_ALLOWANCE_IDR == Decimal("30000")


def test_rolling_window_is_30() -> None:
    assert ROLLING_WINDOW_TRADES == 30


def test_exceeds_allowance_boundary() -> None:
    assert exceeds_allowance(Decimal("-30000")) is False
    assert exceeds_allowance(Decimal("-30001")) is True
    assert exceeds_allowance(Decimal("0")) is False


def test_rolling_diagnostic_net_expectancy() -> None:
    trades = [_trade("1000") for _ in range(30)]
    diag = rolling_30_diagnostic(trades)
    assert diag.trade_count == 30
    assert diag.is_complete is True
    assert diag.net_expectancy_idr == Decimal("1000")


def test_rolling_diagnostic_uses_last_30_only() -> None:
    trades = [_trade("-5000") for _ in range(10)] + [_trade("1000") for _ in range(30)]
    diag = rolling_30_diagnostic(trades)
    assert diag.trade_count == 30
    assert diag.net_expectancy_idr == Decimal("1000")


def test_rolling_diagnostic_incomplete_window() -> None:
    diag = rolling_30_diagnostic([_trade("100") for _ in range(5)])
    assert diag.trade_count == 5
    assert diag.is_complete is False


def test_slippage_review_flag_above_2x_model() -> None:
    assert SLIPPAGE_REVIEW_MULTIPLE == Decimal("2")
    trades = [_trade("100", modelled="100", observed="250") for _ in range(30)]
    diag = rolling_30_diagnostic(trades)
    assert diag.slippage_review_flag is True
    assert "SLIPPAGE_ABOVE_2X_MODEL" in diag.reasons


def test_slippage_no_flag_at_or_below_2x() -> None:
    trades = [_trade("100", modelled="100", observed="200") for _ in range(30)]
    assert rolling_30_diagnostic(trades).slippage_review_flag is False


def test_return_to_shadow_two_negative_months_and_negative_expectancy() -> None:
    trades = [_trade("-100") for _ in range(30)]
    diag = rolling_30_diagnostic(trades)
    decision = should_return_to_shadow([Decimal("-5000"), Decimal("-7000")], diag)
    assert decision.should_return is True


def test_return_to_shadow_needs_two_consecutive_negative_months() -> None:
    trades = [_trade("-100") for _ in range(30)]
    diag = rolling_30_diagnostic(trades)
    assert should_return_to_shadow([Decimal("5000"), Decimal("-7000")], diag).should_return is False
    assert should_return_to_shadow([Decimal("-7000")], diag).should_return is False


def test_return_to_shadow_needs_negative_expectancy() -> None:
    trades = [_trade("100") for _ in range(30)]
    diag = rolling_30_diagnostic(trades)
    decision = should_return_to_shadow([Decimal("-5000"), Decimal("-7000")], diag)
    assert decision.should_return is False


def test_return_to_shadow_needs_complete_window() -> None:
    diag = rolling_30_diagnostic([_trade("-100") for _ in range(5)])
    decision = should_return_to_shadow([Decimal("-5000"), Decimal("-7000")], diag)
    assert decision.should_return is False


def test_return_to_shadow_threshold_constant() -> None:
    assert RETURN_TO_SHADOW_CONSECUTIVE_MONTHS == 2


def test_full_retirement_always_needs_approval() -> None:
    assert FULL_RETIREMENT_REQUIRES_APPROVAL is True
    assert full_retirement_needs_approval() is True
    with pytest.raises(ValueError, match="APPROVAL_REQUIRED"):
        from indodax_lab.risk.agent_drawdown_policy import request_full_retirement

        request_full_retirement("agent-1", approval_ref=None)


def test_full_retirement_with_approval_returns_receipt() -> None:
    from indodax_lab.risk.agent_drawdown_policy import request_full_retirement

    receipt = request_full_retirement("agent-1", approval_ref="op-approval-7")
    assert receipt.agent_id == "agent-1"
    assert receipt.approval_ref == "op-approval-7"


def test_calibration_hit_rate_reported() -> None:
    trades = [
        ClosedTrade(
            net_pnl_idr=Decimal("500"),
            modelled_slippage_idr=Decimal("10"),
            observed_slippage_idr=Decimal("10"),
            predicted_win=True,
        ),
        ClosedTrade(
            net_pnl_idr=Decimal("-500"),
            modelled_slippage_idr=Decimal("10"),
            observed_slippage_idr=Decimal("10"),
            predicted_win=True,
        ),
    ] * 15
    diag = rolling_30_diagnostic(trades)
    assert diag.calibration_hit_rate == pytest.approx(0.5)


def test_calibration_none_without_predictions() -> None:
    diag = rolling_30_diagnostic([_trade("100") for _ in range(30)])
    assert diag.calibration_hit_rate is None
