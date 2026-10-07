"""Causal daily regime source for C07/C10 (E1, owner decision 2026-10-07).

Deterministic rule over CLOSED daily bars, emitting ``CausalRegimeObservation``:

- ADX(14) < 0.20                          -> ``sideways``
- ADX(14) >= 0.20 and close > EMA200      -> ``bull``
- ADX(14) >= 0.20 and close < EMA200      -> ``downtrend``
- ADX(14) >= 0.35 and close < EMA200      -> ``strong_downtrend``
- warmup, gap, close == EMA200, non-finite -> ``unknown`` (consumers abstain)

ADX is normalized (ADX/100) like the rest of the feature layer. EMA uses
``adjust=False`` with ``min_periods=200`` (warmup is null, never a default)
and Wilder ADX seeded by SMA. A gap between consecutive bars restarts the
warmup: indicators never cross a data hole. Open bars are skipped.
Observations are available at the bar close; consumers should bound age
with ``REGIME_MAX_AGE``. Pure function, no I/O.
"""

from __future__ import annotations

import math
from collections.abc import Sequence
from datetime import UTC, datetime, timedelta
from decimal import Decimal

import pandas as pd

from indodax_lab.backtest.events import MarketBar
from indodax_lab.features.technical import adx_di
from indodax_lab.runtime.regime import CausalRegimeObservation, RegimeState

REGIME_POLICY_ID = "regime-daily-adx-ema200-v1"
REGIME_SOURCE = "daily_adx_ema200"
ADX_PERIOD = 14
EMA_PERIOD = 200
ADX_TREND = 0.20
ADX_STRONG = 0.35
#: A daily observation is stale once 36 h old (one missed daily close + slack).
REGIME_MAX_AGE = timedelta(hours=36)


_DAY = timedelta(days=1)


def _utc_day(ts: datetime) -> datetime:
    return datetime(ts.year, ts.month, ts.day, tzinfo=UTC)


def daily_bars_from_intraday(bars: Sequence[MarketBar]) -> list[MarketBar]:
    """Aggregate closed intraday bars into COMPLETE UTC-day bars only.

    A day is produced only when its bars tile ``[D, D+1)`` contiguously; an
    incomplete day is dropped (a hole, never a guessed bar). Exact Decimal
    arithmetic; available no earlier than the day close.
    """
    by_key: dict[tuple[str, datetime], list[MarketBar]] = {}
    for bar in bars:
        if bar.is_closed:
            by_key.setdefault((bar.pair, _utc_day(bar.open_time)), []).append(bar)
    daily: list[MarketBar] = []
    for (pair, day), group in sorted(by_key.items()):
        group.sort(key=lambda b: b.open_time)
        tiles = group[0].open_time == day and group[-1].close_time == day + _DAY and all(
            a.close_time == b.open_time for a, b in zip(group, group[1:], strict=False)
        )
        if not tiles:
            continue
        available = max((b.available_at or b.close_time) for b in group)
        daily.append(
            MarketBar(
                pair=pair,
                open_time=day,
                close_time=day + _DAY,
                open=group[0].open,
                high=max(b.high for b in group),
                low=min(b.low for b in group),
                close=group[-1].close,
                base_volume=sum((b.base_volume for b in group), Decimal(0)),
                quote_volume=sum((b.quote_volume for b in group), Decimal(0)),
                available_at=max(available, day + _DAY),
            )
        )
    return daily


def _segments(bars: Sequence[MarketBar]) -> list[list[MarketBar]]:
    segments: list[list[MarketBar]] = []
    for bar in bars:
        if not bar.is_closed:
            continue
        prev = segments[-1][-1] if segments else None
        if prev is not None and prev.pair == bar.pair and prev.close_time == bar.open_time:
            segments[-1].append(bar)
        else:
            segments.append([bar])
    return segments


def _classify(adx: float, close: float, ema: float) -> tuple[RegimeState, str]:
    if not all(math.isfinite(v) for v in (adx, close, ema)):
        return RegimeState.UNKNOWN, "INSUFFICIENT_LOOKBACK"
    if adx < ADX_TREND:
        return RegimeState.SIDEWAYS, "ADX_BELOW_TREND"
    if close > ema:
        return RegimeState.BULL, "TREND_ABOVE_EMA200"
    if close < ema:
        if adx >= ADX_STRONG:
            return RegimeState.STRONG_DOWNTREND, "STRONG_TREND_BELOW_EMA200"
        return RegimeState.DOWNTREND, "TREND_BELOW_EMA200"
    return RegimeState.UNKNOWN, "CLOSE_AT_EMA200"


def classify_daily_regimes(bars: Sequence[MarketBar]) -> list[CausalRegimeObservation]:
    """One observation per closed daily bar, ordered by pair then close time."""
    observations: list[CausalRegimeObservation] = []
    for segment in _segments(sorted(bars, key=lambda b: (b.pair, b.close_time))):
        closes = pd.Series([float(b.close) for b in segment], dtype="float64")
        highs = pd.Series([float(b.high) for b in segment], dtype="float64")
        lows = pd.Series([float(b.low) for b in segment], dtype="float64")
        ema = closes.ewm(span=EMA_PERIOD, adjust=False, min_periods=EMA_PERIOD).mean()
        adx = adx_di(highs, lows, closes, period=ADX_PERIOD)["adx"]
        for i, bar in enumerate(segment):
            adx_v, ema_v = float(adx.iloc[i]), float(ema.iloc[i])
            regime, reason = _classify(adx_v, float(closes.iloc[i]), ema_v)
            observations.append(
                CausalRegimeObservation(
                    observation_id=(
                        f"{REGIME_POLICY_ID}:{bar.pair}:{bar.close_time.isoformat()}"
                    ),
                    pair=bar.pair,
                    regime=regime,
                    source=REGIME_SOURCE,
                    policy_or_model_id=REGIME_POLICY_ID,
                    as_of=bar.close_time,
                    available_at=max(bar.available_at or bar.close_time, bar.close_time),
                    lineage={
                        "reason": reason,
                        "adx_14": adx_v if math.isfinite(adx_v) else None,
                        "ema_200": ema_v if math.isfinite(ema_v) else None,
                        "close": str(bar.close),
                    },
                )
            )
    return observations


def regimes_for_intraday_bars(bars: Sequence[MarketBar]) -> list[CausalRegimeObservation]:
    """Daily regimes for an intraday replay (complete UTC days only)."""
    return classify_daily_regimes(daily_bars_from_intraday(bars))


__all__ = [
    "ADX_STRONG",
    "ADX_TREND",
    "EMA_PERIOD",
    "REGIME_MAX_AGE",
    "REGIME_POLICY_ID",
    "classify_daily_regimes",
    "daily_bars_from_intraday",
    "regimes_for_intraday_bars",
]
