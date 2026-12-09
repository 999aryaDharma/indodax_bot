"""Scout: rank Indodax altcoins by closed daily bars into a watchlist. Research only, no signal.

Pure scoring (no network, clock or filesystem) plus an append-only report store. Policy `scout_v1`
is a fixed set of numbers chosen before any result was seen; changing one is a new version.
"""

from __future__ import annotations

import json
import os
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from statistics import median
from typing import Any

POLICY_VERSION = "scout_v1"
DAY = timedelta(days=1)
#: Already raced in the Tournament, so not scouted.
MAJORS = frozenset({"btc", "eth", "sol"})
#: Pegged to a currency or to gold: no "potential" to scout.
PEGGED = frozenset({
    "usdt", "usdc", "dai", "busd", "tusd", "fdusd", "usdd", "pyusd", "usde", "idrt", "bidr",
    "paxg", "xaut",
})
MIN_BARS = 60
MIN_MEDIAN_VOLUME_IDR = Decimal("250000000")
THIN_VOLUME_IDR = Decimal("1000000000")
PUMP_DAY = 0.40
PUMP_WEEK = 1.00
VOLATILE_ATR = 0.12
FAR_FROM_HIGH = -0.60
NEW_LISTING_BARS = 120
WEIGHTS = {"momentum_30d": 0.30, "momentum_7d": 0.20, "volume_surge": 0.20, "trend": 0.15,
           "liquidity": 0.15}
TOP = 25


@dataclass(frozen=True)
class DailyBar:
    open_time: datetime
    high: Decimal
    low: Decimal
    close: Decimal
    base_volume: Decimal

    @property
    def volume_idr(self) -> Decimal:
        return self.base_volume * self.close


def closed(bars: list[DailyBar], as_of: datetime) -> list[DailyBar]:
    """Closed bars only, oldest first: today's partial bar never counts."""
    return sorted((b for b in bars if b.open_time + DAY <= as_of), key=lambda b: b.open_time)


def ema(values: list[float], span: int) -> float:
    """EMA seeded with the SMA of the first `span` values, alpha = 2 / (span + 1)."""
    alpha = 2 / (span + 1)
    level = sum(values[:span]) / span
    for value in values[span:]:
        level = alpha * value + (1 - alpha) * level
    return level


def atr_pct(bars: list[DailyBar], span: int = 14) -> float:
    """Wilder ATR over the last bars, as a fraction of the last close."""
    ranges = [
        float(max(b.high - b.low, abs(b.high - a.close), abs(b.low - a.close)))
        for a, b in zip(bars, bars[1:], strict=False)
    ]
    level = sum(ranges[:span]) / span
    for value in ranges[span:]:
        level = (level * (span - 1) + value) / span
    return level / float(bars[-1].close)


def metrics(bars: list[DailyBar]) -> dict[str, Any]:
    closes = [float(b.close) for b in bars]
    volumes = [b.volume_idr for b in bars]
    last = closes[-1]
    prior = volumes[-37:-7]
    base = median(prior) if prior else Decimal(0)
    surge = (sum(volumes[-7:], Decimal(0)) / 7) / base if base > 0 else None
    ema20, ema50 = ema(closes, 20), ema(closes, 50)
    daily = [b / a - 1 for a, b in zip(closes[-15:], closes[-14:], strict=False)]
    return {
        "close": str(bars[-1].close),
        "return_7d": last / closes[-8] - 1,
        "return_30d": last / closes[-31] - 1,
        "median_volume_idr_30d": str(median(volumes[-30:])),
        "volume_surge": None if surge is None else float(surge),
        "trend": 2 if last > ema20 > ema50 else 1 if last > ema50 else 0,
        "atr_pct": atr_pct(bars[-60:]),
        "from_high_90d": last / max(closes[-90:]) - 1,  # closes: a listing-day wick is not a high
        "max_day_14d": max(daily),
        "bars": len(bars),
    }


def flags(m: dict[str, Any]) -> list[str]:
    out = []
    if m["max_day_14d"] > PUMP_DAY or m["return_7d"] > PUMP_WEEK:
        out.append("PUMP")
    if Decimal(m["median_volume_idr_30d"]) < THIN_VOLUME_IDR:
        out.append("THIN_LIQUIDITY")
    if m["atr_pct"] > VOLATILE_ATR:
        out.append("VOLATILE")
    if m["from_high_90d"] < FAR_FROM_HIGH:
        out.append("FAR_FROM_HIGH")
    if m["bars"] < NEW_LISTING_BARS:
        out.append("NEW_LISTING")
    return out


