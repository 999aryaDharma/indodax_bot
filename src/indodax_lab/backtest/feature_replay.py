"""Feature replay adapter: loads parquet feature sets and builds causal DecisionFrames (STRAT-02).

This module bridges materialized feature parquets (produced by build_features CLI)
to the ReplayBacktestEngine interface.  All temporal invariants are enforced:

- available_at (row_ready_at) must be <= decision_ts  (no future leakage)
- as-of join is strictly backward-only (no ffill / no bfill)
- context 1h rows must be available BEFORE the 5m signal decision_ts
- ineligible rows (warmup, missing data) are excluded — never treated as neutral
- all timestamps are UTC-aware; naive timestamps are rejected
- pair is matched exactly; cross-pair context is rejected
"""

from __future__ import annotations

import logging
import math
from collections.abc import Mapping, Sequence
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    import numpy as np

import pandas as pd

from indodax_lab.backtest.events import MarketBar
from indodax_lab.strategies.base import DecisionFrame, create_decision_frame
from indodax_lab.strategies.multitimeframe import align_closed_context

UTC = UTC
logger = logging.getLogger(__name__)

# C02 feature columns computed by ``build_c02_feature_rows`` (RP-02).
C02_FEATURE_COLUMNS = ("ema_fast", "ema_slow", "atr_14")


def _ensure_utc(dt: datetime, field_name: str) -> datetime:
    if dt.tzinfo is None or dt.utcoffset() != timedelta(0):
        raise ValueError(f"UTC_TIMEZONE_AWARE_REQUIRED:{field_name}")
    return dt


def _check_naive_timestamps(series: pd.Series, col_name: str) -> None:
    """Reject native datetime objects that have no tzinfo (naive)."""
    if hasattr(series, "dt"):
        # Proper DatetimeTZDtype — check it is UTC
        tz = getattr(series.dt, "tz", None)
        if tz is None:
            raise ValueError(f"UTC_TIMEZONE_AWARE_REQUIRED: column {col_name!r} has no timezone")
        return
    # Object dtype: may contain Python datetime objects
    for val in series:
        if val is None or (hasattr(val, "__class__") and val.__class__.__name__ == "NaTType"):
            continue
        if isinstance(val, datetime):
            if val.tzinfo is None:
                raise ValueError(
                    f"UTC_TIMEZONE_AWARE_REQUIRED: column {col_name!r} contains naive datetime {val!r}"
                )


def validate_no_future_leakage(df: pd.DataFrame) -> None:
    """Verify that row_ready_at <= decision_ts for every row.

    Raises ValueError if:
    - ``row_ready_at`` column is missing
    - any timestamp is not UTC-aware (naive datetimes are rejected)
    - any row_ready_at > decision_ts
    """
    if "row_ready_at" not in df.columns:
        raise ValueError("row_ready_at column required in feature DataFrame")
    if "decision_ts" not in df.columns:
        raise ValueError("decision_ts column required in feature DataFrame")

    # Detect naive datetime objects BEFORE pd.to_datetime silently localises them
    _check_naive_timestamps(df["decision_ts"], "decision_ts")
    _check_naive_timestamps(df["row_ready_at"], "row_ready_at")

    decision_ts = pd.to_datetime(df["decision_ts"], utc=True, errors="coerce")
    row_ready_at = pd.to_datetime(df["row_ready_at"], utc=True, errors="coerce")

    if decision_ts.isna().any() or row_ready_at.isna().any():
        raise ValueError("UTC_TIMEZONE_AWARE_REQUIRED: timestamps must be UTC-aware")

    future_mask = row_ready_at > decision_ts
    if future_mask.any():
        bad = df.loc[future_mask, ["decision_ts", "row_ready_at"]].head(3).to_dict("records")
        raise ValueError(f"FUTURE_LEAKAGE: row_ready_at > decision_ts in {len(df[future_mask])} rows. Examples: {bad}")


class FeatureReplayConfig:
    """Immutable configuration for FeatureReplayAdapter.

    Attributes
    ----------
    pair:
        Trading pair to replay (e.g. "btc_idr").
    signal_interval:
        Interval of signal feature rows (e.g. "5m").
    context_interval:
        Interval of context feature rows (e.g. "1h").
    require_context:
        If True (default), missing context rows will raise ValueError rather
        than silently continue.  Never silently bfill or treat as neutral.
    """

    __slots__ = ("pair", "signal_interval", "context_interval", "require_context")

    def __init__(
        self,
        pair: str,
        signal_interval: str,
        context_interval: str,
        require_context: bool = True,
    ) -> None:
        if not pair:
            raise ValueError("CONFIG_PAIR_REQUIRED: pair must be a non-empty string")
        if not signal_interval:
            raise ValueError("CONFIG_SIGNAL_INTERVAL_REQUIRED")
        if not context_interval:
            raise ValueError("CONFIG_CONTEXT_INTERVAL_REQUIRED")
        # Use object.__setattr__ to make effectively immutable via __setattr__ override
        object.__setattr__(self, "pair", pair)
        object.__setattr__(self, "signal_interval", signal_interval)
        object.__setattr__(self, "context_interval", context_interval)
        object.__setattr__(self, "require_context", require_context)

    def __setattr__(self, name: str, value: object) -> None:
        raise AttributeError("FeatureReplayConfig is immutable")

    def __repr__(self) -> str:
        return (
            f"FeatureReplayConfig(pair={self.pair!r}, "
            f"signal_interval={self.signal_interval!r}, "
            f"context_interval={self.context_interval!r})"
        )


