"""Daily trend ensemble (C14): Donchian breakouts on complete UTC days, 10/20/40/80-day lookbacks.

Pre-registered (2026-12-10, before any C14 result; evidence for the family: Liu-Tsyvinski RFS
2021 time-series momentum, Zarattini-Pagani-Barbon 2025 Donchian ensemble). Nothing is tuned.

Per lookback L, on complete UTC daily bars derived from the closed 1h bars (a day missing any
hour does not exist, and the channels restart after a missing day, so nothing crosses a hole):

- up-trend starts when the daily close is above the highest high of the previous L days;
- it ends when the close falls below the midpoint of the previous L days' channel;
- otherwise the lookback keeps its state. The first L days of a segment are unknown.

Strength = share of lookbacks in an up-trend (0, .25, .5, .75 or 1; unknown while any lookback
warms up). Target LONG when strength >= 0.5, back to FLAT only at strength <= 0.25 and after at
least 3 daily closes in the trade (``strategies/turnover.py``). With four lookbacks no strength
lies strictly between 0.25 and 0.5, so the ensemble-level band never holds a state on its own;
the per-lookback rule (enter above the channel, leave below its midpoint) is the hysteresis that
matters.

``c14_decide`` reads the event bar's own row, which carries the latest COMPLETE day's target
(``c14_target``, ``c14_decision_ts``: ``join_c14_context`` over the table of
``runtime/context_features.py: build_c14_context``). LONG -> BUY, only on the bar that closes
that day (``as_of == c14_decision_ts``), with a fixed disaster stop ``disaster_stop_pct`` below
the close (the exit state must leave it fixed, as for C13), so a stop-out is re-bought at the
next day close that is still LONG, never within the hour; FLAT -> SELL on any bar (capped to what
is held); unknown, stale (> ``max_daily_age_hours``) or a configuration other than the
pre-registered one -> abstain. Strategies only emit intents, never orders.
"""

from __future__ import annotations

import math
from datetime import timedelta
from decimal import Decimal
from pathlib import Path

import pandas as pd

from indodax_lab.backtest.costs import OrderSide
from indodax_lab.contracts.decision import SignalIntent
from indodax_lab.strategies.base import DecisionFrame, StrategySpecification
from indodax_lab.strategies.registry import StrategyRegistry
from indodax_lab.strategies.turnover import hysteresis_with_min_hold

C14_LOOKBACK_DAYS = (10, 20, 40, 80)
C14_ENTER_STRENGTH = 0.5
C14_EXIT_STRENGTH = 0.25
C14_MIN_HOLD_DAYS = 3
_PREREGISTERED = {
    "lookback_days": list(C14_LOOKBACK_DAYS),
    "enter_strength": C14_ENTER_STRENGTH,
    "exit_strength": C14_EXIT_STRENGTH,
    "min_hold_days": C14_MIN_HOLD_DAYS,
}
# A SELL asks for everything; the risk stage caps it to the held quantity.
SELL_ALL_QTY = Decimal("1000000000")
_DAY = timedelta(days=1)


def load_c14_specification(
    config_path: str | Path = "configs/strategies/C14_v1.yaml",
) -> StrategySpecification:
    return StrategyRegistry().load_specification_from_yaml(config_path)


def donchian_states(daily: pd.DataFrame, lookbacks: tuple[int, ...]) -> pd.DataFrame:
    """Per-lookback up-trend state (1.0 / 0.0, NaN while warming up) for each complete day.

    ``daily`` is indexed by the UTC day start with ``high``, ``low``, ``close``. The channel of
    day d uses days d-L..d-1 only, inside one run of consecutive days.
    """
    daily = daily.sort_index()
    segment = (daily.index.to_series().diff() != _DAY).cumsum()
    out = pd.DataFrame(index=daily.index)
    for lookback in lookbacks:
        if lookback < 1:
            raise ValueError("C14_LOOKBACK_INVALID")
        grouped = daily.groupby(segment)
        upper = grouped["high"].transform(
            lambda s, n=lookback: s.shift(1).rolling(n, min_periods=n).max()
        )
        lower = grouped["low"].transform(
            lambda s, n=lookback: s.shift(1).rolling(n, min_periods=n).min()
        )
        mid = (upper + lower) / 2.0
        states: list[float] = []
        prev_segment, state = None, math.nan
        for close, up, md, seg in zip(daily["close"], upper, mid, segment, strict=True):
            if seg != prev_segment:
                prev_segment, state = seg, math.nan
            if math.isnan(up) or math.isnan(md):
                state = math.nan
            elif close > up:
                state = 1.0
            elif close < md or math.isnan(state):
                state = 0.0  # a lookback's first known day starts flat unless it breaks out
            states.append(state)
        out[f"state_{lookback}"] = states
    return out