def _percentile(values: dict[str, float]) -> dict[str, float]:
    """0-100 by rank (ties share the lower rank); one coin alone scores 100."""
    ordered = sorted(values.values())
    n = len(ordered)
    return {k: 100.0 if n == 1 else 100.0 * ordered.index(v) / (n - 1) for k, v in values.items()}


def scout(
    pairs: list[dict[str, Any]], bars: dict[str, list[DailyBar]], as_of: datetime
) -> dict[str, Any]:
    """Rank every scoutable IDR pair. `pairs` are Indodax /api/pairs rows; `bars` by ticker_id."""
    if as_of.tzinfo is None or as_of.utcoffset() != timedelta(0):
        raise ValueError("as_of must be UTC")
    excluded: dict[str, int] = {}
    measured: dict[str, dict[str, Any]] = {}
    names: dict[str, str] = {}
    for row in pairs:
        pair, coin = row["ticker_id"], str(row.get("traded_currency", "")).lower()
        reason = (
            "NOT_IDR" if row.get("base_currency") != "idr"
            else "MAJOR" if coin in MAJORS
            else "PEGGED" if coin in PEGGED
            else "SUSPENDED" if row.get("is_maintenance") or row.get("is_market_suspended")
            else None
        )
        history = closed(bars.get(pair, []), as_of) if reason is None else []
        if reason is None and len(history) < MIN_BARS:
            reason = "HISTORY_TOO_SHORT"
        if reason is None:
            m = metrics(history)
            if Decimal(m["median_volume_idr_30d"]) < MIN_MEDIAN_VOLUME_IDR:
                reason = "TOO_ILLIQUID"
            elif m["volume_surge"] is None:
                reason = "NO_VOLUME"
            else:
                measured[pair], names[pair] = m, str(row.get("description") or pair)
        if reason is not None:
            excluded[reason] = excluded.get(reason, 0) + 1

    ranks = {
        "momentum_30d": _percentile({p: m["return_30d"] for p, m in measured.items()}),
        "momentum_7d": _percentile({p: m["return_7d"] for p, m in measured.items()}),
        "volume_surge": _percentile({p: m["volume_surge"] for p, m in measured.items()}),
        "liquidity": _percentile(
            {p: float(Decimal(m["median_volume_idr_30d"]).ln()) for p, m in measured.items()}
        ),
    }
    prospects = []
    for pair, m in measured.items():
        attributes = {key: round(ranks[key][pair], 1) for key in ranks}
        attributes["trend"] = 50.0 * m["trend"]
        overall = sum(WEIGHTS[k] * attributes[k] for k in WEIGHTS)
        prospects.append({"pair": pair, "name": names[pair], "overall": round(overall, 1),
                          "attributes": attributes, "metrics": m, "flags": flags(m)})
    prospects.sort(key=lambda p: (-p["overall"], p["pair"]))
    btc = closed(bars.get("btc_idr", []), as_of)
    return {
        "policy_version": POLICY_VERSION,
        "as_of": as_of.isoformat(),
        "universe": {"pairs_listed": len(pairs), "evaluated": len(measured), "excluded": excluded},
        "btc_return_30d": float(btc[-1].close / btc[-31].close - 1) if len(btc) > 30 else None,
        "weights": WEIGHTS,
        "prospects": prospects[:TOP],
    }


# ---------------------------------------------------------------------------------------------
# Report store: one immutable JSON file per run; the newest is the current watchlist
# ---------------------------------------------------------------------------------------------
def write_report(root: Path, report: dict[str, Any]) -> Path:
    """Publish a report under scout/reports, never replacing an existing one (fsync + rename)."""
    folder = Path(root) / "reports"
    folder.mkdir(parents=True, exist_ok=True)
    stamp = datetime.fromisoformat(report["as_of"]).astimezone(UTC).strftime("%Y%m%dT%H%M%SZ")
    target = folder / f"{stamp}.json"
    if target.exists():
        raise FileExistsError(f"SCOUT_REPORT_EXISTS:{target.name}")
    temporary = folder / f".{stamp}.tmp"
    with temporary.open("w", encoding="utf-8") as handle:
        json.dump(report, handle, indent=1, sort_keys=True)
        handle.flush()
        os.fsync(handle.fileno())
    os.replace(temporary, target)
    return target


def read_latest(root: Path) -> dict[str, Any]:
    """The newest report as an API envelope; UNAVAILABLE (not empty) before the first run."""
    folder = Path(root) / "reports"
    reports = sorted(folder.glob("*.json")) if folder.is_dir() else []
    if not reports:
        return {"status": "UNAVAILABLE", "reason": "SCOUT_NOT_RUN_YET"}
    report = json.loads(reports[-1].read_text(encoding="utf-8"))
    return {"status": "AVAILABLE", "data": {**report, "runs": len(reports)}}