class FeatureReplayAdapter:
    """Causal feature adapter for replay backtest.

    Builds a ``DecisionFrame`` from signal and context feature DataFrames,
    enforcing all temporal invariants required by the research lab.

    The adapter is stateless and may be called once per bar in the replay loop.
    """

    def __init__(self, config: FeatureReplayConfig) -> None:
        self.config = config

    def build_decision_frame(
        self,
        signal_rows: pd.DataFrame,
        context_rows: pd.DataFrame,
        as_of: datetime,
        available_cash_idr: Decimal | None = None,
    ) -> DecisionFrame:
        """Construct a causal DecisionFrame at *as_of*.

        Steps
        -----
        1. Validate *as_of* is UTC-aware.
        2. Filter signal_rows to eligible rows with decision_ts <= as_of and row_ready_at <= as_of.
        3. If context_rows are provided:
           a. Filter to rows available at as_of (row_ready_at <= as_of).
           b. Run align_closed_context (backward as-of join).
           c. Fail closed if any signal row has no context available.
        4. Return DecisionFrame.
        """
        _ensure_utc(as_of, "as_of")

        # --- 1. Handle empty signal DataFrame ---
        if signal_rows.empty:
            return create_decision_frame(
                features=pd.DataFrame(),
                as_of=as_of,
                available_cash_idr=available_cash_idr,
            )

        # --- 2. Validate & filter signal rows ---
        sig = signal_rows.copy()
        sig["decision_ts"] = pd.to_datetime(sig["decision_ts"], utc=True)
        sig["row_ready_at"] = pd.to_datetime(sig["row_ready_at"], utc=True)

        if sig["decision_ts"].isna().any() or sig["row_ready_at"].isna().any():
            raise ValueError("UTC_TIMEZONE_AWARE_REQUIRED: signal timestamps must be UTC-aware")

        # Future leakage check
        future_mask = sig["row_ready_at"] > sig["decision_ts"]
        if future_mask.any():
            raise ValueError("FUTURE_LEAKAGE: row_ready_at > decision_ts in signal rows")

        # Exclude rows beyond as_of
        sig = sig[sig["decision_ts"] <= pd.Timestamp(as_of)]
        sig = sig[sig["row_ready_at"] <= pd.Timestamp(as_of)]

        # Exclude ineligible (warmup, missing data)
        if "eligible" in sig.columns:
            sig = sig[sig["eligible"] == True]

        # Filter to configured pair only
        if "pair" in sig.columns:
            sig = sig[sig["pair"] == self.config.pair]

        # --- 3. Handle context rows ---
        if not context_rows.empty:
            ctx = context_rows.copy()
            ctx["decision_ts"] = pd.to_datetime(ctx["decision_ts"], utc=True)
            ctx["row_ready_at"] = pd.to_datetime(ctx["row_ready_at"], utc=True)

            if ctx["decision_ts"].isna().any() or ctx["row_ready_at"].isna().any():
                raise ValueError("UTC_TIMEZONE_AWARE_REQUIRED: context timestamps must be UTC-aware")

            # Filter context to configured pair only
            if "pair" in ctx.columns:
                ctx_pair = ctx[ctx["pair"] == self.config.pair]
                has_other_pairs = len(ctx[ctx["pair"] != self.config.pair]) > 0
                if ctx_pair.empty and has_other_pairs:
                    raise ValueError(
                        f"PAIR_MISMATCH: context rows contain pairs other than {self.config.pair!r} "
                        "but no rows for the configured pair"
                    )
                ctx = ctx_pair

            # Filter context available at as_of
            ctx = ctx[ctx["row_ready_at"] <= pd.Timestamp(as_of)]

            # For backward-only as-of join we need signal rows to align against.
            # If signal is now empty, no need to join.
            if sig.empty:
                pass  # will return empty frame below
            elif ctx.empty and self.config.require_context:
                raise ValueError(
                    "MTF_CONTEXT_UNAVAILABLE: no context rows available at as_of "
                    f"{as_of.isoformat()} for pair {self.config.pair!r}. "
                    "Fail-closed: context is required and must not be silently skipped."
                )
            elif not ctx.empty:
                # align_closed_context enforces: backward-only, pair-match, availability guard
                try:
                    sig = align_closed_context(
                        signal_rows=sig,
                        context_rows=ctx,
                        signal_ts="decision_ts",
                        context_ts="decision_ts",
                        context_ready="row_ready_at",
                        pair_column="pair",
                    )
                except ValueError as exc:
                    # Re-raise with context so tests can match on ValueError
                    raise ValueError(f"MTF_CONTEXT_ALIGNMENT_FAILED: {exc}") from exc

        elif self.config.require_context:
            # Empty context_rows DataFrame and context is required → fail closed
            # But only if signal_rows were non-empty (we have something to align)
            if not sig.empty:
                raise ValueError(
                    "MTF_CONTEXT_UNAVAILABLE: context_rows is empty but context is required. "
                    "Fail-closed: missing context must not be treated as neutral."
                )

        return create_decision_frame(
            features=sig, as_of=as_of, available_cash_idr=available_cash_idr
        )