def daily_trend_table(
    daily: pd.DataFrame,
    *,
    lookbacks: tuple[int, ...] = C14_LOOKBACK_DAYS,
    enter: float = C14_ENTER_STRENGTH,
    exit: float = C14_EXIT_STRENGTH,
    min_hold: int = C14_MIN_HOLD_DAYS,
) -> pd.DataFrame:
    """``daily`` plus per-lookback states, ``strength`` and LONG/FLAT ``target`` (NaN unknown)."""
    states = donchian_states(daily, lookbacks)
    # mean() over a row with a NaN state stays NaN: no partial ensemble.
    strength = states.mean(axis=1, skipna=False)
    table = daily.sort_index().join(states)
    table["strength"] = strength
    table["target"] = hysteresis_with_min_hold(
        strength.tolist(), enter=enter, exit=exit, min_hold=min_hold
    )
    return table


#: Context table column -> row column read by ``c14_decide``.
C14_ROW_COLUMNS = {
    "strength": "c14_strength", "target": "c14_target", "decision_ts": "c14_decision_ts",
}


def join_c14_context(rows: pd.DataFrame, table: pd.DataFrame | None) -> pd.DataFrame:
    """As-of join of the C14 day table onto feature rows: a day is visible from its
    ``row_ready_at`` on, never earlier; no table or no ready day -> NaN (the strategy abstains)."""
    out = rows.copy()
    for column in C14_ROW_COLUMNS.values():
        out[column] = pd.Series([pd.NA] * len(out), index=out.index, dtype="object")
    if table is None or table.empty or out.empty:
        return out
    ready = table.sort_values(["row_ready_at", "decision_ts"]).reset_index(drop=True)
    ready_ns = pd.DatetimeIndex(pd.to_datetime(ready["row_ready_at"], utc=True)).asi8
    signal_ns = pd.DatetimeIndex(pd.to_datetime(out["decision_ts"], utc=True)).asi8
    idx = ready_ns.searchsorted(signal_ns, side="right") - 1
    for source, column in C14_ROW_COLUMNS.items():
        values = ready[source].to_numpy()
        out[column] = [values[k] if k >= 0 else pd.NA for k in idx]
    return out


def c14_decide(
    frame: DecisionFrame, spec: StrategySpecification | None = None
) -> list[SignalIntent]:
    spec = spec or load_c14_specification()
    params = spec.parameters
    # The daily table is built with the pre-registered constants: any other value is refused.
    for key, expected in _PREREGISTERED.items():
        value = params.get(key, expected)
        if (list(value) if isinstance(value, (list, tuple)) else value) != expected:
            return []
    stop_pct = float(params.get("disaster_stop_pct", 0.15))
    max_age = timedelta(hours=float(params.get("max_daily_age_hours", 36)))
    desired_qty = Decimal(str(params.get("desired_qty", "0.1")))
    if not 0.0 < stop_pct < 1.0:
        return []
    as_of = pd.Timestamp(frame.as_of)
    intents: list[SignalIntent] = []
    for pair in frame.eligible_pairs:
        rows = frame.get_pair_features(pair)
        if rows.empty:
            continue
        row = rows.iloc[-1]
        if pd.to_datetime(row["decision_ts"], utc=True) != as_of:
            continue  # the event bar's own row only, never an older one
        target, day_ts = row.get("c14_target"), row.get("c14_decision_ts")
        if target is None or day_ts is None or pd.isna(target) or pd.isna(day_ts):
            continue
        if as_of - pd.to_datetime(day_ts, utc=True) > max_age:
            continue  # the latest complete day is too old: a hole, not a signal
        try:
            close = float(row["close"])
        except (KeyError, TypeError, ValueError):
            continue
        if not math.isfinite(close) or close <= 0.0:
            continue
        stamp = int(frame.as_of.timestamp())
        if float(target) == 1.0:
            if pd.to_datetime(day_ts, utc=True) != as_of:
                continue  # entries only at the day close the target belongs to
            intents.append(SignalIntent(
                intent_id=f"c14_{pair}_{stamp}", decision_ts=frame.as_of, pair=pair,
                side=OrderSide.BUY, desired_qty=desired_qty, limit_price=Decimal(str(close)),
                stop_loss=Decimal(str(close * (1.0 - stop_pct))), strategy_id=spec.strategy_id,
            ))
        elif float(target) == 0.0:
            intents.append(SignalIntent(
                intent_id=f"c14_{pair}_{stamp}_exit", decision_ts=frame.as_of, pair=pair,
                side=OrderSide.SELL, desired_qty=SELL_ALL_QTY, limit_price=Decimal(str(close)),
                strategy_id=spec.strategy_id,
            ))
    return intents


__all__ = [
    "C14_ENTER_STRENGTH",
    "C14_EXIT_STRENGTH",
    "C14_LOOKBACK_DAYS",
    "C14_MIN_HOLD_DAYS",
    "C14_ROW_COLUMNS",
    "c14_decide",
    "daily_trend_table",
    "donchian_states",
    "join_c14_context",
    "load_c14_specification",
]
