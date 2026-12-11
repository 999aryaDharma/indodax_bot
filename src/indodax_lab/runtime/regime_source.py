"""Causal daily regime source for C07/C10 (E1, owner decision 2026-10-07).

Deterministic rule over CLOSED daily bars, emitting ``CausalRegimeObservation``:

- ADX(14) < 0.20                          -> ``sideways``
- ADX(14) >= 0.20 and close > EMA200      -> ``bull``
- ADX(14) >= 0.20 and close < EMA200      -> ``downtrend``
- ADX(14) >= 0.35 and close < EMA200      -> ``strong_downtrend``
- warmup, gap, close == EMA200, non-finite -> ``unknown`` (consumers abstain)

ADX is normalized (ADX/100) like the rest of the feature layer. EMA uses
``adjust=False`` with ``min_periods=200`` (warmup is null, never a default)
and Wilder ADX seeded by SMA. Open bars are skipped. Observations are
available at the bar close; consumers should bound age with ``REGIME_MAX_AGE``.

Hole policies (``policy`` argument; the DEFAULT is v1 everywhere, because no release or candidate
binds a regime policy yet and the released C07 agents' evidence was produced under v1):

- ``REGIME_POLICY_V1`` (default, unchanged since 2026-10-07): complete UTC days only, and any gap
  between consecutive days restarts the warmup. One lost candle silences C07/C10/C13 for about
  200 days (audit 2026-12-10, I1).
- ``REGIME_POLICY_V2`` (opt-in only, for a NEW candidate version): a UTC day missing at most
  ``MAX_MISSING_PER_DAY`` (one hourly bar) is kept and marked degraded; its OHLC come from the
  bars present, the hour is never filled;
- up to ``MAX_BRIDGED_GAP_DAYS`` whole missing days are bridged: EMA/ADX step
  from the last day held to the next one (the missing days are not invented,
  zero-filled or back-filled; they are simply absent), and the gap is counted;
- a longer hole restarts the warmup, as before.

Under v2 every observation's lineage also carries ``degraded_day``, ``degraded_days`` and
``bridged_gap_days`` (counted within the current run) and ``warmup_until``
(the close of the run's 200th day; projected at one day per day while still
warming up). ``regime_warmup_status`` summarizes the latest one per pair.
Pure function, no I/O.
"""

from __future__ import annotations

import math
from collections.abc import Collection, Sequence
from datetime import datetime, timedelta
from typing import Any

import pandas as pd

from indodax_lab.backtest.events import MarketBar
from indodax_lab.features.technical import adx_di
from indodax_lab.runtime.context_features import (
    aggregate_intraday_bars,
    aggregate_intraday_buckets,
    contiguous_segments,
)
from indodax_lab.runtime.regime import CausalRegimeObservation, RegimeState

REGIME_POLICY_V1 = "regime-daily-adx-ema200-v1"
REGIME_POLICY_V2 = "regime-daily-adx-ema200-v2"
#: The default policy everywhere (see the module docstring).
REGIME_POLICY_ID = REGIME_POLICY_V1
REGIME_SOURCE = "daily_adx_ema200"
ADX_PERIOD = 14
EMA_PERIOD = 200
ADX_TREND = 0.20
ADX_STRONG = 0.35
#: A daily observation is stale once 36 h old (one missed daily close + slack).
REGIME_MAX_AGE = timedelta(hours=36)
#: v2: a UTC day may lack this much intraday coverage (one 1h bar) and still count, degraded.
MAX_MISSING_PER_DAY = timedelta(hours=1)
#: v2: whole missing days the indicators step over (recorded) before the warmup restarts.
MAX_BRIDGED_GAP_DAYS = 3
_DAY = timedelta(days=1)
#: policy -> (missing intraday coverage a day may have, whole missing days bridged)
_HOLE_RULES = {
    REGIME_POLICY_V1: (timedelta(0), 0),
    REGIME_POLICY_V2: (MAX_MISSING_PER_DAY, MAX_BRIDGED_GAP_DAYS),
}


def _hole_rule(policy: str) -> tuple[timedelta, int]:
    try:
        return _HOLE_RULES[policy]
    except KeyError:
        raise ValueError(f"REGIME_POLICY_UNKNOWN:{policy}") from None


def daily_bars_from_intraday(
    bars: Sequence[MarketBar], *, policy: str = REGIME_POLICY_ID
) -> list[MarketBar]:
    """UTC-day bars the policy accepts (v1: complete days only; see ``_HOLE_RULES``)."""
    return aggregate_intraday_bars(bars, hours=24, max_missing=_hole_rule(policy)[0])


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