def load_bars_from_parquet(
    path: Path,
    pair: str,
    *,
    start_dt: datetime | None = None,
    end_dt: datetime | None = None,
) -> list[MarketBar]:
    """Load OHLCV rows from a parquet file and convert to ``MarketBar`` objects.

    Parameters
    ----------
    path:
        Path to parquet file containing candle data.
    pair:
        Trading pair name to assign to all bars (e.g. "btc_idr").
    start_dt:
        Optional UTC-aware lower bound on open_time (inclusive).
    end_dt:
        Optional UTC-aware upper bound on open_time (exclusive).

    Returns
    -------
    list[MarketBar]
        Sorted ascending by open_time.  All timestamps are UTC-aware.
    """
    import pyarrow.parquet as pq

    # Use ParquetFile.read() (not read_table) so pyarrow reads the single file
    # without attempting to merge Hive partition schemas across files.
    # This avoids the 'string vs dictionary' schema conflict on the 'interval' column.
    _REQUIRED_COLS = ["open_time", "close_time", "open", "high", "low", "close",
                      "base_volume", "quote_volume"]
    pf = pq.ParquetFile(path)
    schema_names = pf.schema_arrow.names
    cols_to_read = [c for c in _REQUIRED_COLS if c in schema_names]
    table = pf.read(columns=cols_to_read)
    df = table.to_pandas()

    # Normalize timestamps to UTC-aware
    for col in ("open_time", "close_time"):
        if col in df.columns:
            df[col] = pd.to_datetime(df[col], utc=True)

    if start_dt is not None:
        _ensure_utc(start_dt, "start_dt")
        df = df[df["open_time"] >= pd.Timestamp(start_dt)]
    if end_dt is not None:
        _ensure_utc(end_dt, "end_dt")
        df = df[df["open_time"] < pd.Timestamp(end_dt)]

    df = df.sort_values("open_time").reset_index(drop=True)

    def _to_dec_str(val) -> str | None:
        """A parquet field as a clean Decimal string; None when missing or not finite."""
        if val is None or val is pd.NaT:
            return None
        try:
            if not math.isfinite(float(val)):
                return None
        except (TypeError, ValueError):
            pass
        text = str(val).strip()
        if not text or text.lower() in ("none", "nan", "inf", "-inf", "nat"):
            return None
        return text

    bars: list[MarketBar] = []
    for _, row in df.iterrows():
        fields = {
            name: _to_dec_str(row.get(name))
            for name in ("open", "high", "low", "close", "base_volume")
        }
        missing = sorted(name for name, value in fields.items() if value is None)
        # shortcut: quote_volume is null in every local candle dataset and MarketBar requires a
        # Decimal, so a missing value stays "0" as before (same as paper/live_feed.py); make
        # MarketBar.quote_volume Optional before any decision path reads it.
        fields["quote_volume"] = _to_dec_str(row.get("quote_volume")) or "0"
        if missing:
            # Unknown is never zero: the bar is left out with a named reason, not priced at 0.
            logger.warning(
                "BAR_EXCLUDED_NON_FINITE_FIELD:%s:%s:%s",
                pair, row["open_time"].isoformat(), ",".join(missing),
            )
            continue
        bars.append(
            MarketBar(
                pair=pair,
                open_time=row["open_time"].to_pydatetime(),
                close_time=row["close_time"].to_pydatetime(),
                **fields,
            )
        )

    return bars


def load_bars_from_parquet_dir(
    bronze_dir: Path,
    pair: str,
    interval: str,
    *,
    start_dt: datetime | None = None,
    end_dt: datetime | None = None,
) -> list[MarketBar]:
    """Load and merge OHLCV bars from a partitioned parquet directory.

    Expects Hive-style layout:
    ``<bronze_dir>/dataset=candles/schema=v1/interval=<interval>/pair=<pair>/year=YYYY/month=MM/part-*.parquet``

    Parameters
    ----------
    bronze_dir:
        Root bronze directory (e.g. ``lab-data-5m/bronze``).
    pair:
        Trading pair (e.g. ``btc_idr``).
    interval:
        Bar interval string (e.g. ``5m``, ``1h``).
    start_dt, end_dt:
        Optional UTC-aware filters on open_time.

    Returns
    -------
    list[MarketBar]
        Sorted ascending by open_time, deduplicated.
    """
    pair_dir = bronze_dir / "dataset=candles" / "schema=v1" / f"interval={interval}" / f"pair={pair}"
    if not pair_dir.exists():
        raise FileNotFoundError(
            f"PARQUET_DIR_NOT_FOUND: {pair_dir}. "
            f"Check that lab-data directory exists and contains pair={pair!r} interval={interval!r}."
        )

    parquet_files = sorted(pair_dir.rglob("part-*.parquet"))
    if not parquet_files:
        raise FileNotFoundError(f"NO_PARQUET_FILES: {pair_dir}")

    all_bars: list[MarketBar] = []
    seen_open_times: set = set()

    for fpath in parquet_files:
        file_bars = load_bars_from_parquet(fpath, pair=pair, start_dt=start_dt, end_dt=end_dt)
        for bar in file_bars:
            key = (bar.pair, bar.open_time)
            if key not in seen_open_times:
                seen_open_times.add(key)
                all_bars.append(bar)

    all_bars.sort(key=lambda b: b.open_time)
    return all_bars


def build_c02_feature_rows(
    bars: Sequence[MarketBar],
    *,
    fast_period: int = 20,
    slow_period: int = 50,
    atr_period: int = 14,
) -> pd.DataFrame:
    """Compute causal C02 feature rows from closed bars (RP-02).

    Reuses the FEAT-02 golden transforms: ``ema_fast``/``ema_slow`` use the
    pinned EMA policy (first-observation seed, ``adjust=False``) and ``atr_14``
    uses the Wilder average true range. Each row is one closed bar with
    ``decision_ts == row_ready_at == bar close_time`` (closed-bar
    availability). A row is ``eligible`` only when all three indicators are
    finite and positive — warmup rows are excluded, never treated as neutral.

    The bars must already be sorted ascending by ``close_time`` and causal
    (no future rows); this function performs no temporal filtering itself.
    """
    import math

    from indodax_lab.features.technical import atr as atr_transform

    columns = [
        "pair",
        "decision_ts",
        "row_ready_at",
        "eligible",
        "close",
        "high",
        "low",
        "ema_fast",
        "ema_slow",
        "atr_14",
    ]
    if not bars:
        return pd.DataFrame(columns=columns)

    closes = pd.Series([float(bar.close) for bar in bars], dtype="float64")
    highs = pd.Series([float(bar.high) for bar in bars], dtype="float64")
    lows = pd.Series([float(bar.low) for bar in bars], dtype="float64")

    # Plain arrays: indexing a Series per row dominated the cost of every replayed bar.
    ema_fast = closes.ewm(span=fast_period, adjust=False).mean().to_numpy()
    ema_slow = closes.ewm(span=slow_period, adjust=False).mean().to_numpy()
    atr_values = atr_transform(highs, lows, closes, atr_period).to_numpy()

    rows = []
    for index, bar in enumerate(bars):
        fast_value = ema_fast[index]
        slow_value = ema_slow[index]
        atr_value = atr_values[index]
        eligible = (
            math.isfinite(fast_value)
            and math.isfinite(slow_value)
            and math.isfinite(atr_value)
            and fast_value > 0
            and slow_value > 0
            and atr_value > 0
        )
        rows.append(
            {
                "pair": bar.pair,
                "decision_ts": bar.close_time,
                "row_ready_at": bar.close_time,
                "eligible": eligible,
                "close": bar.close,
                "high": bar.high,
                "low": bar.low,
                "ema_fast": fast_value,
                "ema_slow": slow_value,
                "atr_14": atr_value,
            }
        )
    return pd.DataFrame(rows, columns=columns)


