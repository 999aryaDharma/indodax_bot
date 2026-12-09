"""A finished backtest's detail: prices, trades with fees, gate call per entry; nothing guessed."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from decimal import Decimal

from indodax_lab.evaluation.backtest_detail import build_backtest_detail, price_series

T0 = datetime(2025, 1, 1, 1, tzinfo=UTC)


def candles(n: int) -> list[tuple[datetime, Decimal, Decimal, Decimal]]:
    return [
        (T0 + timedelta(hours=i), Decimal(100 + i), Decimal(99 + i), Decimal(102 + i))
        for i in range(n)
    ]


def report() -> dict:
    return {
        "window_start": T0.isoformat(),
        "window_end": (T0 + timedelta(hours=9)).isoformat(),
        "closed_trades": [
            {  # pydantic JSON writes UTC as Z: it must still find the gate call at that bar
                "pair": "btc_idr", "qty": "2", "buy_price": "102", "sell_price": "105",
                "realized_pnl": "6", "opened_at": "2025-01-01T03:00:00Z",
                "closed_at": "2025-01-01T06:00:00Z",
            },
        ],
        "open_orders": [{"pair": "btc_idr", "open_qty": "1", "price": "108"}],
    }


ARTIFACT = {
    "children": [
        {
            "pair": "btc_idr",
            "evidence": {
                "gate_audit": [
                    # evt_<pair>_3 is the 3rd candle, closing at 03:00
                    {"event_id": "evt_btc_idr_3", "passed": True, "probability": 0.61,
                     "threshold": 0.4, "reason": None},
                    {"event_id": "evt_btc_idr_5", "passed": False, "probability": 0.2,
                     "threshold": 0.4, "reason": "VETOED"},
                    {"event_id": "evt_btc_idr_1", "passed": False, "probability": None,
                     "threshold": 0.4, "reason": "MODEL_FEATURES_WARMUP"},
                    {"event_id": "other_7", "passed": False, "reason": "VETOED"},
                ]
            },
        }
    ]
}


def test_trades_carry_fee_net_and_the_gate_call_that_let_them_in() -> None:
    fees = {"buy_rate": "0.01", "sell_rate": "0.02", "schedule_id": "s1"}
    detail = build_backtest_detail(
        report(), ARTIFACT, {"btc_idr": candles(24)}, None, "1000", fees
    )

    trade = detail["trades"][0]
    assert trade["gross_pnl"] == "6"
    assert Decimal(trade["fee"]) == Decimal("2") * 102 * Decimal("0.01") + 2 * 105 * Decimal(
        "0.02"
    )
    assert Decimal(trade["net_pnl"]) == 6 - Decimal(trade["fee"])
    assert Decimal(trade["gross_return"]) == Decimal(6) / Decimal(204)
    assert trade["entry_gate"] == {
        "passed": True, "probability": "0.61", "threshold": "0.4", "reason": None,
    }
    assert trade["exit_reason"] is None
    assert detail["exit_reason"]["status"] == "UNAVAILABLE"

    gate = detail["pairs"][0]["gate"]
    assert gate["entry_signals"] == 4
    assert gate["outcomes"] == {"MODEL_FEATURES_WARMUP": 1, "PASSED": 1, "VETOED": 2}
    assert gate["unmapped"] == 1

    prices = detail["pairs"][0]["prices"]
    assert prices["status"] == "AVAILABLE"
    assert prices["candles"] == 10  # only the run window, not the whole dataset
    assert detail["fees"]["status"] == "ESTIMATED"
    assert detail["equity"]["basis"] == "NET_ESTIMATED"
    assert detail["open_lots"] == [{"pair": "btc_idr", "open_qty": "1", "price": "108"}]


def test_without_fees_or_candles_the_reasons_are_given_not_zeroes() -> None:
    detail = build_backtest_detail(
        report(), ARTIFACT, None, "PRICE_BARS_UNAVAILABLE:no dataset registry",
        "1000", {"blocked": "COST_SCHEDULE_UNVERIFIED"},
    )

    trade = detail["trades"][0]
    assert trade["fee"] is None and trade["net_pnl"] is None
    assert trade["entry_gate"] is None
    assert detail["fees"] == {
        "status": "UNAVAILABLE", "reason": "COST_SCHEDULE_UNVERIFIED",
        "buy_rate": None, "sell_rate": None,
    }
    pair = detail["pairs"][0]
    assert pair["prices"]["status"] == "UNAVAILABLE"
    assert pair["prices"]["reason"] == "PRICE_BARS_UNAVAILABLE:no dataset registry"
    assert pair["gate"]["status"] == "UNAVAILABLE"
    assert detail["equity"]["basis"] == "GROSS"


def test_long_windows_are_bucketed_but_keep_each_buckets_range() -> None:
    series = price_series(candles(1000), None, max_points=100)

    assert series["candles_per_point"] == 10
    assert len(series["points"]) == 100
    first = series["points"][0]
    assert first == {
        "at": (T0 + timedelta(hours=9)).isoformat(), "close": "109", "low": "99", "high": "111",
    }
