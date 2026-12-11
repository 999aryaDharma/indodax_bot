"""Causal context for forward agents, built exactly as an experiment replay builds it (E1).

An experiment derives the daily regime (C07/C10/C13), the daily / 4 h EMA tables (C08), the C14
daily trend table and the listing first-seen time (S06) from the replay's own closed bars. A
forward agent sees bars one at a time, so this keeps the closed bars seen so far per pair and
recomputes the same functions when a new bar arrives. The result feeds
`CandidateRuntime(context_provider=...)`; the feature builders still drop anything not yet
available at the decision bar.

C14's table is path-dependent, so it is built from the fixed ``C14_HISTORY_ANCHORS`` day, never
from the trimmed hourly window: with ``with_c14`` the complete days leaving the window are kept
(one small bar per day). Only Research/shadow callers that run C14 ask for it; the Production
trader does not pay for it.

No I/O, no clocks, no credentials.
"""

from __future__ import annotations

import threading
from datetime import datetime, timedelta
from typing import Any

from indodax_lab.backtest.events import MarketBar
from indodax_lab.runtime.context_features import (
    C14_HISTORY_ANCHORS,
    aggregate_intraday_bars,
    build_c14_context,
    build_mtf_context,
    c14_table_from_days,
)
from indodax_lab.runtime.regime_source import (
    REGIME_POLICY_ID,
    regime_warmup_status,
    regimes_for_intraday_bars,
)

#: About 400 days of 1h bars: EMA200 on daily bars plus ADX warmup with room to spare.
DEFAULT_MAX_BARS = 24 * 400
#: Plan features that make the runtime read the C14 table.
C14_FEATURES = frozenset({"c14_strength", "c14_target"})
_DAY = timedelta(days=1)


def replay_context(
    feature_names: Any, bars: list[MarketBar], *, regime_policy: str = REGIME_POLICY_ID
) -> dict[str, Any]:
    """The static context a replay over ``bars`` gives a runtime whose plan reads ``feature_names``.

    The daily regime always (C07, C10, C13); listing first-seen (S06), the daily / 4h EMA tables
    (C08) and the anchored C14 table (under ``mtf_context[pair]["c14"]``) only when the plan asks
    for those features. Rows become available only at their bucket close, so passing the whole
    replay's context is causal. ``regime_policy`` defaults to v1 (the released rule); v2 is only
    for a new candidate version that names it.
    """
    from indodax_lab.runtime.context_features import first_seen_by_pair

    wanted = set(feature_names)
    context: dict[str, Any] = {"regimes": regimes_for_intraday_bars(bars, policy=regime_policy)}
    if "log_listing_age_days" in wanted:
        context["listing_first_seen"] = first_seen_by_pair(bars)
    if wanted & {"daily_ema_fast", "four_hour_ema_fast"}:
        context["mtf_context"] = build_mtf_context(bars)
    if wanted & C14_FEATURES:
        mtf = context.setdefault("mtf_context", {})
        for pair, table in build_c14_context(bars, anchors=C14_HISTORY_ANCHORS).items():
            mtf.setdefault(pair, {})["c14"] = table
    return context


class CausalContextHistory:
    """Closed bars seen so far, per pair, and the replay context derived from them."""

    def __init__(
        self,
        *,
        max_bars: int = DEFAULT_MAX_BARS,
        with_c14: bool = False,
        regime_policy: str = REGIME_POLICY_ID,
    ) -> None:
        if max_bars < 1:
            raise ValueError("CONTEXT_HISTORY_MAX_BARS_INVALID")
        self._regime_policy = regime_policy
        self._max_bars = max_bars
        self._with_c14 = with_c14
        self._bars: dict[str, dict[datetime, MarketBar]] = {}
        # Complete days whose hourly bars left the window (C14 only): never trimmed.
        self._c14_days: dict[str, dict[datetime, MarketBar]] = {}
        # Lower bound of the listing age: the earliest candle ever held, not moved by trimming.
        self._first_seen: dict[str, datetime] = {}
        self._cache: dict[str, tuple[tuple[int, datetime], dict[str, Any]]] = {}
        self._lock = threading.Lock()

    def add(self, bar: MarketBar) -> None:
        with self._lock:
            held = self._bars.setdefault(bar.pair, {})
            held[bar.open_time] = bar
            if len(held) > self._max_bars:
                keys = sorted(held)
                drop = keys[: len(held) - self._max_bars]
                if self._with_c14:
                    self._keep_c14_days(bar.pair, held, keys, drop)
                for key in drop:
                    del held[key]
            first = self._first_seen.get(bar.pair)
            if first is None or bar.open_time < first:
                self._first_seen[bar.pair] = bar.open_time

    def _keep_c14_days(
        self,
        pair: str,
        held: dict[datetime, MarketBar],
        keys: list[datetime],
        drop: list[datetime],
    ) -> None:
        """Before the oldest hourly bars leave, keep the complete days they belong to."""
        kept = self._c14_days.setdefault(pair, {})
        last_day_end = max(drop).replace(hour=0, minute=0, second=0, microsecond=0) + _DAY
        span = []
        for key in keys:  # sorted: the dropped days are a prefix
            if key >= last_day_end:
                break
            span.append(held[key])
        for day in aggregate_intraday_bars(span, hours=24):
            kept.setdefault(day.open_time, day)  # a day only ever completes once

    def context(self, pair: str) -> dict[str, Any]:
        with self._lock:
            held = self._bars.get(pair)
            if not held:
                return {}
            bars = [held[key] for key in sorted(held)]
            key = (len(bars), bars[-1].close_time)
            cached = self._cache.get(pair)
            if cached is not None and cached[0] == key:
                return cached[1]
            regimes = regimes_for_intraday_bars(bars, policy=self._regime_policy)
            mtf = build_mtf_context(bars).get(pair, {})
            if self._with_c14:
                days = dict(self._c14_days.get(pair, {}))
                for day in aggregate_intraday_bars(bars, hours=24):
                    days.setdefault(day.open_time, day)
                mtf = {
                    **mtf,
                    "c14": c14_table_from_days(
                        pair, list(days.values()), anchors=C14_HISTORY_ANCHORS
                    ),
                }
            context = {
                "regimes": regimes,
                "regime_status": regime_warmup_status(regimes).get(pair),
                "mtf_context": mtf,
                "listing_first_seen": self._first_seen[pair],
            }
            self._cache[pair] = (key, context)
            return context


__all__ = ["C14_FEATURES", "DEFAULT_MAX_BARS", "CausalContextHistory", "replay_context"]
