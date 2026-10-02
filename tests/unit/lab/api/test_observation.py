from __future__ import annotations

from datetime import UTC, datetime, timedelta
from decimal import Decimal
from pathlib import Path

import pytest

from indodax_lab.api.services.observation import (
    EquityHistoryStore,
    EquityPoint,
    MarkSnapshot,
    MarksUnavailable,
    PublicTickerMarks,
    downsample,
    equity_metrics,
    value_portfolio,
)

T0 = datetime(2026, 10, 2, 12, 0, tzinfo=UTC)


def marks(**prices: str) -> MarkSnapshot:
    return MarkSnapshot({k: Decimal(v) for k, v in prices.items()}, T0, "test")


def test_valuation_sums_cash_and_priced_assets() -> None:
    result = value_portfolio(
        {"idr": Decimal("1000000"), "btc": Decimal("0.05"), "eth": Decimal("1")},
        marks(btc_idr="1000000000", eth_idr="50000000"),
    )
    assert result.equity == Decimal("1000000") + Decimal("50000000") + Decimal("50000000")
    assert result.exposure == Decimal("100000000")
    assert result.unpriced == ()


def test_valuation_withholds_equity_when_an_asset_has_no_mark() -> None:
    result = value_portfolio(
        {"idr": Decimal("10"), "btc": Decimal("1"), "doge": Decimal("5")}, marks(btc_idr="100")
    )
    assert result.equity is None
    assert result.exposure is None
    assert result.unpriced == ("doge",)


def test_valuation_without_marks_is_cash_only_when_nothing_else_is_held() -> None:
    assert value_portfolio({"idr": Decimal("5")}, None).equity == Decimal("5")
    assert value_portfolio({"idr": Decimal("5"), "btc": Decimal("1")}, None).equity is None
    assert value_portfolio({"btc": Decimal("0")}, None).equity == Decimal("0")


def test_public_ticker_parses_last_prices_and_caches() -> None:
    calls: list[str] = []

    def fetch(url: str, timeout: float) -> object:
        calls.append(url)
        return {"tickers": {"btc_idr": {"last": "1020000000"}, "bad_idr": {"last": "x"}}}

    now = [T0]
    source = PublicTickerMarks(fetch=fetch, clock=lambda: now[0])
    first = source.get_marks()
    assert first.prices == {"btc_idr": Decimal("1020000000")}
    now[0] = T0 + timedelta(seconds=5)
    assert source.get_marks() is first
    now[0] = T0 + timedelta(seconds=30)
    assert source.get_marks() is not first
    assert len(calls) == 2


def test_public_ticker_failure_is_marks_unavailable() -> None:
    def fetch(url: str, timeout: float) -> object:
        raise TimeoutError

    with pytest.raises(MarksUnavailable, match="TimeoutError"):
        PublicTickerMarks(fetch=fetch).get_marks()


def test_store_throttles_and_survives_reopen(tmp_path: Path) -> None:
    path = tmp_path / "obs" / "equity.sqlite3"
    store = EquityHistoryStore(path)
    point = EquityPoint(T0, Decimal("100"), Decimal("40"), Decimal("60"))
    assert store.record(point) is True
    assert (
        store.record(
            EquityPoint(T0 + timedelta(seconds=10), Decimal("101"), Decimal("40"), Decimal("61"))
        )
        is False
    )
    assert (
        store.record(
            EquityPoint(T0 + timedelta(seconds=70), Decimal("102"), Decimal("40"), Decimal("62"))
        )
        is True
    )
    assert [p.equity for p in EquityHistoryStore(path).series()] == [Decimal("100"), Decimal("102")]


def test_store_rejects_naive_time(tmp_path: Path) -> None:
    with pytest.raises(ValueError, match="UTC_TIMEZONE_AWARE_REQUIRED"):
        EquityHistoryStore(tmp_path / "e.sqlite3").record(
            EquityPoint(datetime(2026, 1, 1), Decimal("1"), Decimal("1"), Decimal("0"))
        )


def test_metrics_peak_drawdown_and_opens(tmp_path: Path) -> None:
    store = EquityHistoryStore(tmp_path / "e.sqlite3", min_interval=timedelta(0))
    yesterday = T0 - timedelta(days=1)
    for at, equity in (
        (yesterday, "100"),
        (T0 - timedelta(hours=3), "110"),
        (T0 - timedelta(hours=2), "104"),
        (T0, "99"),
    ):
        store.record(EquityPoint(at, Decimal(equity), Decimal("0"), Decimal("0")))
    metrics = equity_metrics(store, T0)
    assert metrics is not None
    assert metrics.peak == Decimal("110")
    assert metrics.drawdown == (Decimal("110") - Decimal("99")) / Decimal("110")
    assert metrics.day_open == Decimal("100")
    assert metrics.day_open_basis == "PREVIOUS_CLOSE"
    assert metrics.observed_since == yesterday


def test_metrics_first_day_uses_first_observation_basis(tmp_path: Path) -> None:
    store = EquityHistoryStore(tmp_path / "e.sqlite3", min_interval=timedelta(0))
    store.record(EquityPoint(T0, Decimal("100"), Decimal("0"), Decimal("0")))
    metrics = equity_metrics(store, T0)
    assert metrics is not None and metrics.day_open_basis == "FIRST_OBSERVATION"
    assert metrics.drawdown == Decimal("0")


def test_metrics_empty_store_is_none(tmp_path: Path) -> None:
    assert equity_metrics(EquityHistoryStore(tmp_path / "e.sqlite3"), T0) is None


def test_downsample_keeps_endpoints() -> None:
    points = [
        EquityPoint(T0 + timedelta(minutes=i), Decimal(i), Decimal(0), Decimal(0))
        for i in range(1000)
    ]
    thin = downsample(points, 100)
    assert len(thin) == 100
    assert thin[0] is points[0] and thin[-1] is points[-1]
    assert downsample(points[:5], 100) == points[:5]
