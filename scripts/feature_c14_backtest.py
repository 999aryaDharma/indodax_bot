"""C14 daily trend ensemble study (Research only): plain, then each add-on toggled alone.

Everything below was fixed before the first run (2026-12-10); nothing is tuned on these results.

- Signal: ``strategies/c14.py`` through ``runtime/context_features.py: build_c14_context``, the
  same table the runtime reads (complete UTC days from the closed 1h bars).
- Execution: decision at a day's close, fill at the next day's open (the first 1h open). LONG and
  flat -> buy; FLAT and long -> sell everything; unknown -> nothing. Fixed disaster stop 15% below
  the signal close, checked on the daily low, filled at the stop or at the open if it gapped
  through. After a stop the next day close that is still LONG buys again at the following open
  (C14 1.0.0 emits BUY only on the day-close bar, so the runtime would too). Fills are exact
  (open or stop price): no spread, no slippage.
- Costs: the only VERIFIED schedule in configs/costs (2026 current, taker both legs) on every
  trade of every year; earlier schedules are unverified, so earlier years use today's fee. Plain
  C14 is also run at 1.5x and 2x that fee (stress, not a variant).
- Weight: 100% of equity while long, except the vol-target variant.
- Variants (one add-on each): plain | no_min_hold (C14 without its 3-day minimum hold, to show
  what the turnover control does) | cost_gate (expected move = daily ATR14/close x sqrt(20) must
  be >= 2 x round trip) | vol_target (target 50%/yr, 30-day vol, cap 100%, rebalance on > 20%
  relative weight change) | idr_premium (skip buys while the Indodax premium over Binance close x
  USD/IDR is above the p90 of its prior 365 daily values, >= 90 known) | crowding (skip buys at
  Fear & Greed >= 80 or funding above the p90 of its prior 365 daily values). An unavailable
  factor blocks the buy (fail closed).
- Benchmark: buy-and-hold from the first day C14 has a signal, same fee on the buy.

    python scripts/feature_c14_backtest.py --out <scratch>/c14.json
"""

from __future__ import annotations

import argparse
import json
import math
import sys
from decimal import Decimal
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT / "scripts"))

import numpy as np  # noqa: E402
import pandas as pd  # noqa: E402
import research_swing_models as swing  # noqa: E402

from indodax_lab.backtest.events import MarketBar  # noqa: E402
from indodax_lab.features.external_factors import FactorStore, load_factor_registry  # noqa: E402
from indodax_lab.pipelines.entry_gates import (  # noqa: E402
    cost_gate,
    crowding_gate,
    idr_premium,
    idr_premium_gate,
)
from indodax_lab.pipelines.vol_target import rebalanced_weight, vol_target_weight  # noqa: E402
from indodax_lab.runtime.context_features import build_c14_context  # noqa: E402
from indodax_lab.strategies.c14 import daily_trend_table, load_c14_specification  # noqa: E402
from indodax_lab.web.fee_rates import resolve_fee_rates  # noqa: E402

YEARS = (2021, 2022, 2023, 2024, 2025, 2026)
VARIANTS = ("plain", "no_min_hold", "cost_gate", "vol_target", "idr_premium", "crowding")
STOP_PCT = 0.15
TARGET_VOL, VOL_WINDOW = 0.50, 30
HISTORY_DAYS, MIN_OBS = 365, 90
FACTOR_ROOT = ROOT / "lab-data-fetch2/factors"


def daily_frame(pair: str, h1: pd.DataFrame) -> pd.DataFrame:
    bars = [
        MarketBar(pair=pair, open_time=ot, close_time=r.close_time, open=Decimal(str(r.open)),
                  high=Decimal(str(r.high)), low=Decimal(str(r.low)), close=Decimal(str(r.close)),
                  base_volume=Decimal(str(r.base_volume)), quote_volume=Decimal("0"))
        for ot, r in h1.iterrows()
    ]
    ctx = build_c14_context(bars)[pair].set_index("decision_ts")
    g = h1.drop(columns="close_time").resample("1D", label="left", closed="left")
    d = g.agg({"open": "first", "high": "max", "low": "min", "close": "last"})
    d = d[g["close"].count() == 24]
    d["close_ts"] = d.index + pd.Timedelta(days=1)
    d["target"] = ctx["target"].reindex(d["close_ts"]).to_numpy()
    d["strength"] = ctx["strength"].reindex(d["close_ts"]).to_numpy()
    tr = pd.concat([d["high"] - d["low"], (d["high"] - d["close"].shift()).abs(),
                    (d["low"] - d["close"].shift()).abs()], axis=1).max(axis=1)
    atr = tr.ewm(alpha=1 / 14, adjust=False, min_periods=14).mean()
    d["exp_move"] = atr / d["close"] * math.sqrt(20)
    d["logret"] = np.log(d["close"]).diff()
    return d


