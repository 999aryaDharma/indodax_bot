"""Derive 1h candles from verified 5m candles (a managed resample, never an edit of raw data).

An hour is produced only when all twelve 5m bars of that hour are present on the 5m grid; anything
else is dropped and reported with its reason, so the dataset's own gap and quality checks see the
hole instead of a guessed bar. Arithmetic is exact (Decimal): open is the first 5m open, close the
last 5m close, high/low the extremes, volume the sum.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from decimal import Decimal

import pandas as pd

BARS_PER_HOUR = 12
_FIVE = timedelta(minutes=5)
_HOUR = timedelta(hours=1)


@dataclass(frozen=True)
class ResampleResult:
    frame: pd.DataFrame
    dropped_hours: tuple[datetime, ...]
    reasons: dict[datetime, str]
    # Where the derived bars came from: the source interval, how many source bars were consumed, and
    # the first and last source open times (so a derived dataset can name its parent).
    lineage: dict[str, object]


def _text(value: Decimal) -> str:
    return format(value.normalize(), "f")


def resample_candles(candles: pd.DataFrame, target: str) -> ResampleResult:
    if target != "1h":
        raise ValueError(f"RESAMPLE_UNSUPPORTED: only 5m -> 1h is supported, not {target!r}")
    frame = candles.copy()
    frame["open_time"] = pd.to_datetime(frame["open_time"], utc=True)
    frame = frame.drop_duplicates("open_time").sort_values("open_time").reset_index(drop=True)

    has_available = "available_at" in frame.columns
    if has_available:
        frame["available_at"] = pd.to_datetime(frame["available_at"], utc=True)
    out: list[dict[str, object]] = []
    used = 0
    reasons: dict[datetime, str] = {}
    hour_floor = frame["open_time"].dt.floor("h")
    for hour, group in frame.groupby(hour_floor, sort=True):
        start = hour.to_pydatetime().astimezone(UTC)
        expected = [pd.Timestamp(start + _FIVE * i) for i in range(BARS_PER_HOUR)]
        if list(group["open_time"]) != expected:
            on_grid = set(group["open_time"]) & set(expected)
            reasons[start] = (
                f"INCOMPLETE_HOUR:{len(on_grid)}/{BARS_PER_HOUR}"
                if len(on_grid) == len(group)
                else "OFF_GRID_BARS"
            )
            continue
        opens = [Decimal(str(v)) for v in group["open"]]
        highs = [Decimal(str(v)) for v in group["high"]]
        lows = [Decimal(str(v)) for v in group["low"]]
        closes = [Decimal(str(v)) for v in group["close"]]
        volumes = [Decimal(str(v)) for v in group["base_volume"]]
        used += len(group)
        row_available = (
            group["available_at"].max().to_pydatetime().astimezone(UTC) if has_available else None
        )
        out.append(
            {
                "open_time": start,
                "close_time": start + _HOUR,
                "open": _text(opens[0]),
                "high": _text(max(highs)),
                "low": _text(min(lows)),
                "close": _text(closes[-1]),
                "base_volume": _text(sum(volumes, Decimal(0))),
                # An hour is knowable only once its last 5m bar is: never earlier than close_time.
                "available_at": (
                    max(row_available, start + _HOUR) if row_available else start + _HOUR
                ),
            }
        )
    columns = [
        "open_time", "close_time", "open", "high", "low", "close", "base_volume", "available_at",
    ]
    lineage: dict[str, object] = {
        "derived_from_interval": "5m",
        "source_bars_used": used,
        "source_bars_total": len(frame),
        "source_first_open_time": frame["open_time"].min().isoformat() if len(frame) else None,
        "source_last_open_time": frame["open_time"].max().isoformat() if len(frame) else None,
    }
    return ResampleResult(
        frame=pd.DataFrame(out, columns=columns),
        dropped_hours=tuple(sorted(reasons)),
        reasons=reasons,
        lineage=lineage,
    )