def build_c07_feature_rows(
    bars: Sequence[MarketBar],
    *,
    regimes: Sequence[Any] | None = None,
    bb_period: int = 20,
    bb_std: float = 2.0,
    rsi_period: int = 14,
    adx_period: int = 14,
    atr_period: int = 14,
    max_regime_age: timedelta | None = None,
) -> pd.DataFrame:
    """Compute causal C07 feature rows from closed bars and causal regimes.

    Columns include:
    - pair, decision_ts, row_ready_at, eligible
    - close, high, low
    - bb_width, bb_z (Bollinger bands)
    - rsi_14 (Wilder RSI)
    - adx_14, di_spread_14 (ADX / DI family)
    - regime (causal regime string or None)
    - atr_14 (Wilder ATR)
    """
    import math

    from indodax_lab.features.technical import (
        adx_di,
        bollinger_features,
    )
    from indodax_lab.features.technical import (
        atr as atr_transform,
    )
    from indodax_lab.features.technical import (
        rsi as rsi_transform,
    )

    columns = [
        "pair",
        "decision_ts",
        "row_ready_at",
        "eligible",
        "close",
        "high",
        "low",
        "bb_width",
        "bb_z",
        "rsi_14",
        "adx_14",
        "di_spread_14",
        "regime",
        "atr_14",
    ]
    if not bars:
        return pd.DataFrame(columns=columns)

    closes = pd.Series([float(bar.close) for bar in bars], dtype="float64")
    highs = pd.Series([float(bar.high) for bar in bars], dtype="float64")
    lows = pd.Series([float(bar.low) for bar in bars], dtype="float64")

    bb_df = bollinger_features(closes, period=bb_period, stddev=bb_std)
    rsi_values = rsi_transform(closes, rsi_period)
    adx_df = adx_di(highs, lows, closes, period=adx_period)
    atr_values = atr_transform(highs, lows, closes, atr_period)

    bb_width_arr = bb_df["bb_width"].to_numpy()
    bb_z_arr = bb_df["bb_z"].to_numpy()
    rsi_arr = rsi_values.to_numpy()
    adx_arr = adx_df["adx"].to_numpy()
    di_spread_arr = adx_df["di_spread"].to_numpy()
    atr_arr = atr_values.to_numpy()

    if regimes:
        # Keep only observations that can match some row of this window: available by the last
        # close and, with an age bound, not older than it allows at the first close. The per-row
        # match below is unchanged; this only stops a long replay rescanning its whole history.
        window_pairs = {bar.pair for bar in bars}
        last_close = max(bar.close_time for bar in bars)
        oldest = (
            min(bar.close_time for bar in bars) - max_regime_age
            if max_regime_age is not None
            else None
        )
        regimes = [
            r
            for r in regimes
            if getattr(r, "pair", None) in window_pairs
            and r.available_at <= last_close
            and (oldest is None or r.as_of >= oldest)
        ]

    rows = []
    for index, bar in enumerate(bars):
        bb_width_val = bb_width_arr[index]
        bb_z_val = bb_z_arr[index]
        rsi_val = rsi_arr[index]
        adx_val = adx_arr[index]
        di_spread_val = di_spread_arr[index]
        atr_val = atr_arr[index]

        # Match causal regime observation at or before bar.close_time
        regime_val: str | None = None
        if regimes:
            bar_close = bar.close_time
            eligible_regimes = [
                r
                for r in regimes
                if getattr(r, "pair", None) == bar.pair
                and (
                    r.is_causally_available(bar_close)
                    if hasattr(r, "is_causally_available")
                    else r.available_at <= bar_close
                )
                and (max_regime_age is None or (bar_close - r.as_of) <= max_regime_age)
                and getattr(r, "freshness", "FRESH").upper() == "FRESH"
            ]
            if eligible_regimes:
                latest = max(eligible_regimes, key=lambda r: (r.as_of, r.available_at))
                raw_state = latest.regime
                regime_val = (
                    raw_state.value if hasattr(raw_state, "value") else str(raw_state).lower()
                )

        eligible = (
            math.isfinite(bb_width_val)
            and math.isfinite(bb_z_val)
            and math.isfinite(rsi_val)
            and math.isfinite(adx_val)
            and math.isfinite(di_spread_val)
            and math.isfinite(atr_val)
            and bb_width_val > 0
            and atr_val > 0
        )

        rows.append(
            {
                "pair": bar.pair,
                "decision_ts": bar.close_time,
                "row_ready_at": bar.close_time,
                "eligible": eligible,
                "close": bar.close,
                "high": bar.high,
                "low": bar.low,
                "bb_width": bb_width_val,
                "bb_z": bb_z_val,
                "rsi_14": rsi_val,
                "adx_14": adx_val,
                "di_spread_14": di_spread_val,
                "regime": regime_val,
                "atr_14": atr_val,
            }
        )

    return pd.DataFrame(rows, columns=columns)


