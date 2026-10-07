"""5m candles become 1h candles only when the hour is complete; exact decimals, no guessing."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from decimal import Decimal

import pandas as pd

from indodax_lab.data.resample import resample_candles

START = datetime(2025, 12, 1, 0, 0, tzinfo=UTC)


def _bars(hours: int, *, skip: set[int] = frozenset(), step: int = 5) -> pd.DataFrame:
    rows = []
    for i in range(hours * 12):
        if i in skip:
            continue
        opened = START + timedelta(minutes=step * i)
        rows.append(
            {
                "open_time": opened,
                "open": f"{100 + i}.5",
                "high": f"{200 + i}",
                "low": f"{50 - (i % 7)}",
                "close": f"{101 + i}.25",
                "base_volume": "1.1",
            }
        )
    return pd.DataFrame(rows)


def test_a_complete_hour_aggregates_with_exact_decimals() -> None:
    result = resample_candles(_bars(2), "1h")
    frame = result.frame
    assert list(frame["open_time"]) == [START, START + timedelta(hours=1)]
    first = frame.iloc[0]
    assert Decimal(first["open"]) == Decimal("100.5")  # first 5m open of the hour
    assert Decimal(first["close"]) == Decimal("112.25")  # last 5m close of the hour
    assert Decimal(first["high"]) == Decimal("211")  # max of 200..211
    assert Decimal(first["low"]) == Decimal(str(50 - 6))  # min of the lows
    assert Decimal(first["base_volume"]) == Decimal("13.2")  # 12 x 1.1, exact
    assert result.dropped_hours == ()


def test_an_incomplete_hour_is_dropped_and_reported_not_filled() -> None:
    result = resample_candles(_bars(3, skip={14}), "1h")  # the second hour misses one 5m bar
    assert len(result.frame) == 2
    assert [h.isoformat() for h in result.dropped_hours] == [
        (START + timedelta(hours=1)).isoformat()
    ]
    assert result.reasons[(START + timedelta(hours=1))] == "INCOMPLETE_HOUR:11/12"


def test_bars_off_the_five_minute_grid_make_the_hour_unusable() -> None:
    frame = _bars(1)
    frame.loc[3, "open_time"] = frame.loc[3, "open_time"] + timedelta(minutes=1)
    result = resample_candles(frame, "1h")
    assert len(result.frame) == 0 and len(result.dropped_hours) == 1


def test_duplicates_and_disorder_are_normalized_without_changing_values() -> None:
    frame = _bars(1)
    shuffled = pd.concat([frame.iloc[::-1], frame.iloc[:2]], ignore_index=True)
    assert resample_candles(shuffled, "1h").frame.equals(resample_candles(frame, "1h").frame)


def test_the_output_is_chronological_and_carries_close_times() -> None:
    frame = resample_candles(_bars(4), "1h").frame
    assert frame["open_time"].is_monotonic_increasing
    assert list(frame["close_time"]) == [t + timedelta(hours=1) for t in frame["open_time"]]


def test_only_the_five_minute_to_one_hour_resample_is_supported() -> None:
    import pytest

    with pytest.raises(ValueError, match="RESAMPLE_UNSUPPORTED"):
        resample_candles(_bars(1), "4h")


def test_a_derived_hour_is_available_at_its_close_and_names_its_source() -> None:
    result = resample_candles(_bars(2, skip={18}), "1h")
    assert list(result.frame["available_at"]) == [START + timedelta(hours=1)]
    assert result.lineage["derived_from_interval"] == "5m"
    assert result.lineage["source_bars_used"] == 12
    assert result.lineage["source_bars_total"] == 23


def test_available_at_never_precedes_the_latest_source_availability() -> None:
    bars = _bars(1)
    bars["available_at"] = [START + timedelta(hours=1, minutes=3)] * len(bars)
    result = resample_candles(bars, "1h")
    assert result.frame.iloc[0]["available_at"] == START + timedelta(hours=1, minutes=3)
