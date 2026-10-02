from decimal import Decimal

from indodax_lab.evaluation.trade_metrics import compute_gross_metrics


def trades(*pnls: str) -> list[dict]:
    return [{"realized_pnl": value} for value in pnls]


def test_gross_metrics_from_closed_trades_use_decimal_and_say_gross() -> None:
    m = compute_gross_metrics(trades("100", "-50", "30"), "1000")
    assert m["basis"] == "GROSS"
    assert m["gross_pnl"]["value"] == "80"
    assert Decimal(m["gross_return"]["value"]) == Decimal("0.08")
    assert m["closed_trades"] == 3
    assert Decimal(m["win_rate"]["value"]) == Decimal(2) / Decimal(3)
    assert Decimal(m["profit_factor"]["value"]) == Decimal("2.6")


def test_max_drawdown_is_measured_on_the_realized_equity_curve() -> None:
    m = compute_gross_metrics(trades("100", "-200", "50"), "1000")
    # equity 1100 -> 900 -> 950; peak 1100; trough 900
    assert Decimal(m["max_drawdown"]["value"]) == Decimal(200) / Decimal(1100)


def test_fees_and_sharpe_are_unavailable_never_estimated() -> None:
    m = compute_gross_metrics(trades("10"), "1000")
    assert m["fees"]["status"] == "UNAVAILABLE"
    assert m["sharpe"]["status"] == "UNAVAILABLE"


def test_no_closed_trades_reports_unavailable_ratios() -> None:
    m = compute_gross_metrics([], "1000")
    assert m["closed_trades"] == 0
    assert m["gross_return"]["status"] == "UNAVAILABLE"
    assert m["win_rate"]["status"] == "UNAVAILABLE"


def test_all_winners_leave_profit_factor_unavailable() -> None:
    m = compute_gross_metrics(trades("5", "7"), "1000")
    assert m["profit_factor"]["status"] == "UNAVAILABLE"
    assert m["avg_loss"]["status"] == "UNAVAILABLE"


def _trade(pnl: str) -> dict:
    return {"realized_pnl": pnl, "qty": "1", "buy_price": "1000", "sell_price": "1100"}


def test_net_metrics_appear_only_with_verified_rates_and_are_labelled_estimates() -> None:
    fees = {"buy_rate": "0.002", "sell_rate": "0.002", "schedule_id": "sched"}
    m = compute_gross_metrics([_trade("100")], "10000", fees)
    assert m["basis"] == "GROSS_AND_NET"
    assert Decimal(m["fees"]["value"]) == Decimal("4.2")  # 1000*0.002 + 1100*0.002
    assert Decimal(m["net_pnl"]["value"]) == Decimal("95.8")
    assert m["net_return"]["status"] == "ESTIMATED"
    assert "not point-in-time" in m["net_return"]["reason"]


def test_a_blocked_fee_schedule_keeps_net_unavailable_with_the_reason() -> None:
    m = compute_gross_metrics([_trade("100")], "10000", {"blocked": "COST_SCHEDULE_NOT_VERIFIED:x"})
    assert m["fees"]["status"] == "UNAVAILABLE"
    assert m["fees"]["reason"] == "COST_SCHEDULE_NOT_VERIFIED:x"
    assert "net_return" not in m