def factor_frame(factor_id: str, asset: str) -> pd.DataFrame:
    registry, _ = load_factor_registry(ROOT / "configs/factors/market_v1.yaml")
    spec = {x.factor_id: x for x in registry.factors}
    rows = [o for o in FactorStore(FACTOR_ROOT, spec).observations(factor_id) if o.asset == asset]
    obs = pd.DataFrame({
        "available_at": pd.to_datetime([o.available_at for o in rows], utc=True),
        "observed_at": pd.to_datetime([o.observed_at for o in rows], utc=True),
        "value": [float(o.value) for o in rows],
    }).sort_values("available_at")
    return obs, pd.Timedelta(seconds=spec[factor_id].max_staleness_seconds)


def as_of(factor_id: str, asset: str, at: pd.Series) -> pd.DataFrame:
    """Latest row available at each time, within the factor's registered staleness, else NaN."""
    obs, stale = factor_frame(factor_id, asset)
    left = pd.DataFrame({"t": pd.to_datetime(at.to_numpy(), utc=True)})
    left["k"] = np.arange(len(left))
    merged = pd.merge_asof(left.sort_values("t"), obs, left_on="t", right_on="available_at",
                           direction="backward", tolerance=stale).sort_values("k")
    return merged.reset_index(drop=True)


def _prior_quantile_gate(values: np.ndarray, gate) -> list:
    out = []
    for i, v in enumerate(values):
        prior = values[max(0, i - HISTORY_DAYS):i].tolist()
        out.append(gate(None if math.isnan(v) else float(v), prior, i))
    return out


def gates(pair: str, d: pd.DataFrame, h1: pd.DataFrame, rtc: float) -> dict[str, np.ndarray]:
    asset = pair.split("_")[0]
    t = d["close_ts"]
    cost = np.array([cost_gate(None if math.isnan(m) else m, rtc).allow for m in d["exp_move"]])
    # Premium at the latest moment both closes are known: Binance's day close (observed at the day
    # end, available a minute later) against Indodax's close at that same instant.
    g = as_of("global_close_usdt", asset, t)
    local = h1.set_index("close_time")["close"]
    local_at = local.reindex(pd.DatetimeIndex(g["observed_at"])).to_numpy()
    fx = as_of("usd_idr", "usd", g["observed_at"].fillna(pd.Timestamp(0, tz="UTC")))
    prem = np.array([
        np.nan if (p := idr_premium(
            None if math.isnan(a) else a, None if math.isnan(b) else b,
            None if math.isnan(c) else c)) is None else p
        for a, b, c in zip(local_at, g["value"].to_numpy(), fx["value"].to_numpy(), strict=True)
    ])
    premium = np.array([v.allow for v in _prior_quantile_gate(
        prem, lambda cur, prior, i: idr_premium_gate(cur, prior, min_obs=MIN_OBS))])
    fg = as_of("fear_greed_index", "crypto", t)["value"].to_numpy()
    fund = as_of("funding_rate_daily", asset, t)["value"].to_numpy()
    crowd = np.array([v.allow for v in _prior_quantile_gate(
        fund, lambda cur, prior, i: crowding_gate(
            None if math.isnan(fg[i]) else float(fg[i]), cur, prior, min_obs=MIN_OBS))])
    return {"cost_gate": cost, "idr_premium": premium, "crowding": crowd, "premium": prem}


def simulate(d: pd.DataFrame, target: np.ndarray, allow: np.ndarray, buy: float, sell: float,
             vol_target: bool) -> dict:
    o, lo, c = d["open"].to_numpy(), d["low"].to_numpy(), d["close"].to_numpy()
    logret = d["logret"].to_numpy()
    n = len(d)
    i0 = int(np.argmax(np.isfinite(target)))
    cash, qty, stop = 1.0, 0.0, 0.0
    equity = np.full(n, np.nan)
    equity[i0] = 1.0
    trips, rebalances, blocked, days_long = 0, 0, 0, 0
    for i in range(i0 + 1, n):
        sig = target[i - 1]
        if qty > 0 and sig == 0.0:
            cash += qty * o[i] * (1 - sell)
            qty, trips = 0.0, trips + 1
        elif sig == 1.0:
            w = 1.0
            if vol_target:
                w = vol_target_weight(logret[: i].tolist(), target_annual_vol=TARGET_VOL,
                                      window=VOL_WINDOW)
            eq = cash + qty * o[i]
            if qty == 0.0:
                if not allow[i - 1]:
                    blocked += 1
                elif w:
                    notional = w * eq
                    cash -= notional
                    qty = notional * (1 - buy) / o[i]
                    stop = c[i - 1] * (1 - STOP_PCT)
            elif vol_target and w:
                current = qty * o[i] / eq
                new = rebalanced_weight(current, w)
                if new != current:
                    delta = (new - current) * eq
                    if delta > 0:
                        cash -= delta
                        qty += delta * (1 - buy) / o[i]
                    else:
                        cash += -delta * (1 - sell)
                        qty -= -delta / o[i]
                    rebalances += 1
        if qty > 0 and lo[i] <= stop:
            cash += qty * min(o[i], stop) * (1 - sell)
            qty, trips = 0.0, trips + 1
        days_long += qty > 0
        equity[i] = cash + qty * c[i]
    return {"equity": equity, "i0": i0, "round_trips": trips, "rebalances": rebalances,
            "entries_blocked_days": blocked, "days_long": days_long}


