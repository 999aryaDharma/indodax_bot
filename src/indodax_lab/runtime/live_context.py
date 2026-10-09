"""Causal context for forward agents, built exactly as an experiment replay builds it (E1).

An experiment derives the daily regime (C07/C10), the daily / 4 h EMA tables (C08) and the listing
first-seen time (S06) from the replay's own closed bars. A forward agent sees bars one at a time,
so this keeps the closed bars seen so far per pair and recomputes the same functions when a new bar
arrives. The result feeds `CandidateRuntime(context_provider=...)`; the feature builders still
drop anything not yet available at the decision bar.

No I/O, no clocks, no credentials.
"""

from __future__ import annotations

import threading
from datetime import datetime
from typing import Any

from indodax_lab.backtest.events import MarketBar
from indodax_lab.runtime.context_features import build_mtf_context
from indodax_lab.runtime.regime_source import regimes_for_intraday_bars

#: About 400 days of 1h bars: EMA200 on daily bars plus ADX warmup with room to spare.
DEFAULT_MAX_BARS = 24 * 400


def replay_context(feature_names: Any, bars: list[MarketBar]) -> dict[str, Any]:
    """The static context a replay over ``bars`` gives a runtime whose plan reads ``feature_names``.

    The daily regime always (C07, C10); listing first-seen (S06) and the daily / 4h EMA tables
    (C08) only when the plan asks for those features. Rows become available only at their bucket
    close, so passing the whole replay's context is causal.
    """
    from indodax_lab.runtime.context_features import first_seen_by_pair

    wanted = set(feature_names)
    context: dict[str, Any] = {"regimes": regimes_for_intraday_bars(bars)}
    if "log_listing_age_days" in wanted:
        context["listing_first_seen"] = first_seen_by_pair(bars)
    if wanted & {"daily_ema_fast", "four_hour_ema_fast"}:
        context["mtf_context"] = build_mtf_context(bars)
    return context


class CausalContextHistory:
    """Closed bars seen so far, per pair, and the replay context derived from them."""

    def __init__(self, *, max_bars: int = DEFAULT_MAX_BARS) -> None:
        if max_bars < 1:
            raise ValueError("CONTEXT_HISTORY_MAX_BARS_INVALID")
        self._max_bars = max_bars
        self._bars: dict[str, dict[datetime, MarketBar]] = {}
        # Lower bound of the listing age: the earliest candle ever held, not moved by trimming.
        self._first_seen: dict[str, datetime] = {}
        self._cache: dict[str, tuple[tuple[int, datetime], dict[str, Any]]] = {}
        self._lock = threading.Lock()

    def add(self, bar: MarketBar) -> None:
        with self._lock:
            held = self._bars.setdefault(bar.pair, {})
            held[bar.open_time] = bar
            if len(held) > self._max_bars:
                for key in sorted(held)[: len(held) - self._max_bars]:
                    del held[key]
            first = self._first_seen.get(bar.pair)
            if first is None or bar.open_time < first:
                self._first_seen[bar.pair] = bar.open_time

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
            context = {
                "regimes": regimes_for_intraday_bars(bars),
                "mtf_context": build_mtf_context(bars).get(pair, {}),
                "listing_first_seen": self._first_seen[pair],
            }
            self._cache[pair] = (key, context)
            return context


__all__ = ["DEFAULT_MAX_BARS", "CausalContextHistory"]
