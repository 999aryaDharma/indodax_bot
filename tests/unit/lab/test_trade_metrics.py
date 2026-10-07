from decimal import Decimal

from indodax_lab.evaluation.trade_metrics import compute_gross_metrics, realized_equity_curve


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


# -- Sharpe from the timestamped realized-equity curve ---------------------------------------


def _timed(pnl: str, day: int, month: int = 1) -> dict:
    return {
        "realized_pnl": pnl, "qty": "1", "buy_price": "1000", "sell_price": "1100",
        "opened_at": f"2025-{month:02d}-{max(day - 1, 1):02d}T00:00:00+00:00",
        "closed_at": f"2025-{month:02d}-{day:02d}T12:00:00+00:00",
    }


WINDOW_60 = {"start": "2025-01-01T00:00:00+00:00", "end": "2025-03-01T00:00:00+00:00"}


def test_sharpe_is_the_annualized_ratio_of_daily_realized_returns_and_says_how() -> None:
    import math

    trades_ = [_timed("100", 3), _timed("-40", 10), _timed("60", 11), _timed("-20", 20)]
    m = compute_gross_metrics(trades_, "10000", window=WINDOW_60)
    assert m["sharpe"]["status"] == "AVAILABLE"
    # independent computation: equity compounds day by day over 60 UTC days (Jan 1 .. Mar 1)
    pnl_by_day = {"2025-01-03": 100.0, "2025-01-10": -40.0, "2025-01-11": 60.0, "2025-01-20": -20.0}
    equity, returns = 10000.0, []
    import datetime as dt

    day = dt.date(2025, 1, 1)
    while day <= dt.date(2025, 3, 1):
        pnl = pnl_by_day.get(day.isoformat(), 0.0)
        returns.append(pnl / equity)
        equity += pnl
        day += dt.timedelta(days=1)
    mean = sum(returns) / len(returns)
    var = sum((r - mean) ** 2 for r in returns) / (len(returns) - 1)
    expected = mean / math.sqrt(var) * math.sqrt(365)
    assert math.isclose(float(m["sharpe"]["value"]), expected, rel_tol=1e-9)
    assert "daily" in m["sharpe"]["reason"] and "gross" in m["sharpe"]["reason"].lower()


def test_sharpe_needs_timestamps_a_window_and_enough_days() -> None:
    assert compute_gross_metrics([_trade("10")], "1000", window=WINDOW_60)["sharpe"]["status"] == "UNAVAILABLE"
    no_window = compute_gross_metrics([_timed("10", 3)], "1000")
    assert no_window["sharpe"]["status"] == "UNAVAILABLE"
    short = {"start": "2025-01-01T00:00:00+00:00", "end": "2025-01-20T00:00:00+00:00"}
    m = compute_gross_metrics([_timed("10", 3)], "1000", window=short)
    assert m["sharpe"]["status"] == "UNAVAILABLE" and "30" in m["sharpe"]["reason"]


def test_a_flat_equity_curve_has_no_sharpe() -> None:
    m = compute_gross_metrics([_timed("0", 3)], "1000", window=WINDOW_60)
    assert m["sharpe"]["status"] == "UNAVAILABLE" and "variance" in m["sharpe"]["reason"]


def test_a_trade_closed_outside_the_window_is_refused_not_clipped() -> None:
    late = {**_timed("10", 3), "closed_at": "2025-06-01T00:00:00+00:00"}
    m = compute_gross_metrics([late], "1000", window=WINDOW_60)
    assert m["sharpe"]["status"] == "UNAVAILABLE" and "outside" in m["sharpe"]["reason"]


# -- Realized-equity curve for the Compare panel -------------------------------------------

CURVE_WINDOW = {"start": "2025-01-01T00:00:00+00:00", "end": "2025-01-05T00:00:00+00:00"}


def test_equity_curve_compounds_daily_pnl_over_the_window_and_says_gross() -> None:
    curve = realized_equity_curve([_timed("100", 2), _timed("-40", 4)], "1000", CURVE_WINDOW)
    assert curve["status"] == "AVAILABLE"
    assert [p["at"] for p in curve["points"]] == [
        "2025-01-01", "2025-01-02", "2025-01-03", "2025-01-04", "2025-01-05",
    ]
    assert [p["equity"] for p in curve["points"]] == ["1000", "1100", "1100", "1060", "1060"]
    assert "gross" in curve["reason"].lower()


