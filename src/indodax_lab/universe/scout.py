"""Scout: rank Indodax small caps into a watchlist, the way crypto screeners do. Research only.

Pure scoring (no network, clock or filesystem) plus an append-only report store. Policy `scout_v3`
is a fixed set of numbers chosen before any result was seen; changing one is a new version.

What it borrows, and from where (docs/decisions/CR-SCOUT-01-altcoin-watchlist.md):
- size and momentum: the two crypto return factors of Liu, Tsyvinski & Wu, "Common Risk Factors in
  Cryptocurrency" (2019); time-series momentum (Han, Kang & Ryu) for the trend attribute;
- float (market cap / FDV): low-float tokens carry unlock supply (CoinGecko low-float study 2024;
  Keyrock, 16,000+ unlocks); screeners prefer close to 1:1;
- volume / market cap: screener rule of thumb, < 1-2% a day is a dead market;
- Indodax liquidity: a coin we cannot buy or sell here is not a prospect for us.
None of these finds a 100x; they rank where to look. Every pick is scored forward (track record).
"""

from __future__ import annotations

import json
import math
import os
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from statistics import median
from typing import Any

#: v3: 7d/30d/14d/90d windows are calendar days, not candle counts (M6, 2026-12-10).
POLICY_VERSION = "scout_v3"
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
NEW_LISTING_BARS = 120
#: Small cap: below USD 1 bn market cap (the common screener boundary).
MAX_MARKET_CAP_USD = 1_000_000_000.0
LOW_FLOAT = 0.5  # market cap / FDV below this: most supply is still to be unlocked
DEEP_DRAWDOWN_FROM_ATH = -0.90
WEIGHTS = {"size": 0.25, "momentum": 0.25, "float": 0.20, "activity": 0.15, "trend": 0.15}
TOP = 25
TRACK_TOP = 10  # the picks a report is judged by
TRACK_MIN_DAYS = 7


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


def days_return(bars: list[DailyBar], days: int) -> float | None:
    """Close-to-close over exactly `days` calendar days; None when that day has no bar."""
    anchor = bars[-1].open_time - days * DAY
    then = next((b for b in bars if b.open_time == anchor), None)
    return None if then is None else float(bars[-1].close) / float(then.close) - 1


def last_days(bars: list[DailyBar], days: int) -> list[DailyBar]:
    """Bars of the last `days` calendar days: a missing day shortens the sample, never widens it."""
    start = bars[-1].open_time - (days - 1) * DAY
    return [b for b in bars if b.open_time >= start]


def metrics(bars: list[DailyBar]) -> dict[str, Any]:
    closes = [float(b.close) for b in bars]
    last = closes[-1]
    recent = [b.volume_idr for b in last_days(bars, 7)]
    prior = [b.volume_idr for b in last_days(bars, 37)][: -len(recent)]
    base = median(prior) if prior else Decimal(0)
    surge = (sum(recent, Decimal(0)) / len(recent)) / base if base > 0 else None
    ema20, ema50 = ema(closes, 20), ema(closes, 50)
    window = last_days(bars, 15)
    daily = [
        float(b.close) / float(a.close) - 1
        for a, b in zip(window, window[1:], strict=False)
        if b.open_time - a.open_time == DAY
    ]
    returns = {"return_7d": days_return(bars, 7), "return_30d": days_return(bars, 30)}
    return {
        "close": str(bars[-1].close),
        **returns,
        "median_volume_idr_30d": str(median(b.volume_idr for b in last_days(bars, 30))),
        "volume_surge": None if surge is None else float(surge),
        "trend": 2 if last > ema20 > ema50 else 1 if last > ema50 else 0,
        "atr_pct": atr_pct(bars[-60:]),
        # closes: a listing-day wick is not a high
        "from_high_90d": last / max(float(b.close) for b in last_days(bars, 90)) - 1,
        "max_day_14d": max(daily) if daily else None,
        "bars": len(bars),
        # Metrics whose calendar window has a missing day: unknown, never a longer window.
        "unavailable": [name for name, value in returns.items() if value is None]
        + ([] if daily else ["max_day_14d"]),
    }