# Technical features each additional built-in strategy reads, in the order the runtime plan pins
# them. `close`, `high`, `low` and `base_volume` are always present on every row.
STRATEGY_FEATURE_COLUMNS: dict[str, tuple[str, ...]] = {
    "C01": ("atr_14",),
    "C03": ("atr_14",),
    "C05": ("atr_14",),
    "C06": ("adx_14", "di_spread_14", "atr_14"),
    "C09": ("vwap_dev_24_1h", "ema20_slope_5_1h", "adx_14_1h", "atr_14"),
    "S02": ("atr_14",),
    "S03": ("volume_z_20_1h", "log_ret_24_1h", "atr_pct_14_1h", "pump_manipulation_flag"),
    "S06": ("log_ret_24_1h", "atr_pct_14_1h", "bar_completeness_24_1h", "log_listing_age_days"),
    "C08": (
        "atr_14",
        "lower_prev_20_high",
        "daily_close",
        "daily_ema_fast",
        "daily_ema_slow",
        "four_hour_close",
        "four_hour_ema_fast",
        "four_hour_ema_slow",
    ),
    # C14 reads the anchored daily trend table (`mtf_context["c14"]`, runtime/context_features).
    "C14": ("atr_14", "c14_strength", "c14_target"),
}

#: Components whose features need context the bar window alone cannot supply (listing age,
#: higher-timeframe EMA tables, the C14 daily table): the runtime must be given that context.
CONTEXT_COMPONENTS = frozenset({"S06", "C08", "C14"})


#: S03 pump-manipulation rule (owner decision 2026-10-07): a bar is raw-flagged when its 1-bar
#: return exceeds 3 x ATR% with volume z > 4, or its 24 h log return exceeds 0.25; the flagged
#: bar and the 24 bars after it block entries.
PUMP_ATR_MULTIPLE = 3.0
PUMP_VOLUME_Z = 4.0
PUMP_LOG_RETURN_24H = 0.25
PUMP_COOLDOWN_BARS = 24
#: C08 trigger: previous 20-bar high (current bar excluded).
TRIGGER_LOOKBACK_BARS = 20
_MTF_PREFIXES = ("daily", "four_hour")
_MTF_VALUE_NAMES = ("close", "ema_fast", "ema_slow")
_MTF_FEATURES = frozenset(f"{p}_{n}" for p in _MTF_PREFIXES for n in _MTF_VALUE_NAMES)
#: C14 columns joined from `mtf_context["c14"]` by `strategies.c14.join_c14_context`.
_C14_FEATURES = frozenset({"c14_strength", "c14_target"})
#: Features filled by an as-of join after the per-bar pass.
_JOINED_FEATURES = _MTF_FEATURES | _C14_FEATURES
#: Features that need bar timestamps or external context, not just OHLCV arrays.
_BAR_AWARE_FEATURES = frozenset(
    {"pump_manipulation_flag", "bar_completeness_24_1h", "log_listing_age_days"}
    | {f"lower_prev_{TRIGGER_LOOKBACK_BARS}_high"}
    | _JOINED_FEATURES
)


def _pump_flags(highs: pd.Series, lows: pd.Series, closes: pd.Series, volumes: pd.Series) -> list:
    """Per-bar S03 flag: True / False, or None while any input is still warming up."""
    import numpy as np

    from indodax_lab.features import technical as ta

    ret1 = closes.div(closes.shift(1)).sub(1.0).to_numpy(dtype="float64")
    atr_pct = ta.atr_pct(highs, lows, closes, period=14).to_numpy(dtype="float64")
    volz = ta.volume_zscore(volumes, period=20).to_numpy(dtype="float64")
    lr24 = ta.log_return(closes, periods=24).to_numpy(dtype="float64")
    with np.errstate(invalid="ignore"):
        a_known = np.isfinite(ret1) & np.isfinite(atr_pct) & np.isfinite(volz)
        a = a_known & (ret1 > PUMP_ATR_MULTIPLE * atr_pct) & (volz > PUMP_VOLUME_Z)
        b_known = np.isfinite(lr24)
        b = b_known & (lr24 > PUMP_LOG_RETURN_24H)
    raw_true = a | b
    raw_known = raw_true | (a_known & b_known)
    window = PUMP_COOLDOWN_BARS + 1
    flagged = pd.Series(raw_true.astype(float)).rolling(window, min_periods=1).max().to_numpy() > 0
    settled = (
        pd.Series(raw_known.astype(float)).rolling(window, min_periods=window).min().to_numpy()
        == 1.0
    )
    return [True if f else (False if k else None) for f, k in zip(flagged, settled, strict=True)]


def _hourly_completeness(bars: Sequence[MarketBar]) -> np.ndarray:
    """Share of the trailing 24 hourly slots that hold a bar, from real timestamps."""
    import numpy as np

    closes = [bar.close_time for bar in bars]
    out = np.full(len(closes), np.nan, dtype="float64")
    start = 0
    for index, ts in enumerate(closes):
        floor = ts - timedelta(hours=24)
        while closes[start] <= floor:
            start += 1
        out[index] = (index - start + 1) / 24.0
    return out


def _listing_age_log(bars: Sequence[MarketBar], first_seen: datetime | None) -> np.ndarray:
    import math

    import numpy as np

    if first_seen is None:
        return np.full(len(bars), np.nan, dtype="float64")
    return np.array(
        [
            math.log1p(max((bar.close_time - first_seen).total_seconds(), 0.0) / 86400.0)
            for bar in bars
        ],
        dtype="float64",
    )