def metrics(equity: pd.Series, round_trips: int) -> dict:
    eq = equity.dropna()
    r = eq.pct_change().dropna()
    years = (eq.index[-1] - eq.index[0]).days / 365.25
    sd = float(r.std(ddof=0))
    by_year = {}
    for y in YEARS:
        m = eq[eq.index.year == y]
        if len(m) < 2:
            continue
        prev = eq[eq.index.year < y]
        base = prev.iloc[-1] if len(prev) else m.iloc[0]
        by_year[y] = float(m.iloc[-1] / base - 1)
    return {
        "net_return": float(eq.iloc[-1] / eq.iloc[0] - 1),
        "cagr": float((eq.iloc[-1] / eq.iloc[0]) ** (1 / years) - 1),
        "sharpe": float(r.mean() / sd * math.sqrt(365)) if sd > 0 else None,
        "max_dd": float((eq / eq.cummax() - 1).min()),
        "round_trips_per_year": round_trips / years,
        "years": years, "by_year": by_year,
    }


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    fees = resolve_fee_rates(ROOT / "configs/costs/indodax_idr_v1.yaml")
    if "blocked" in fees:
        raise SystemExit(f"cost schedule unusable: {fees['blocked']}")
    buy, sell = float(fees["buy_rate"]), float(fees["sell_rate"])
    spec = load_c14_specification(ROOT / "configs/strategies/C14_v1.yaml")
    report = {"rules": __doc__, "fees": fees, "spec": spec.model_dump(mode="json"), "pairs": {}}
    for pair in swing.PAIRS:
        h1 = swing.load_1h(pair)
        d = daily_frame(pair, h1)
        gs = gates(pair, d, h1, buy + sell)
        plain_target = d["target"].to_numpy()
        no_hold = daily_trend_table(d[["high", "low", "close"]], min_hold=0)["target"].to_numpy()
        ones = np.ones(len(d), dtype=bool)
        runs = {
            "plain": (plain_target, ones, False), "no_min_hold": (no_hold, ones, False),
            "cost_gate": (plain_target, gs["cost_gate"], False),
            "vol_target": (plain_target, ones, True),
            "idr_premium": (plain_target, gs["idr_premium"], False),
            "crowding": (plain_target, gs["crowding"], False),
        }
        out = {}
        i0 = None
        runs["plain_cost_1.5x"] = (plain_target, ones, False, 1.5)
        runs["plain_cost_2x"] = (plain_target, ones, False, 2.0)
        for name, (target, allow, vt, *mult) in runs.items():
            k = mult[0] if mult else 1.0
            sim = simulate(d, target, allow, buy * k, sell * k, vt)
            i0 = sim["i0"] if name == "plain" else i0
            m = metrics(pd.Series(sim["equity"], index=d.index), sim["round_trips"])
            m.update({k: sim[k] for k in ("round_trips", "rebalances", "entries_blocked_days")})
            m["share_of_days_long"] = sim["days_long"] / (len(d) - sim["i0"])
            out[name] = m
        bh = (1 - buy) * d["close"] / d["open"].iloc[i0 + 1]
        bh.iloc[: i0 + 1] = np.nan
        bh.iloc[i0] = 1.0
        out["buy_and_hold"] = metrics(bh, 0)
        out["window"] = [str(d.index[i0].date()), str(d.index[-1].date())]
        prem = gs["premium"]
        out["premium_coverage"] = float(np.isfinite(prem[i0:]).mean())
        out["gate_open_share"] = {k: float(gs[k][i0:].mean())
                                  for k in ("cost_gate", "idr_premium", "crowding")}
        report["pairs"][pair] = out
        print(pair, json.dumps({k: (v if not isinstance(v, dict) else {
            kk: vv for kk, vv in v.items() if kk != "by_year"}) for k, v in out.items()},
            default=float)[:3000], flush=True)
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(report, indent=1, default=float), encoding="utf-8")


if __name__ == "__main__":
    main()