def flags(m: dict[str, Any]) -> list[str]:
    out = []
    day, week = m["max_day_14d"], m["return_7d"]
    if (day is not None and day > PUMP_DAY) or (week is not None and week > PUMP_WEEK):
        out.append("PUMP")
    elif day is None or week is None:
        out.append("PUMP_UNKNOWN")  # an input is missing: not shown as calm
    if Decimal(m["median_volume_idr_30d"]) < THIN_VOLUME_IDR:
        out.append("THIN_LIQUIDITY")
    if m["atr_pct"] > VOLATILE_ATR:
        out.append("VOLATILE")
    if m["bars"] < NEW_LISTING_BARS:
        out.append("NEW_LISTING")
    if m.get("float_ratio") is not None and m["float_ratio"] < LOW_FLOAT:
        out.append("LOW_FLOAT")
    if m.get("from_ath") is not None and m["from_ath"] < DEEP_DRAWDOWN_FROM_ATH:
        out.append("DEEP_DRAWDOWN")
    return out


def activity_score(volume_to_cap: float) -> float:
    """Daily global volume / market cap: dead below 1-2 %, healthy 5-30 %, above that hot money."""
    if volume_to_cap < 0.01:
        return 0.0
    if volume_to_cap < 0.02:
        return 35.0
    if volume_to_cap < 0.05:
        return 70.0
    return 100.0 if volume_to_cap <= 0.30 else 50.0


def market_metrics(market: dict[str, Any]) -> dict[str, Any]:
    """CoinGecko fields as fractions; an unknown FDV stays unknown (never treated as 1:1)."""
    cap = float(market["market_cap_usd"])
    fdv = market.get("fdv_usd")
    volume = market.get("volume_24h_usd")
    ath = market.get("ath_change_pct")
    return {
        "coin_id": market["coin_id"],
        "market_cap_usd": cap,
        "fdv_usd": None if fdv in (None, 0) else float(fdv),
        "float_ratio": None if fdv in (None, 0) else min(1.0, cap / float(fdv)),
        "volume_to_cap": None if volume is None else float(volume) / cap,
        "from_ath": None if ath is None else float(ath) / 100,
        "market_cap_rank": market.get("market_cap_rank"),
    }


def _percentile(values: dict[str, float]) -> dict[str, float]:
    """0-100 by rank (ties share the lower rank); one coin alone scores 100."""
    ordered = sorted(values.values())
    n = len(ordered)
    return {k: 100.0 if n == 1 else 100.0 * ordered.index(v) / (n - 1) for k, v in values.items()}