def _attach_mtf_context(
    frame: pd.DataFrame, mtf_context: Mapping[str, pd.DataFrame] | None
) -> pd.DataFrame:
    """As-of join of closed daily / 4h rows: only rows READY at the signal time are visible."""
    import numpy as np

    signal_ts = pd.DatetimeIndex(frame["decision_ts"]).asi8
    n = len(frame)
    for prefix in _MTF_PREFIXES:
        table = (mtf_context or {}).get(prefix)
        cols: dict[str, Any] = {
            f"{prefix}_{name}": np.full(n, np.nan, dtype="float64") for name in _MTF_VALUE_NAMES
        }
        closed = np.full(n, None, dtype=object)
        decision = np.full(n, None, dtype=object)
        ready = np.full(n, None, dtype=object)
        if table is not None and len(table):
            table = table.sort_values(["row_ready_at", "decision_ts"]).reset_index(drop=True)
            ready_ns = pd.DatetimeIndex(table["row_ready_at"]).asi8
            idx = np.searchsorted(ready_ns, signal_ts, side="right") - 1
            for row, k in enumerate(idx):
                if k < 0:
                    continue
                for name in _MTF_VALUE_NAMES:
                    cols[f"{prefix}_{name}"][row] = table[name].iloc[k]
                closed[row] = bool(table["closed"].iloc[k])
                decision[row] = table["decision_ts"].iloc[k]
                ready[row] = table["row_ready_at"].iloc[k]
        for name, values in cols.items():
            frame[name] = values
        frame[f"{prefix}_closed"] = closed
        frame[f"{prefix}_decision_ts"] = decision
        frame[f"{prefix}_row_ready_at"] = ready
    return frame


def build_strategy_feature_rows(
    bars: Sequence[MarketBar],
    features: Sequence[str],
    *,
    listing_first_seen: datetime | None = None,
    mtf_context: Mapping[str, pd.DataFrame] | None = None,
) -> pd.DataFrame:
    """Causal rows of OHLCV plus the named technical features, one row per closed bar.

    Same availability rules as the C02/C07 builders: `decision_ts == row_ready_at == close_time`
    and a row is `eligible` only when every requested feature is finite (and ATR positive), so
    warmup rows are excluded rather than treated as neutral. Definitions come from the
    registry's own transforms (`features/technical.py`).

    Context-bound features (E1): ``log_listing_age_days`` needs ``listing_first_seen`` and the
    ``daily_*`` / ``four_hour_*`` features need ``mtf_context`` (see
    ``runtime/context_features.py``), and ``c14_*`` its ``"c14"`` table (joined by
    ``strategies.c14.join_c14_context``); without that context they are NaN and the row is
    ineligible, never a default.
    """
    import math

    import numpy as np

    from indodax_lab.features import technical as ta

    unknown = [
        name
        for name in features
        if name not in _STRATEGY_TRANSFORMS and name not in _BAR_AWARE_FEATURES
    ]
    if unknown:
        raise ValueError(f"STRATEGY_FEATURE_UNKNOWN:{unknown}")
    mtf_requested = [name for name in features if name in _MTF_FEATURES]
    columns = [
        "pair", "decision_ts", "row_ready_at", "eligible",
        "close", "high", "low", "base_volume", *features,
    ]
    if not bars:
        return pd.DataFrame(columns=columns)
    closes = pd.Series([float(bar.close) for bar in bars], dtype="float64")
    highs = pd.Series([float(bar.high) for bar in bars], dtype="float64")
    lows = pd.Series([float(bar.low) for bar in bars], dtype="float64")
    volumes = pd.Series([float(bar.base_volume) for bar in bars], dtype="float64")
    # The ADX family shares one trailing-window pass (not one per feature).
    adx_columns = [name for name in features if name in _ADX_FAMILY_COLUMNS]
    adx_values: np.ndarray | None = None
    spread_values: np.ndarray | None = None
    if adx_columns:
        adx_values, spread_values = _windowed_adx_family(highs, lows, closes)
    trigger_name = f"lower_prev_{TRIGGER_LOOKBACK_BARS}_high"
    values: dict[str, Any] = {}
    for name in features:
        if name in ("adx_14", "adx_14_1h"):
            values[name] = np.asarray(adx_values, dtype="float64")
        elif name == "di_spread_14":
            values[name] = np.asarray(spread_values, dtype="float64")
        elif name == "pump_manipulation_flag":
            values[name] = np.array(_pump_flags(highs, lows, closes, volumes), dtype=object)
        elif name == "bar_completeness_24_1h":
            values[name] = _hourly_completeness(bars)
        elif name == "log_listing_age_days":
            values[name] = _listing_age_log(bars, listing_first_seen)
        elif name == trigger_name:
            values[name] = (
                highs.shift(1)
                .rolling(TRIGGER_LOOKBACK_BARS, min_periods=TRIGGER_LOOKBACK_BARS)
                .max()
                .to_numpy(dtype="float64")
            )
        elif name in _JOINED_FEATURES:
            values[name] = np.full(len(bars), np.nan, dtype="float64")  # filled by the as-of join
        else:
            values[name] = np.asarray(
                _STRATEGY_TRANSFORMS[name](ta, highs, lows, closes, volumes),
                dtype="float64",
            )
    closes_arr, highs_arr, lows_arr, volumes_arr = (
        closes.to_numpy(), highs.to_numpy(), lows.to_numpy(), volumes.to_numpy()
    )
    rows = []
    for index, bar in enumerate(bars):
        row_values = {name: values[name][index] for name in features}
        # Context-joined columns are NaN placeholders here; their finiteness is ANDed in after
        # the as-of join below.
        eligible = all(
            (v is not None) if name == "pump_manipulation_flag" else math.isfinite(v)
            for name, v in row_values.items()
            if name not in _JOINED_FEATURES
        ) and (row_values.get("atr_14", 1.0) > 0)
        rows.append(
            {
                "pair": bar.pair,
                "decision_ts": bar.close_time,
                "row_ready_at": bar.close_time,
                "eligible": eligible,
                # Floats: the strategies run rolling statistics over these columns, which Decimal
                # object columns cannot take (the stored feature parquets are floats as well).
                "close": closes_arr[index],
                "high": highs_arr[index],
                "low": lows_arr[index],
                "base_volume": volumes_arr[index],
                **row_values,
            }
        )
    frame = pd.DataFrame(rows, columns=columns)
    if mtf_requested:
        frame = _attach_mtf_context(frame, mtf_context)
        joined = np.isfinite(frame[mtf_requested].to_numpy(dtype="float64")).all(axis=1)
        frame["eligible"] = frame["eligible"].to_numpy(dtype=bool) & joined
    c14_requested = [name for name in features if name in _C14_FEATURES]
    if c14_requested:
        from indodax_lab.strategies.c14 import join_c14_context

        frame = join_c14_context(frame, (mtf_context or {}).get("c14"))
        joined = np.isfinite(
            frame[c14_requested].apply(pd.to_numeric, errors="coerce").to_numpy(dtype="float64")
        ).all(axis=1)
        frame["eligible"] = frame["eligible"].to_numpy(dtype=bool) & joined
    return frame