def test_equity_curve_needs_timestamps_a_window_and_a_positive_capital() -> None:
    assert realized_equity_curve([_trade("10")], "1000", CURVE_WINDOW)["status"] == "UNAVAILABLE"
    assert realized_equity_curve([_timed("10", 2)], "1000", None)["status"] == "UNAVAILABLE"
    assert realized_equity_curve([_timed("10", 2)], "0", CURVE_WINDOW)["status"] == "UNAVAILABLE"


def test_equity_curve_refuses_a_trade_closed_outside_the_window() -> None:
    late = {**_timed("10", 2), "closed_at": "2025-06-01T00:00:00+00:00"}
    curve = realized_equity_curve([late], "1000", CURVE_WINDOW)
    assert curve["status"] == "UNAVAILABLE" and "outside" in curve["reason"]


def test_equity_curve_with_no_closed_trades_is_a_flat_line_at_capital() -> None:
    curve = realized_equity_curve([], "1000", CURVE_WINDOW)
    assert curve["status"] == "AVAILABLE"
    assert [p["equity"] for p in curve["points"]] == ["1000"] * 5


# -- Net Sharpe (D3): only with a verified schedule, labelled an estimate -------------------


def test_net_sharpe_subtracts_each_trades_fees_and_is_labelled_estimated() -> None:
    import datetime as dt
    import math

    fees = {"buy_rate": "0.002", "sell_rate": "0.003", "schedule_id": "sched"}
    trades_ = [_timed("100", 3), _timed("-40", 10), _timed("60", 11), _timed("-20", 20)]
    m = compute_gross_metrics(trades_, "10000", fees, window=WINDOW_60)
    assert m["sharpe"]["status"] == "AVAILABLE"  # gross value is untouched
    net = m["sharpe_net"]
    assert net["status"] == "ESTIMATED"
    assert "not point-in-time" in net["reason"] and "net of fees" in net["reason"]
    fee_per_trade = 1 * 1000 * 0.002 + 1 * 1100 * 0.003  # 5.3
    pnl_by_day = {
        dt.date(2025, 1, 3): 100.0 - fee_per_trade,
        dt.date(2025, 1, 10): -40.0 - fee_per_trade,
        dt.date(2025, 1, 11): 60.0 - fee_per_trade,
        dt.date(2025, 1, 20): -20.0 - fee_per_trade,
    }
    equity, returns, day = 10000.0, [], dt.date(2025, 1, 1)
    while day <= dt.date(2025, 3, 1):
        pnl = pnl_by_day.get(day, 0.0)
        returns.append(pnl / equity)
        equity += pnl
        day += dt.timedelta(days=1)
    mean = sum(returns) / len(returns)
    var = sum((r - mean) ** 2 for r in returns) / (len(returns) - 1)
    assert math.isclose(float(net["value"]), mean / math.sqrt(var) * math.sqrt(365), rel_tol=1e-9)
    assert float(net["value"]) < float(m["sharpe"]["value"])


def test_net_sharpe_is_unavailable_without_a_verified_schedule() -> None:
    trades_ = [_timed("100", 3), _timed("-40", 10)]
    gross_only = compute_gross_metrics(trades_, "10000", window=WINDOW_60)
    assert gross_only["sharpe_net"]["status"] == "UNAVAILABLE"
    assert gross_only["sharpe_net"]["value"] is None
    blocked = compute_gross_metrics(
        trades_, "10000", {"blocked": "COST_SCHEDULE_NOT_VERIFIED:x"}, window=WINDOW_60
    )
    assert blocked["sharpe_net"]["reason"] == "COST_SCHEDULE_NOT_VERIFIED:x"


def test_net_sharpe_keeps_the_window_rules() -> None:
    fees = {"buy_rate": "0.002", "sell_rate": "0.002", "schedule_id": "sched"}
    m = compute_gross_metrics([_timed("10", 3)], "10000", fees, window=WINDOW_60)
    # a single day of trades leaves zero-variance? no: other days are zero returns, so variance > 0
    assert m["sharpe_net"]["status"] == "ESTIMATED"
    short = {"start": "2025-01-01T00:00:00+00:00", "end": "2025-01-10T00:00:00+00:00"}
    s = compute_gross_metrics([_timed("10", 3)], "10000", fees, window=short)
    assert s["sharpe_net"]["status"] == "UNAVAILABLE" and "30" in s["sharpe_net"]["reason"]