def classify_daily_regimes(
    bars: Sequence[MarketBar],
    *,
    degraded_days: Collection[tuple[str, datetime]] = (),
    policy: str = REGIME_POLICY_ID,
) -> list[CausalRegimeObservation]:
    """One observation per closed daily bar, ordered by pair then close time.

    ``degraded_days`` names the ``(pair, day open)`` bars built from an incomplete day (v2).
    """
    observations: list[CausalRegimeObservation] = []
    degraded_set = set(degraded_days)
    bridge_days = _hole_rule(policy)[1]
    v2 = policy == REGIME_POLICY_V2
    for segment in contiguous_segments(bars, max_gap=bridge_days * _DAY):
        closes = pd.Series([float(b.close) for b in segment], dtype="float64")
        highs = pd.Series([float(b.high) for b in segment], dtype="float64")
        lows = pd.Series([float(b.low) for b in segment], dtype="float64")
        ema = closes.ewm(span=EMA_PERIOD, adjust=False, min_periods=EMA_PERIOD).mean()
        adx = adx_di(highs, lows, closes, period=ADX_PERIOD)["adx"]
        degraded_count = bridged = 0
        for i, bar in enumerate(segment):
            if i:
                bridged += (bar.open_time - segment[i - 1].close_time) // _DAY
            degraded = (bar.pair, bar.open_time) in degraded_set
            degraded_count += degraded
            warm = EMA_PERIOD - 1
            warmup_until = (
                segment[warm].close_time if i >= warm else bar.close_time + (warm - i) * _DAY
            )
            adx_v, ema_v = float(adx.iloc[i]), float(ema.iloc[i])
            regime, reason = _classify(adx_v, float(closes.iloc[i]), ema_v)
            lineage: dict[str, Any] = {
                "reason": reason,
                "adx_14": adx_v if math.isfinite(adx_v) else None,
                "ema_200": ema_v if math.isfinite(ema_v) else None,
                "close": str(bar.close),
            }
            if v2:  # v1 observations stay byte-identical to the released rule
                lineage.update(
                    degraded_day=degraded,
                    degraded_days=degraded_count,
                    bridged_gap_days=bridged,
                    warmup_until=warmup_until.isoformat(),
                )
            observations.append(
                CausalRegimeObservation(
                    observation_id=(
                        f"{policy}:{bar.pair}:{bar.close_time.isoformat()}"
                    ),
                    pair=bar.pair,
                    regime=regime,
                    source=REGIME_SOURCE,
                    policy_or_model_id=policy,
                    as_of=bar.close_time,
                    available_at=max(bar.available_at or bar.close_time, bar.close_time),
                    lineage=lineage,
                )
            )
    return observations


def regimes_for_intraday_bars(
    bars: Sequence[MarketBar], *, policy: str = REGIME_POLICY_ID
) -> list[CausalRegimeObservation]:
    """Daily regimes for an intraday replay under ``policy`` (default v1: complete days only)."""
    buckets = aggregate_intraday_buckets(bars, hours=24, max_missing=_hole_rule(policy)[0])
    degraded = {(day.pair, day.open_time) for day, missing in buckets if missing}
    return classify_daily_regimes(
        [day for day, _ in buckets], degraded_days=degraded, policy=policy
    )


def regime_warmup_status(
    observations: Sequence[CausalRegimeObservation],
) -> dict[str, dict[str, Any]]:
    """Per pair, the warmup state of its latest observation, for read models.

    ``warmup_until`` is REGIME_WARMUP_UNTIL: before it the regime is ``unknown`` and C07/C10/C13
    abstain. Counts are within the current run of days (a hole longer than the bridge restarts it).
    v1 observations do not carry these fields: they are None, never guessed.
    """
    latest: dict[str, CausalRegimeObservation] = {}
    for obs in observations:
        if obs.pair not in latest or obs.as_of >= latest[obs.pair].as_of:
            latest[obs.pair] = obs
    return {
        pair: {
            "policy": obs.policy_or_model_id,
            "as_of": obs.as_of.isoformat(),
            "regime": obs.regime.value,
            "warmup_until": obs.lineage.get("warmup_until"),
            "degraded_days": obs.lineage.get("degraded_days"),
            "bridged_gap_days": obs.lineage.get("bridged_gap_days"),
        }
        for pair, obs in sorted(latest.items())
    }


__all__ = [
    "ADX_STRONG",
    "ADX_TREND",
    "EMA_PERIOD",
    "MAX_BRIDGED_GAP_DAYS",
    "MAX_MISSING_PER_DAY",
    "REGIME_MAX_AGE",
    "REGIME_POLICY_ID",
    "REGIME_POLICY_V1",
    "REGIME_POLICY_V2",
    "classify_daily_regimes",
    "daily_bars_from_intraday",
    "regime_warmup_status",
    "regimes_for_intraday_bars",
]