# ---------------------------------------------------------------------------
# C1: runtime-window ADX parity (Risk Policy GAP C1, 2026-10-06).
#
# The runtime only ever sees a trailing 51-bar window (RUNTIME_TA_BARS in
# labels/base_trades.py; hardcoded here to avoid a backtest->labels import).
# Full-history Wilder recursion carries a seed transient, so a trailing
# window cannot reproduce a full-history value. The strategy replay
# therefore computes the ADX family per row over the SAME trailing window
# the runtime sees: replay row and runtime value share one definition and
# agree to <=1 ULP of float op-order noise (pinned by test, far below
# decision relevance) — not bit-identical, and not equal to full-history
# values (bounded separately by ADX_PARITY_TOLERANCE).
# Semantic change: all adx_14/adx_14_1h/di_spread_14 replay values shift;
# evidence digests change (recorded in the handoff). C07's own builder above
# is untouched (separate evidence lineage).
# ---------------------------------------------------------------------------

#: Bars of trailing runtime context (mirrors labels.base_trades.RUNTIME_TA_BARS).
RUNTIME_ADX_WINDOW_BARS = 51
#: ADX needs two Wilder smoothings of period 14: first finite at 2*14-1.
ADX_MIN_BARS = 2 * 14 - 1
#: Provisional bound for windowed-vs-full-history Wilder seed transient
#: (measured max 0.059 over pinned seeds; characterization bound, not equivalence).
ADX_PARITY_TOLERANCE = 0.10


def runtime_adx_1h(high: pd.Series, low: pd.Series, close: pd.Series) -> float:
    """ADX over the trailing runtime window (NaN when shorter than ADX_MIN_BARS).

    Warmup is null (INSUFFICIENT_LOOKBACK downstream), never a neutral zero.
    """
    window = RUNTIME_ADX_WINDOW_BARS
    high_w = high.iloc[-window:]
    low_w = low.iloc[-window:]
    close_w = close.iloc[-window:]
    if len(close_w) < ADX_MIN_BARS:
        return float("nan")
    from indodax_lab.features import technical as ta

    return float(ta.adx_di(high_w, low_w, close_w, period=14)["adx"].iloc[-1])


