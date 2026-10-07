"""Causal higher-timeframe context for the bar-replay runtime (E1, owner decision 2026-10-07).

Pure functions over CLOSED intraday bars:

- ``aggregate_intraday_bars``: UTC-aligned buckets (4 h, 1 d); a bucket exists only when its
  source bars tile it contiguously, so a hole is dropped, never guessed.
- ``contiguous_segments``: runs of back-to-back bars; indicators restart after a gap.
- ``build_mtf_context``: C08 1.1.0 daily / 4 h tables (close, EMA20, EMA50). EMA uses
  ``adjust=False`` with ``min_periods`` = the slow period, so warmup is NaN, never a default.
  A row is ready no earlier than its bucket close.
- ``first_seen_by_pair``: S06 listing-age lower bound (first candle we hold).

No I/O, no clocks, no credentials.
"""

from __future__ import annotations

from collections.abc import Sequence
from datetime import UTC, datetime, timedelta
from decimal import Decimal

import pandas as pd

from indodax_lab.backtest.events import MarketBar

EMA_FAST_PERIOD = 20
EMA_SLOW_PERIOD = 50
MTF_BUCKET_HOURS = {"daily": 24, "four_hour": 4}


def _bucket_start(ts: datetime, hours: int) -> datetime:
    if 24 % hours:
        raise ValueError(f"BUCKET_HOURS_MUST_DIVIDE_DAY:{hours}")
    return datetime(ts.year, ts.month, ts.day, ts.hour // hours * hours, tzinfo=UTC)


def aggregate_intraday_bars(bars: Sequence[MarketBar], *, hours: int) -> list[MarketBar]:
    """Aggregate closed intraday bars into COMPLETE UTC-aligned ``hours`` buckets only.

    Exact Decimal arithmetic; a bucket is available no earlier than its close.
    """
    width = timedelta(hours=hours)
    by_key: dict[tuple[str, datetime], list[MarketBar]] = {}
    for bar in bars:
        if bar.is_closed:
            by_key.setdefault((bar.pair, _bucket_start(bar.open_time, hours)), []).append(bar)
    out: list[MarketBar] = []
    for (pair, start), group in sorted(by_key.items()):
        group.sort(key=lambda b: b.open_time)
        tiles = (
            group[0].open_time == start
            and group[-1].close_time == start + width
            and all(a.close_time == b.open_time for a, b in zip(group, group[1:], strict=False))
        )
        if not tiles:
            continue
        available = max((b.available_at or b.close_time) for b in group)
        out.append(
            MarketBar(
                pair=pair,
                open_time=start,
                close_time=start + width,
                open=group[0].open,
                high=max(b.high for b in group),
                low=min(b.low for b in group),
                close=group[-1].close,
                base_volume=sum((b.base_volume for b in group), Decimal(0)),
                quote_volume=sum((b.quote_volume for b in group), Decimal(0)),
                available_at=max(available, start + width),
            )
        )
    return out


def contiguous_segments(bars: Sequence[MarketBar]) -> list[list[MarketBar]]:
    """Runs of back-to-back closed bars of one pair, ordered by pair then close time."""
    segments: list[list[MarketBar]] = []
    for bar in sorted(bars, key=lambda b: (b.pair, b.close_time)):
        if not bar.is_closed:
            continue
        prev = segments[-1][-1] if segments else None
        if prev is not None and prev.pair == bar.pair and prev.close_time == bar.open_time:
            segments[-1].append(bar)
        else:
            segments.append([bar])
    return segments


def _ema_table(bars: Sequence[MarketBar]) -> pd.DataFrame:
    columns = ["pair", "decision_ts", "row_ready_at", "closed", "close", "ema_fast", "ema_slow"]
    rows: list[dict[str, object]] = []
    for segment in contiguous_segments(bars):
        closes = pd.Series([float(b.close) for b in segment], dtype="float64")
        fast = closes.ewm(span=EMA_FAST_PERIOD, adjust=False, min_periods=EMA_FAST_PERIOD).mean()
        slow = closes.ewm(span=EMA_SLOW_PERIOD, adjust=False, min_periods=EMA_SLOW_PERIOD).mean()
        for i, bar in enumerate(segment):
            rows.append(
                {
                    "pair": bar.pair,
                    "decision_ts": bar.close_time,
                    "row_ready_at": max(bar.available_at or bar.close_time, bar.close_time),
                    "closed": True,
                    "close": float(closes.iloc[i]),
                    "ema_fast": float(fast.iloc[i]),
                    "ema_slow": float(slow.iloc[i]),
                }
            )
    frame = pd.DataFrame(rows, columns=columns)
    for name in ("decision_ts", "row_ready_at"):
        frame[name] = pd.to_datetime(frame[name], utc=True)
    return frame


def build_mtf_context(bars: Sequence[MarketBar]) -> dict[str, dict[str, pd.DataFrame]]:
    """``{pair: {"daily": table, "four_hour": table}}`` from this replay's own closed bars."""
    pairs = sorted({b.pair for b in bars})
    context: dict[str, dict[str, pd.DataFrame]] = {}
    for pair in pairs:
        own = [b for b in bars if b.pair == pair]
        context[pair] = {
            name: _ema_table(aggregate_intraday_bars(own, hours=hours))
            for name, hours in MTF_BUCKET_HOURS.items()
        }
    return context


def first_seen_by_pair(bars: Sequence[MarketBar]) -> dict[str, datetime]:
    """Earliest candle open per pair: a conservative lower bound of the listing age."""
    seen: dict[str, datetime] = {}
    for bar in bars:
        if bar.pair not in seen or bar.open_time < seen[bar.pair]:
            seen[bar.pair] = bar.open_time
    return seen


__all__ = [
    "EMA_FAST_PERIOD",
    "EMA_SLOW_PERIOD",
    "MTF_BUCKET_HOURS",
    "aggregate_intraday_bars",
    "build_mtf_context",
    "contiguous_segments",
    "first_seen_by_pair",
]
