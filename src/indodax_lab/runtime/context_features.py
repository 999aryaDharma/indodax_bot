"""Causal higher-timeframe context for the bar-replay runtime (E1, owner decision 2026-10-07).

Pure functions over CLOSED intraday bars:

- ``aggregate_intraday_bars``: UTC-aligned buckets (4 h, 1 d); by default a bucket exists only
  when its source bars tile it contiguously, so a hole is dropped, never guessed. A caller may
  accept a bucket missing at most ``max_missing`` of source coverage (the daily regime accepts
  one missing hour): its OHLC comes from the bars present, the hole is never filled.
- ``contiguous_segments``: runs of back-to-back bars; indicators restart after a gap (a caller
  may bridge gaps up to ``max_gap``; the daily regime records every bridged day).
- ``build_mtf_context``: C08 1.1.0 daily / 4 h tables (close, EMA20, EMA50). EMA uses
  ``adjust=False`` with ``min_periods`` = the slow period, so warmup is NaN, never a default.
  A row is ready no earlier than its bucket close.
- ``first_seen_by_pair``: S06 listing-age lower bound (first candle we hold).
- ``build_c14_context``: C14 daily trend table (strength, LONG/FLAT target) on complete UTC days;
  the runtime passes ``C14_HISTORY_ANCHORS`` so the table starts at a fixed day, never a rolling
  window (the per-lookback states depend on where history starts).

No I/O, no clocks, no credentials.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from datetime import UTC, datetime, timedelta
from decimal import Decimal

import pandas as pd

from indodax_lab.backtest.events import MarketBar

EMA_FAST_PERIOD = 20
EMA_SLOW_PERIOD = 50
MTF_BUCKET_HOURS = {"daily": 24, "four_hour": 4}
#: Fixed C14 history start per pair: the first UTC day of the pre-registered study's data
#: (docs/research/c14-daily-trend-2026-12.md: BTC/ETH from 2021-01-01, SOL from 2022-01-01). With
#: these the runtime's targets equal the study's; a history that does not reach its anchor, or a
#: pair without one, gets no table (C14 abstains) rather than targets from another start.
C14_HISTORY_ANCHORS: dict[str, datetime] = {
    "btc_idr": datetime(2021, 1, 1, tzinfo=UTC),
    "eth_idr": datetime(2021, 1, 1, tzinfo=UTC),
    "sol_idr": datetime(2022, 1, 1, tzinfo=UTC),
}
_C14_COLUMNS = ["pair", "decision_ts", "row_ready_at", "closed", "strength", "target"]


def _bucket_start(ts: datetime, hours: int) -> datetime:
    if 24 % hours:
        raise ValueError(f"BUCKET_HOURS_MUST_DIVIDE_DAY:{hours}")
    return datetime(ts.year, ts.month, ts.day, ts.hour // hours * hours, tzinfo=UTC)


def aggregate_intraday_buckets(
    bars: Sequence[MarketBar], *, hours: int, max_missing: timedelta = timedelta(0)
) -> list[tuple[MarketBar, timedelta]]:
    """UTC-aligned ``hours`` buckets with the source coverage each one lacks.

    A bucket is kept when its closed source bars lie inside it, do not overlap, and leave at most
    ``max_missing`` of it uncovered (default: none, i.e. complete buckets only). OHLC come from the
    bars present (a missing first or last bar moves the open or close to the nearest bar held);
    nothing is filled. Exact Decimal arithmetic; a bucket is available no earlier than its close.
    """
    width = timedelta(hours=hours)
    by_key: dict[tuple[str, datetime], list[MarketBar]] = {}
    for bar in bars:
        if bar.is_closed:
            by_key.setdefault((bar.pair, _bucket_start(bar.open_time, hours)), []).append(bar)
    out: list[tuple[MarketBar, timedelta]] = []
    for (pair, start), group in sorted(by_key.items()):
        group.sort(key=lambda b: b.open_time)
        inside = group[-1].close_time <= start + width and all(
            a.close_time <= b.open_time for a, b in zip(group, group[1:], strict=False)
        )
        missing = width - sum((b.close_time - b.open_time for b in group), timedelta(0))
        if not inside or missing > max_missing:
            continue
        available = max((b.available_at or b.close_time) for b in group)
        out.append(
            (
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
                ),
                missing,
            )
        )
    return out


def aggregate_intraday_bars(
    bars: Sequence[MarketBar], *, hours: int, max_missing: timedelta = timedelta(0)
) -> list[MarketBar]:
    """Aggregate closed intraday bars into UTC-aligned ``hours`` buckets (complete by default).

    See ``aggregate_intraday_buckets``; a bucket is available no earlier than its close.
    """
    return [bucket for bucket, _ in aggregate_intraday_buckets(bars, hours=hours,
                                                               max_missing=max_missing)]


def contiguous_segments(
    bars: Sequence[MarketBar], *, max_gap: timedelta = timedelta(0)
) -> list[list[MarketBar]]:
    """Runs of closed bars of one pair, ordered by pair then close time.

    By default a run is back-to-back bars; ``max_gap`` lets a run continue over a hole of at most
    that length (the bars on either side stay what they are: nothing is inserted).
    """
    segments: list[list[MarketBar]] = []
    for bar in sorted(bars, key=lambda b: (b.pair, b.close_time)):
        if not bar.is_closed:
            continue
        prev = segments[-1][-1] if segments else None
        if (
            prev is not None
            and prev.pair == bar.pair
            and prev.close_time <= bar.open_time <= prev.close_time + max_gap
        ):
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


def c14_table_from_days(
    pair: str,
    days: Sequence[MarketBar],
    *,
    anchors: Mapping[str, datetime] | None = None,
) -> pd.DataFrame:
    """C14 rows from complete daily bars of one pair (see ``build_c14_context``).

    With ``anchors`` the days before the pair's anchor are ignored and the first day held must be
    the anchor day; otherwise the table is empty and ``attrs["reason"]`` names why.
    """
    days = sorted(days, key=lambda d: d.open_time)
    reason = None
    if anchors is not None:
        anchor = anchors.get(pair)
        if anchor is None:
            reason = f"C14_NO_HISTORY_ANCHOR:{pair}"
        else:
            days = [d for d in days if d.open_time >= anchor]
            if not days or days[0].open_time != anchor:
                reason = f"C14_HISTORY_DOES_NOT_REACH_ANCHOR:{pair}:{anchor.date().isoformat()}"
    if reason is not None or not days:
        empty = pd.DataFrame(columns=_C14_COLUMNS)
        empty.attrs["reason"] = reason or f"C14_NO_COMPLETE_DAY:{pair}"
        return empty
    from indodax_lab.strategies.c14 import daily_trend_table

    daily = pd.DataFrame(
        {
            "high": [float(d.high) for d in days],
            "low": [float(d.low) for d in days],
            "close": [float(d.close) for d in days],
            "decision_ts": [d.close_time for d in days],
            "row_ready_at": [max(d.available_at or d.close_time, d.close_time) for d in days],
        },
        index=pd.DatetimeIndex([d.open_time for d in days]),
    )
    table = daily_trend_table(daily)
    table["pair"], table["closed"] = pair, True
    frame = table[_C14_COLUMNS].reset_index(drop=True)
    for name in ("decision_ts", "row_ready_at"):
        frame[name] = pd.to_datetime(frame[name], utc=True)
    return frame


def build_c14_context(
    bars: Sequence[MarketBar], *, anchors: Mapping[str, datetime] | None = None
) -> dict[str, pd.DataFrame]:
    """``{pair: table}`` of C14 rows, one per COMPLETE UTC day, ready no earlier than its close.

    Columns: ``pair``, ``decision_ts`` (day close), ``row_ready_at``, ``closed``, ``strength``,
    ``target`` (1.0 LONG / 0.0 FLAT / NaN unknown). Built only for a plan that runs C14. Without
    ``anchors`` the table starts at the first complete day of ``bars`` (the study's own use).
    """
    return {
        pair: c14_table_from_days(
            pair,
            aggregate_intraday_bars([b for b in bars if b.pair == pair], hours=24),
            anchors=anchors,
        )
        for pair in sorted({b.pair for b in bars})
    }


def first_seen_by_pair(bars: Sequence[MarketBar]) -> dict[str, datetime]:
    """Earliest candle open per pair: a conservative lower bound of the listing age."""
    seen: dict[str, datetime] = {}
    for bar in bars:
        if bar.pair not in seen or bar.open_time < seen[bar.pair]:
            seen[bar.pair] = bar.open_time
    return seen


__all__ = [
    "C14_HISTORY_ANCHORS",
    "EMA_FAST_PERIOD",
    "EMA_SLOW_PERIOD",
    "MTF_BUCKET_HOURS",
    "aggregate_intraday_bars",
    "aggregate_intraday_buckets",
    "build_c14_context",
    "build_mtf_context",
    "c14_table_from_days",
    "contiguous_segments",
    "first_seen_by_pair",
]
