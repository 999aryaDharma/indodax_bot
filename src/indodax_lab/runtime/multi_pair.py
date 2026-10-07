"""Causal cross-pair ``DecisionFrame`` for the multi-pair strategies C04, C11 and C12 (I2, slice 1).

Scope of this slice: build the frame the cross-pair strategies read and replay their DECISIONS over
aligned timestamps. It owns no portfolio, cash reservation, order or fill: intents stay intents.
Executing them across pairs (shared cash, per-pair OMS, experiment manifest semantics) is the next
slice and is specified in ADR-016.

Rules (the same ones every other frame obeys):

- only CLOSED bars that were already available at ``as_of`` are used; a bar closing later never is;
- a pair joins the frame only when its latest closed bar closes exactly at ``as_of``; a lagging pair
  is excluded with a named reason and is never carried forward or filled;
- ``listed_at`` is the first candle we hold for the pair (a conservative lower bound);
- ``available_cash_idr`` is passed through as given, and ``None`` stays unavailable (ADR-013).
"""

from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from decimal import Decimal

import pandas as pd

from indodax_lab.backtest.events import MarketBar
from indodax_lab.backtest.feature_replay import build_strategy_feature_rows
from indodax_lab.contracts.decision import SignalIntent
from indodax_lab.strategies.base import DecisionFrame, create_decision_frame

#: Features the three cross-pair strategies read (plus close/high/low/base_volume on every row).
MULTI_PAIR_FEATURES = ("atr_14", "rv_24_1h")
#: Trailing bars per pair, the same window the single-pair runtime keeps (50 prior + the event bar).
DEFAULT_WINDOW_BARS = 51


@dataclass(frozen=True)
class MultiPairFrame:
    frame: DecisionFrame
    excluded: Mapping[str, str] = field(default_factory=dict)


def _ts(moment: datetime, name: str) -> datetime:
    if moment.tzinfo is None or moment.utcoffset() != timedelta(0):
        raise ValueError(f"UTC_TIMEZONE_AWARE_REQUIRED:{name}")
    return moment


def build_multi_pair_frame(
    bars_by_pair: Mapping[str, Sequence[MarketBar]],
    as_of: datetime,
    *,
    window_bars: int = DEFAULT_WINDOW_BARS,
    features: Sequence[str] = MULTI_PAIR_FEATURES,
    listing_first_seen: Mapping[str, datetime] | None = None,
    available_cash_idr: Decimal | None = None,
) -> MultiPairFrame:
    """Frame at ``as_of`` over every pair whose latest closed bar closes exactly then."""
    _ts(as_of, "as_of")
    parts: list[pd.DataFrame] = []
    excluded: dict[str, str] = {}
    for pair in sorted(bars_by_pair):
        usable = sorted(
            (
                bar
                for bar in bars_by_pair[pair]
                if bar.is_closed
                and bar.close_time <= as_of
                and (bar.available_at or bar.close_time) <= as_of
            ),
            key=lambda bar: bar.close_time,
        )
        if not usable:
            excluded[pair] = "NO_BARS"
            continue
        if usable[-1].close_time != as_of:
            excluded[pair] = f"PAIR_NOT_ALIGNED:{usable[-1].close_time.isoformat()}"
            continue
        rows = build_strategy_feature_rows(usable[-window_bars:], features)
        first = (listing_first_seen or {}).get(pair)
        if first is not None:  # unknown listing time: no column rather than a placeholder
            rows["listed_at"] = pd.Timestamp(first)
        parts.append(rows)
    frame_rows = pd.concat(parts, ignore_index=True) if parts else pd.DataFrame()
    frame = create_decision_frame(frame_rows, as_of, available_cash_idr=available_cash_idr)
    return MultiPairFrame(frame=frame, excluded=excluded)


def replay_multi_pair(
    decide: Callable[[DecisionFrame], list[SignalIntent]],
    bars_by_pair: Mapping[str, Sequence[MarketBar]],
    *,
    start: datetime | None = None,
    available_cash_idr: Decimal | None = None,
    listing_first_seen: Mapping[str, datetime] | None = None,
    window_bars: int = DEFAULT_WINDOW_BARS,
) -> list[tuple[datetime, list[SignalIntent]]]:
    """Decisions at every timestamp where at least one pair closes; intents only, no fills."""
    moments = sorted(
        {
            bar.close_time
            for bars in bars_by_pair.values()
            for bar in bars
            if bar.is_closed and (start is None or bar.close_time >= start)
        }
    )
    decisions: list[tuple[datetime, list[SignalIntent]]] = []
    for moment in moments:
        built = build_multi_pair_frame(
            bars_by_pair,
            moment,
            window_bars=window_bars,
            listing_first_seen=listing_first_seen,
            available_cash_idr=available_cash_idr,
        )
        if built.frame.eligible_pairs:
            decisions.append((moment, list(decide(built.frame))))
    return decisions


__all__ = [
    "DEFAULT_WINDOW_BARS",
    "MULTI_PAIR_FEATURES",
    "MultiPairFrame",
    "build_multi_pair_frame",
    "replay_multi_pair",
]

