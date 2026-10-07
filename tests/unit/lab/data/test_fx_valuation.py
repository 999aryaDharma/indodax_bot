"""B5 / R-10: time-valid USDT -> IDR valuation (versioned, as-of, never zero).

The rate is the close of the latest CLOSED usdt_idr bar already available at the valuation time.
A missing, future, stale or unsupported rate is UNAVAILABLE; an aggregate is UNAVAILABLE as soon as
one part is, so a partial sum is never presented as an IDR total.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from decimal import Decimal

import pytest

from indodax_lab.backtest.events import MarketBar
from indodax_lab.data.fx_valuation import (
    FX_MAX_AGE,
    FX_POLICY_ID,
    FX_POLICY_VERSION,
    FxRateSeries,
    aggregate_idr,
    valuation_rate_for,
    value_in_idr,
)

T0 = datetime(2026, 1, 1, tzinfo=UTC)
HOUR = timedelta(hours=1)


def _rate_bar(i: int, close: str, *, available_lag: timedelta = timedelta(0)) -> MarketBar:
    c = Decimal(close)
    return MarketBar(
        pair="usdt_idr",
        open_time=T0 + HOUR * i,
        close_time=T0 + HOUR * (i + 1),
        open=c,
        high=c,
        low=c,
        close=c,
        base_volume=Decimal("1"),
        quote_volume=c,
        available_at=T0 + HOUR * (i + 1) + available_lag,
    )


def _series() -> FxRateSeries:
    return FxRateSeries.from_bars([_rate_bar(0, "16000"), _rate_bar(1, "16100")])


def test_policy_is_versioned() -> None:
    assert FX_POLICY_ID == "fx-usdt-idr-asof"
    assert FX_POLICY_VERSION == "1.0.0"
    assert FX_MAX_AGE == timedelta(hours=2)


def test_idr_needs_no_rate() -> None:
    v = value_in_idr(Decimal("1234.5"), "IDR", T0, None)
    assert v.status == "VALUED" and v.idr_value == Decimal("1234.5") and v.rate == Decimal(1)


def test_usdt_uses_latest_closed_bar_available_at_the_time() -> None:
    at = T0 + HOUR * 2 + timedelta(minutes=10)
    v = value_in_idr(Decimal("10"), "usdt", at, _series())
    assert v.status == "VALUED"
    assert v.rate == Decimal("16100") and v.idr_value == Decimal("161000")
    assert v.rate_bar_close == T0 + HOUR * 2
    assert (v.policy_id, v.policy_version) == (FX_POLICY_ID, FX_POLICY_VERSION)


def test_negative_flows_value_symmetrically() -> None:
    v = value_in_idr(Decimal("-2.5"), "USDT", T0 + HOUR * 2, _series())
    assert v.idr_value == Decimal("-40250.0")


def test_a_bar_not_yet_available_is_never_used() -> None:
    series = FxRateSeries.from_bars([_rate_bar(0, "16000", available_lag=timedelta(minutes=30))])
    early = value_in_idr(Decimal("1"), "usdt", T0 + HOUR + timedelta(minutes=10), series)
    assert early.status == "UNAVAILABLE" and early.reason == "FX_RATE_NOT_YET_AVAILABLE"
    ok = value_in_idr(Decimal("1"), "usdt", T0 + HOUR + timedelta(minutes=30), series)
    assert ok.status == "VALUED"


def test_stale_rate_is_unavailable_not_carried_forward() -> None:
    too_late = T0 + HOUR * 2 + FX_MAX_AGE + timedelta(seconds=1)
    v = value_in_idr(Decimal("1"), "usdt", too_late, _series())
    assert v.status == "UNAVAILABLE" and v.reason == "FX_RATE_STALE"
    assert v.idr_value is None and v.rate is None


def test_no_series_or_unsupported_currency_is_unavailable() -> None:
    assert value_in_idr(Decimal("1"), "usdt", T0, None).reason == "FX_RATE_SOURCE_MISSING"
    assert value_in_idr(Decimal("1"), "usdt", T0, FxRateSeries.from_bars([])).reason == (
        "FX_RATE_SOURCE_MISSING"
    )
    assert value_in_idr(Decimal("1"), "btc", T0, _series()).reason == "FX_CURRENCY_UNSUPPORTED:btc"
    assert value_in_idr(Decimal("1"), "usd", T0, _series()).reason == "FX_CURRENCY_UNSUPPORTED:usd"


def test_naive_time_is_rejected() -> None:
    with pytest.raises(ValueError, match="UTC_TIMEZONE_AWARE_REQUIRED"):
        value_in_idr(Decimal("1"), "usdt", datetime(2026, 1, 1), _series())


def test_series_rejects_wrong_pair_and_open_bars() -> None:
    wrong = _rate_bar(0, "16000").model_copy(update={"pair": "btc_idr"})
    with pytest.raises(ValueError, match="FX_SERIES_PAIR_MISMATCH"):
        FxRateSeries.from_bars([wrong])
    open_bar = _rate_bar(0, "16000").model_copy(update={"is_closed": False})
    assert FxRateSeries.from_bars([open_bar]).latest_available(T0 + HOUR * 5) is None


def test_aggregate_is_unavailable_when_any_part_is() -> None:
    at = T0 + HOUR * 2
    good = [
        value_in_idr(Decimal("100"), "idr", at, None),
        value_in_idr(Decimal("1"), "usdt", at, _series()),
    ]
    total = aggregate_idr(good)
    assert total.status == "VALUED" and total.idr_value == Decimal("16200")
    bad = [*good, value_in_idr(Decimal("1"), "usdt", at + timedelta(days=3), _series())]
    partial = aggregate_idr(bad)
    assert partial.status == "UNAVAILABLE" and partial.idr_value is None
    assert partial.reason == "FX_PART_UNAVAILABLE:FX_RATE_STALE"
    assert aggregate_idr([]).status == "UNAVAILABLE"


def test_flow_rate_helper_is_none_without_a_time_valid_rate() -> None:
    at = T0 + HOUR * 2
    assert valuation_rate_for("usdt", at, _series()) == Decimal("16100")
    assert valuation_rate_for("IDR", at, None) == Decimal(1)
    assert valuation_rate_for("usdt", at + timedelta(days=3), _series()) is None
    assert valuation_rate_for("btc", at, _series()) is None
