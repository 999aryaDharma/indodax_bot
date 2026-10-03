"""Named model feature sets the runtime can reproduce causally from a closed-bar window (ADR-015).

A model declares the feature set it was trained on (`runtime_requirements["feature_set"]`, default
`tabular_bar_v1`); the gate computes exactly that set for the decision bar. A set the runtime cannot
produce makes the model unrunnable with a named reason; nothing is approximated.

* `tabular_bar_v1` - the versioned registry `configs/features/tabular_bar_v1.yaml`, built by the
  governed feature builder (names such as `log_ret_1_1h`).
* `legacy_shadow_v2` - the rolling-window features the v2 XGBoost/DL artifacts were trained on
  (names such as `log_ret_1`, `dist_ema_200`). It reproduces `LiveShadowEngine.compute_features`
  exactly (a test holds the two together); the legacy engine itself is not imported because it
  carries network and trading dependencies.
"""

from __future__ import annotations

import math
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from typing import Any

import numpy as np
import pandas as pd

from indodax_lab.features.builder import build_feature_frame
from indodax_lab.features.registry import FeatureRegistry

TABULAR = "tabular_bar_v1"
LEGACY = "legacy_shadow_v2"
DEFAULT_FEATURE_SET = TABULAR

LEGACY_FEATURES = (
    "log_ret_1",
    "log_ret_6",
    "log_ret_24",
    "atr_pct_14",
    "ema_ratio_20_50",
    "dist_ema_200",
    "bb_z",
    "bb_width",
    "rsi_14",
    "adx_14",
    "vol_z_20",
)

# Recursive indicators reach full-history values only with a long window (measured for the
# tabular set: error 5e-2 at 60 bars, 7e-6 at 200, 2e-9 at 400). `ema_200` needs more history.
TABULAR_WINDOW = 400
LEGACY_WINDOW = 800
# The legacy computation zero-fills its own warmup, so the provider enforces the warmup itself.
LEGACY_MIN_BARS = 220
# The tabular indicators agree with their full-history training values to about 7e-6 from 200
# bars (5e-2 at 60): before that the model would read unconverged features, so it abstains.
TABULAR_MIN_BARS = 200
# Registry features that need inputs the bar replay does not supply (benchmark closes, a
# universe snapshot, a listing date): refused up front, never reported as warmup.
CONTEXT_FEATURE_PREFIXES = (
    "btc_log_ret", "beta_btc", "tier_momentum", "market_", "log_listing_age",
)


class FeatureSetUnavailableError(Exception):
    """The runtime cannot produce the feature set (or a name inside it) a model needs."""

    def __init__(self, code: str, detail: str) -> None:
        super().__init__(f"{code}: {detail}")
        self.code = code


@dataclass(frozen=True)
class FeatureProvider:
    feature_set: str
    names: tuple[str, ...]
    window: int
    # compute(bars, rows) -> the last ``rows`` feature rows (oldest first) or a named reason
    compute: Callable[
        [Sequence[Any], int], tuple[list[dict[str, float]] | None, str | None]
    ]


def _contiguous(bars: Sequence[Any]) -> bool:
    """No hole between consecutive bars: each opens when the previous one closed."""
    return all(b.open_time == a.close_time for a, b in zip(bars, bars[1:], strict=False))


def _ohlcv(bars: Sequence[Any]) -> pd.DataFrame:
    return pd.DataFrame(
        {
            "pair": [bar.pair for bar in bars],
            "open_time": [bar.open_time for bar in bars],
            "close_time": [bar.close_time for bar in bars],
            "open": [float(bar.open) for bar in bars],
            "high": [float(bar.high) for bar in bars],
            "low": [float(bar.low) for bar in bars],
            "close": [float(bar.close) for bar in bars],
            "base_volume": [float(bar.base_volume) for bar in bars],
            "quote_volume": [float(bar.quote_volume) for bar in bars],
            # Availability is enforced by the runtime before the gate runs, so every window bar is
            # presented as available at its close; the builders then judge only the history.
            "is_closed": [True] * len(bars),
            "available_at": [bar.close_time for bar in bars],
        }
    )


def tabular_provider(names: Sequence[str], registry: FeatureRegistry) -> FeatureProvider:
    known = {feature.name: feature for feature in registry.features}
    missing = [name for name in names if name not in known]
    context = [name for name in names if name.startswith(CONTEXT_FEATURE_PREFIXES)]
    if missing or context:
        raise FeatureSetUnavailableError(
            "RUNTIME_MODEL_FEATURE_UNAVAILABLE",
            f"the {TABULAR} registry cannot produce {missing} and the bar replay supplies no "
            f"inputs for the context features {context}",
        )
    # Only the features the models read are computed: the gate runs on every candidate entry.
    sub = registry.model_copy(update={"features": tuple(known[name] for name in names)})
    wanted = tuple(names)

    def compute(
        bars: Sequence[Any], rows: int
    ) -> tuple[list[dict[str, float]] | None, str | None]:
        if len(bars) < TABULAR_MIN_BARS + rows - 1:
            return None, "MODEL_FEATURES_WARMUP"
        window = list(bars)[-TABULAR_WINDOW:]
        if not _contiguous(window[-(TABULAR_MIN_BARS + rows - 1) :]):
            return None, "MODEL_FEATURES_GAP"
        frame = build_feature_frame(_ohlcv(window), registry=sub, dataset_snapshot_id="runtime")
        tail = frame.iloc[-rows:]
        out = [{name: float(row[name]) for name in wanted} for _, row in tail.iterrows()]
        if all(math.isfinite(v) for values in out for v in values.values()):
            return out, None
        codes = set()
        for _, row in tail.iterrows():
            codes.update(row["reason_codes"])
        if codes & {"INSUFFICIENT_LOOKBACK", "MISSING_REQUIRED_FEATURE"}:
            return None, "MODEL_FEATURES_WARMUP"
        return None, f"MODEL_FEATURES_UNAVAILABLE:{','.join(sorted(codes)) or 'NON_FINITE'}"

    return FeatureProvider(TABULAR, wanted, TABULAR_WINDOW, compute)