def scout(
    pairs: list[dict[str, Any]], bars: dict[str, list[DailyBar]], as_of: datetime,
    market: dict[str, dict[str, Any]],
) -> dict[str, Any]:
    """Rank every scoutable IDR pair. `pairs` are Indodax /api/pairs rows; `bars` and `market`
    (CoinGecko coin_id, market_cap_usd, fdv_usd, volume_24h_usd, ath_change_pct) by ticker_id."""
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
            cap = market.get(pair) or {}
            if Decimal(m["median_volume_idr_30d"]) < MIN_MEDIAN_VOLUME_IDR:
                reason = "TOO_ILLIQUID"
            elif m["volume_surge"] is None:
                reason = "NO_VOLUME"
            elif not cap.get("market_cap_usd"):
                reason = "NO_MARKET_DATA"
            elif float(cap["market_cap_usd"]) > MAX_MARKET_CAP_USD:
                reason = "NOT_SMALL_CAP"
            else:
                m.update(market_metrics(cap))
                measured[pair], names[pair] = m, str(row.get("description") or pair)
        if reason is not None:
            excluded[reason] = excluded.get(reason, 0) + 1

    size = _percentile({p: -math.log(m["market_cap_usd"]) for p, m in measured.items()})
    # An unavailable return is ranked among none: it drops out of momentum, never counts as zero.
    r30, r7 = (
        _percentile({p: m[k] for p, m in measured.items() if m[k] is not None})
        for k in ("return_30d", "return_7d")
    )
    prospects = []
    for pair, m in measured.items():
        known_r = [ranks[pair] for ranks in (r30, r7) if pair in ranks]
        attributes: dict[str, float | None] = {
            "size": round(size[pair], 1),
            "momentum": round(sum(known_r) / len(known_r), 1) if known_r else None,
            "float": None if m["float_ratio"] is None else round(100 * m["float_ratio"], 1),
            "activity": None if m["volume_to_cap"] is None else activity_score(m["volume_to_cap"]),
            "trend": 50.0 * m["trend"],
        }
        # Unknown is never zero: an attribute without data drops out and the rest are reweighted.
        known = {k: w for k, w in WEIGHTS.items() if attributes[k] is not None}
        overall = sum(w * attributes[k] for k, w in known.items()) / sum(known.values())  # type: ignore[operator]
        prospects.append({"pair": pair, "name": names[pair], "overall": round(overall, 1),
                          "attributes": attributes, "metrics": m, "flags": flags(m)})
    prospects.sort(key=lambda p: (-p["overall"], p["pair"]))
    btc = closed(bars.get("btc_idr", []), as_of)
    return {
        "policy_version": POLICY_VERSION,
        "as_of": as_of.isoformat(),
        "universe": {"pairs_listed": len(pairs), "evaluated": len(measured), "excluded": excluded},
        "btc_return_30d": days_return(btc, 30) if btc else None,
        "weights": WEIGHTS,
        "prospects": prospects[:TOP],
        # Every pair's last close, so later reports can score this one's picks.
        "prices": {pair: str(h[-1].close) for pair in bars if (h := closed(bars[pair], as_of))},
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


def track_record(reports: list[dict[str, Any]]) -> dict[str, Any]:
    """How each report's top picks did since, against BTC over the same days, priced by the newest.

    Only reports of this policy that are at least TRACK_MIN_DAYS old count. A pick the newest report
    has no price for (delisted, suspended) is counted as missing, never dropped or set to zero.
    """
    latest = reports[-1]
    now = datetime.fromisoformat(latest["as_of"])
    prices = latest.get("prices") or {}
    picks: list[float] = []
    beat, missing, judged = 0, 0, 0
    btc_moves: list[float] = []
    for report in reports[:-1]:
        then = report.get("prices") or {}
        if (report.get("policy_version") != POLICY_VERSION
                or now - datetime.fromisoformat(report["as_of"]) < timedelta(days=TRACK_MIN_DAYS)
                or "btc_idr" not in then or "btc_idr" not in prices):
            continue
        judged += 1
        btc = float(Decimal(prices["btc_idr"]) / Decimal(then["btc_idr"]) - 1)
        for pick in report["prospects"][:TRACK_TOP]:
            if pick["pair"] not in prices or pick["pair"] not in then:
                missing += 1
                continue
            move = float(Decimal(prices[pick["pair"]]) / Decimal(then[pick["pair"]]) - 1)
            picks.append(move)
            btc_moves.append(btc)
            beat += move > btc
    if not picks:
        return {"status": "UNAVAILABLE", "reason": f"NO_PICK_OLDER_THAN_{TRACK_MIN_DAYS}_DAYS",
                "missing": missing}
    return {
        "status": "AVAILABLE", "reports": judged, "picks": len(picks), "missing": missing,
        "mean_return": sum(picks) / len(picks), "mean_btc_return": sum(btc_moves) / len(btc_moves),
        "beat_btc_rate": beat / len(picks), "best": max(picks), "worst": min(picks),
    }


def read_latest(root: Path) -> dict[str, Any]:
    """The newest report as an API envelope; UNAVAILABLE (not empty) before the first run."""
    folder = Path(root) / "reports"
    paths = sorted(folder.glob("*.json")) if folder.is_dir() else []
    if not paths:
        return {"status": "UNAVAILABLE", "reason": "SCOUT_NOT_RUN_YET"}
    reports = [json.loads(path.read_text(encoding="utf-8")) for path in paths]
    latest = {k: v for k, v in reports[-1].items() if k != "prices"}  # prices are for scoring only
    return {"status": "AVAILABLE",
            "data": {**latest, "runs": len(reports), "track_record": track_record(reports)}}