def _windowed_adx_family(
    highs: pd.Series, lows: pd.Series, closes: pd.Series
) -> tuple[np.ndarray, np.ndarray]:
    """Per-row trailing-window (adx, di_spread); rows before ADX_MIN_BARS are NaN.

    Vectorized equivalent of per-row ``adx_di`` over the trailing window
    (same SMA seed + Wilder recursion, agreeing to <=1 ULP of float op-order
    noise): full 51-bar windows run as strided array ops; the first 50
    (short) rows use the scalar path. Any window where the scalar path would
    reset or divide by zero (non-finite bars, zero true range, zero DX
    denominator) falls back to the scalar path for that row.
    """
    import numpy as np

    from indodax_lab.features import technical as ta

    period = 14
    window = RUNTIME_ADX_WINDOW_BARS
    count = len(closes)
    adx_out = np.full(count, np.nan, dtype="float64")
    spread_out = np.full(count, np.nan, dtype="float64")
    if count == 0:
        return adx_out, spread_out

    def _scalar_row(index: int) -> None:
        start = max(0, index - window + 1)
        if index + 1 - start < ADX_MIN_BARS:
            return
        frame = ta.adx_di(
            highs.iloc[start : index + 1],
            lows.iloc[start : index + 1],
            closes.iloc[start : index + 1],
            period=period,
        )
        adx_out[index] = frame["adx"].iloc[-1]
        spread_out[index] = frame["di_spread"].iloc[-1]

    short_end = min(count, window)
    # Rows 0..window-1 all start their trailing window at bar 0 (start = max(0, i-window+1) = 0),
    # and ADX/DI are causal, so ONE pass over the leading bars yields every short-window row. This
    # replaces `short_end` separate adx_di calls per event (D4); bit-identical, pinned by test.
    leading = ta.adx_di(
        highs.iloc[:short_end], lows.iloc[:short_end], closes.iloc[:short_end], period=period
    )
    adx_out[:short_end] = leading["adx"].to_numpy(dtype="float64")
    spread_out[:short_end] = leading["di_spread"].to_numpy(dtype="float64")
    adx_out[: ADX_MIN_BARS - 1] = np.nan  # warmup stays null (INSUFFICIENT_LOOKBACK)
    spread_out[: ADX_MIN_BARS - 1] = np.nan
    if count <= window:
        return adx_out, spread_out

    h_all = np.asarray(highs, dtype="float64")
    l_all = np.asarray(lows, dtype="float64")
    c_all = np.asarray(closes, dtype="float64")
    n_full = count - window
    # Full window j covers bars[1+j .. window+j] and is assigned to row window+j
    # (the trailing `window` bars ending at that row).
    stride = c_all.strides[0]
    shape = (n_full, window)
    kw = {"shape": shape, "strides": (stride, stride)}
    h = np.lib.stride_tricks.as_strided(h_all[1:], **kw)
    l = np.lib.stride_tricks.as_strided(l_all[1:], **kw)
    c = np.lib.stride_tricks.as_strided(c_all[1:], **kw)

    prev_c = np.empty_like(c)
    prev_c[:, 0] = np.nan
    prev_c[:, 1:] = c[:, :-1]
    bar_tr = np.fmax(np.fmax(h - l, np.abs(h - prev_c)), np.abs(l - prev_c))
    up = np.diff(h, axis=1, prepend=np.nan)
    down = -np.diff(l, axis=1, prepend=np.nan)
    plus_dm = np.where((up > down) & (up > 0), up, 0.0)
    minus_dm = np.where((down > up) & (down > 0), down, 0.0)

    with np.errstate(divide="ignore", invalid="ignore"):
        avg_tr = np.nanmean(bar_tr[:, :period], axis=1)
        avg_plus = np.nanmean(plus_dm[:, :period], axis=1)
        avg_minus = np.nanmean(minus_dm[:, :period], axis=1)
        dx_series = np.full((n_full, window), np.nan, dtype="float64")
        for k in range(period - 1, window):
            if k >= period:
                avg_tr = avg_tr + (bar_tr[:, k] - avg_tr) / period
                avg_plus = avg_plus + (plus_dm[:, k] - avg_plus) / period
                avg_minus = avg_minus + (minus_dm[:, k] - avg_minus) / period
            safe_tr = np.where(avg_tr == 0, np.nan, avg_tr)
            pdi = 100.0 * avg_plus / safe_tr
            mdi = 100.0 * avg_minus / safe_tr
            den = pdi + mdi
            dx_series[:, k] = np.where(
                den != 0, 100.0 * np.abs(pdi - mdi) / np.where(den == 0, 1.0, den), np.nan
            )
        # Scalar Wilder seeds on DX[13..26] (first finite DX at 13); ADX from 26.
        avg_dx = np.nanmean(dx_series[:, period - 1 : 2 * period - 1], axis=1)
        for k in range(2 * period - 1, window):
            avg_dx = avg_dx + (dx_series[:, k] - avg_dx) / period
        plus_di_last = 100.0 * avg_plus / np.where(avg_tr == 0, np.nan, avg_tr)
        minus_di_last = 100.0 * avg_minus / np.where(avg_tr == 0, np.nan, avg_tr)

    tricky = (
        ~np.isfinite(bar_tr).all(axis=1)
        | (bar_tr == 0).any(axis=1)
        # DX below index 13 is NaN by construction (seed zone), like the scalar path.
        | ~np.isfinite(dx_series[:, period - 1 :]).all(axis=1)
    )
    good = ~tricky
    adx_out[window:][good] = (avg_dx[good] / 100.0)
    spread_out[window:][good] = (plus_di_last[good] - minus_di_last[good]) / 100.0
    for offset in np.flatnonzero(tricky):
        _scalar_row(window + int(offset))
    return adx_out, spread_out


_ADX_FAMILY_COLUMNS = frozenset({"adx_14", "adx_14_1h", "di_spread_14"})


_STRATEGY_TRANSFORMS: dict[str, Any] = {
    "atr_14": lambda ta, h, l, c, v: ta.atr(h, l, c, 14),
    "adx_14": lambda ta, h, l, c, v: _windowed_adx_family(h, l, c)[0],
    "di_spread_14": lambda ta, h, l, c, v: _windowed_adx_family(h, l, c)[1],
    "adx_14_1h": lambda ta, h, l, c, v: _windowed_adx_family(h, l, c)[0],
    "volume_z_20_1h": lambda ta, h, l, c, v: ta.volume_zscore(v, period=20),
    "log_ret_24_1h": lambda ta, h, l, c, v: ta.log_return(c, periods=24),
    "atr_pct_14_1h": lambda ta, h, l, c, v: ta.atr_pct(h, l, c, period=14),
    "rv_24_1h": lambda ta, h, l, c, v: ta.realized_volatility(c, period=24),
    "vwap_dev_24_1h": lambda ta, h, l, c, v: ta.vwap_deviation(h, l, c, v, period=24),
    "ema20_slope_5_1h": lambda ta, h, l, c, v: ta.ema_slope_atr(
        c, h, l, ema_period=20, slope_bars=5, atr_period=14
    ),
}


C07_FEATURE_COLUMNS = (
    "close",
    "bb_width",
    "bb_z",
    "rsi_14",
    "adx_14",
    "di_spread_14",
    "regime",
    "atr_14",
)


__all__ = [
    "ADX_MIN_BARS",
    "ADX_PARITY_TOLERANCE",
    "C02_FEATURE_COLUMNS",
    "C07_FEATURE_COLUMNS",
    "FeatureReplayAdapter",
    "FeatureReplayConfig",
    "RUNTIME_ADX_WINDOW_BARS",
    "build_c02_feature_rows",
    "build_c07_feature_rows",
    "build_strategy_feature_rows",
    "CONTEXT_COMPONENTS",
    "STRATEGY_FEATURE_COLUMNS",
    "load_bars_from_parquet",
    "load_bars_from_parquet_dir",
    "runtime_adx_1h",
    "validate_no_future_leakage",
]