def compute_legacy_features(df: pd.DataFrame) -> pd.DataFrame:
    """The `legacy_shadow_v2` computation, identical to `LiveShadowEngine.compute_features`."""
    high, low, close = df["high"], df["low"], df["close"]
    prev_close = close.shift(1)
    tr = pd.concat(
        [high - low, (high - prev_close).abs(), (low - prev_close).abs()], axis=1
    ).max(axis=1)

    df["atr_14"] = tr.rolling(14).mean().fillna(0.0)
    df["ema_200"] = close.ewm(span=200, adjust=False).mean()
    df["ema_20"] = close.ewm(span=20, adjust=False).mean()
    df["ema_50"] = close.ewm(span=50, adjust=False).mean()

    df["log_ret_1"] = np.log(close / close.shift(1)).fillna(0.0)
    df["log_ret_6"] = np.log(close / close.shift(6)).fillna(0.0)
    df["log_ret_24"] = np.log(close / close.shift(24)).fillna(0.0)
    df["atr_pct_14"] = (df["atr_14"] / close).fillna(0.0)

    df["ema_ratio_20_50"] = ((df["ema_20"] / df["ema_50"]) - 1.0).fillna(0.0)
    df["dist_ema_200"] = ((close / df["ema_200"]) - 1.0).fillna(0.0)

    sma20 = close.rolling(20).mean()
    std20 = close.rolling(20).std(ddof=1)
    df["bb_z"] = ((close - sma20) / std20).fillna(0.0)
    df["bb_width"] = ((4 * std20) / sma20).fillna(0.0)

    delta = close.diff()
    gain = delta.clip(lower=0)
    loss = -delta.clip(upper=0)
    rs = gain.rolling(14).mean() / loss.rolling(14).mean().replace(0, np.nan)
    df["rsi_14"] = ((100 - (100 / (1 + rs))) / 100.0).fillna(0.5)

    up_move = high.diff()
    down_move = -low.diff()
    plus_dm = np.where((up_move > down_move) & (up_move > 0), up_move, 0.0)
    minus_dm = np.where((down_move > up_move) & (down_move > 0), down_move, 0.0)
    tr_14 = tr.rolling(14).sum().replace(0, np.nan)
    plus_di = 100 * pd.Series(plus_dm).rolling(14).sum() / tr_14
    minus_di = 100 * pd.Series(minus_dm).rolling(14).sum() / tr_14
    dx = ((plus_di - minus_di).abs() / (plus_di + minus_di).replace(0, np.nan) * 100).fillna(0.0)
    df["adx_14"] = (dx.rolling(14).mean() / 100.0).fillna(0.0)

    vol_mean = df["base_volume"].rolling(20).mean()
    vol_std = df["base_volume"].rolling(20).std(ddof=1)
    df["vol_z_20"] = ((df["base_volume"] - vol_mean) / vol_std).fillna(0.0)
    return df


def legacy_provider(names: Sequence[str]) -> FeatureProvider:
    missing = [name for name in names if name not in LEGACY_FEATURES]
    if missing:
        raise FeatureSetUnavailableError(
            "RUNTIME_MODEL_FEATURE_UNAVAILABLE", f"the {LEGACY} set cannot produce {missing}"
        )
    wanted = tuple(names)

    def compute(
        bars: Sequence[Any], rows: int
    ) -> tuple[list[dict[str, float]] | None, str | None]:
        window = list(bars)[-LEGACY_WINDOW:]
        if len(window) < LEGACY_MIN_BARS + rows - 1:
            return None, "MODEL_FEATURES_WARMUP"
        if not _contiguous(window[-(LEGACY_MIN_BARS + rows - 1) :]):
            return None, "MODEL_FEATURES_GAP"
        frame = compute_legacy_features(_ohlcv(window))
        out = [
            {name: float(row[name]) for name in wanted} for _, row in frame.iloc[-rows:].iterrows()
        ]
        if not all(math.isfinite(v) for values in out for v in values.values()):
            return None, "MODEL_FEATURES_UNAVAILABLE:NON_FINITE"
        return out, None

    return FeatureProvider(LEGACY, wanted, LEGACY_WINDOW, compute)


def provider_for(
    feature_set: str, names: Sequence[str], registry: FeatureRegistry | None
) -> FeatureProvider:
    if feature_set == TABULAR:
        if registry is None:
            raise FeatureSetUnavailableError(
                "RUNTIME_MODEL_FEATURE_UNAVAILABLE", f"no feature registry for {TABULAR}"
            )
        return tabular_provider(names, registry)
    if feature_set == LEGACY:
        return legacy_provider(names)
    raise FeatureSetUnavailableError(
        "RUNTIME_FEATURE_SET_UNSUPPORTED",
        f"the runtime cannot produce feature set {feature_set!r}; supported: {[TABULAR, LEGACY]}",
    )


def supported_feature_sets() -> tuple[str, ...]:
    return (TABULAR, LEGACY)
