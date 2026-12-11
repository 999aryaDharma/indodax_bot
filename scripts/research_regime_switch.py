"""Regime switch study (owner request 2026-12-09): does "only go long in a bull regime" keep money?

The rule is fixed before any result and is the runtime's own (`runtime/regime_source.py`,
regime-daily-adx-ema200-v1): long is allowed only while the latest daily observation, at most
36 h old, is ``bull`` (ADX(14) >= 0.20 and close > EMA200). No parameter is chosen here.

Reported per calendar year, each year starting flat in cash; 2026 is shown but was already seen
by the swing study, so it is evidence of nothing new.

  a) switch: hold the coin while the regime allows it, cash otherwise, taker fee on every switch;
  b) C02 trades (labels/base_trades.py, 24-bar exits) with and without the regime at entry;
  c) random baseline for the swing study: random entries with the chosen model's trade count and
     hold on the same 2026 outcomes; did the model lose less than luck would?

    python scripts/research_regime_switch.py --out docs/research/regime-switch-2026-12.json
"""

from __future__ import annotations

import argparse
import json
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
from indodax_lab.runtime.regime_source import REGIME_MAX_AGE, regimes_for_intraday_bars  # noqa: E402
from indodax_lab.evaluation.research_stats import (  # noqa: E402
    selection_statistics,
    turnover_hurdle,
)

YEARS = (2021, 2022, 2023, 2024, 2025, 2026)


def allowed_series(pair: str, h1: pd.DataFrame) -> pd.Series:
    """For every 1h bar: is long allowed at its close? Unknown/stale regime = not allowed."""
    bars = [
        MarketBar(pair=pair, open_time=ot, close_time=r.close_time, open=Decimal(str(r.open)),
                  high=Decimal(str(r.high)), low=Decimal(str(r.low)), close=Decimal(str(r.close)),
                  base_volume=Decimal(str(r.base_volume)), quote_volume=Decimal("0"))
        for ot, r in h1.iterrows()
    ]
    obs = regimes_for_intraday_bars(bars)
    reg = pd.Series([o.regime.value for o in obs], index=pd.DatetimeIndex([o.available_at for o in obs]))
    reg = reg[~reg.index.duplicated(keep="last")].sort_index()
    close_ts = pd.DatetimeIndex(h1["close_time"])
    pos = reg.index.searchsorted(close_ts, side="right") - 1
    state = np.where(pos >= 0, reg.to_numpy()[np.clip(pos, 0, None)], "unknown")
    age = close_ts - reg.index[np.clip(pos, 0, None)]
    fresh = (pos >= 0) & (age <= REGIME_MAX_AGE)
    return pd.Series((state == "bull") & fresh, index=h1.index)


def switch_by_year(h1: pd.DataFrame, allowed: pd.Series, buy: pd.Series, sell: pd.Series) -> dict:
    """``buy``/``sell``: taker rate in force at each bar (time-valid schedule)."""
    ret = h1["close"].pct_change().fillna(0.0)
    held = allowed.shift(1, fill_value=False)  # decided at the previous close, held through this bar
    out = {"_hourly": {}}
    for year in YEARS:
        m = h1.index.year == year
        if not m.any():
            continue
        r, h = ret[m].to_numpy(), held[m].to_numpy()
        b, s_ = buy[m].to_numpy(), sell[m].to_numpy()
        prev = np.concatenate([[False], h[:-1]])
        factor = np.where(h, 1 + r, 1.0)
        factor = factor * np.where(h & ~prev, 1 - b, 1.0) * np.where(~h & prev, 1 - s_, 1.0)
        out["_hourly"][year] = factor - 1
        out[year] = {
            "switch_net": float(np.prod(factor) * (1 - s_[-1] if h[-1] else 1) - 1),
            "buy_and_hold": float(h1["close"][m].iloc[-1] / h1["close"][m].iloc[0] - 1),
            "share_of_time_long": float(h.mean()),
            "switches": int((h != prev).sum()),
        }
    return out


def c02_by_year(pair: str, h1: pd.DataFrame, allowed: pd.Series, cost: float) -> dict:
    """``cost`` labels the samples; each trade's money uses the schedule at entry and exit."""
    from indodax_lab.features.builder import build_feature_frame
    from indodax_lab.features.registry import load_feature_registry
    from indodax_lab.labels.base_trades import c02_meta_samples
    from indodax_lab.strategies.c02 import load_c02_specification

    base = ROOT / "lab-data-fetch2/bronze/dataset=candles/schema=v1/interval=1h" / f"pair={pair}"
    raw = pd.concat([pd.read_parquet(x) for x in sorted(base.rglob("*.parquet"))])
    raw = raw.drop_duplicates("open_time").sort_values("open_time").reset_index(drop=True)
    for column in ("open", "high", "low", "close", "base_volume"):
        raw[column] = raw[column].astype(float)
    frame = build_feature_frame(raw, registry=load_feature_registry(ROOT / "configs/features/tabular_bar_v1.yaml"),
                                dataset_snapshot_id=f"local-{pair}-1h")
    atr_mult = float(load_c02_specification(ROOT / "configs/strategies/C02_v1.yaml").parameters.get("atr_multiplier", 1.5))
    samples = c02_meta_samples(raw, frame, ["log_ret_1_1h"], atr_multiplier=atr_mult, horizon=24, round_trip_cost=cost)
    ok_at_close = pd.Series(allowed.to_numpy(), index=pd.DatetimeIndex(h1["close_time"]))
    out = {}
    for year in YEARS:
        rows = [s for s in samples if s.entry_time.year == year]
        if not rows:
            continue
        keep = [s for s in rows if bool(ok_at_close.asof(pd.Timestamp(s.entry_time)))]

        def comp(sel):
            r = np.array([s.realized_return + cost - swing.round_trip_at(s.entry_time, s.exit_time)
                          for s in sel])
            return {"trades": len(r), "net": float(np.prod(1 + r) - 1) if len(r) else 0.0}

        out[year] = {"c02": comp(rows), "c02_bull_only": comp(keep),
                     "turnover_hurdle": turnover_hurdle(len(rows))}
    return out


def random_baseline(data: dict, swing_report: dict, draws: int = 2000) -> dict:
    rng = np.random.default_rng(7)
    out = {}
    for family, rep in swing_report["families"].items():
        h = rep["chosen"]["horizon"]
        for pair, res in rep["pairs"].items():
            b, f, outs = data[pair]
            net = outs[h][(outs[h].index >= swing.TEST_START)].to_numpy()
            n_trades = int(np.median([t["trades"] for t in res["test_2026"]]))
            if n_trades == 0:
                continue
            share = min(1.0, n_trades / max(1, np.isfinite(net).sum()))
            nets = []
            for _ in range(draws):
                p = rng.random(len(net))
                nets.append(swing.simulate(p, net, h, float(np.quantile(p, 1 - share)))["net_return"])
            nets = np.array(nets)
            model = res["test_2026_median_net"]
            out.setdefault(family, {})[pair] = {
                "model_median_net": model, "trades": n_trades, "random_median_net": float(np.median(nets)),
                "share_of_random_draws_worse_than_model": float((nets < model).mean()),
            }
    return out


# Every regime rule tried on this data: the fixed runtime rule (3 pairs) and the 16 EMA/ADX
# settings looked at on Indodax (docs/research/regime-switch-oos-2026-12.md), C02 +/- regime.
TRIALS_COUNTED = 3 + 16 + 2


def selection(daily: dict) -> dict:
    """DSR of each pair's switch on daily net returns, deflated by every rule tried; PBO over
    the pairs' switches with calendar half-years as partitions (rows): a weak PBO, 3 columns."""
    # Pairs' timestamps differ in unit/tz across datasets: align on calendar dates.
    daily = {p: pd.Series(d.to_numpy(), index=pd.DatetimeIndex(d.index.date))
             for p, d in daily.items()}
    sharpes = [float(d.mean() / d.std(ddof=1)) for d in daily.values()]
    frame = pd.DataFrame(daily).dropna()
    halves = frame.groupby([frame.index.year, frame.index.month > 6]).mean().to_numpy()
    out = {"trials_counted": TRIALS_COUNTED, "common_days": len(frame),
           "pbo": selection_statistics([], [], 2, halves)["pbo"]}
    for pair, d in daily.items():
        out[pair] = selection_statistics(d.to_numpy(), sharpes, TRIALS_COUNTED)["deflated_sharpe"]
    return out


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    now = pd.DatetimeIndex([pd.Timestamp.now(tz="UTC")])
    label_cost = float(sum(r.iloc[-1] for r in swing.taker_rates(now)))
    report = {"rules": __doc__, "fees": {"time_valid_taker_intervals": swing.FEE_INTERVALS},
              "pairs": {}}
    daily = {}
    for pair in swing.PAIRS:
        h1 = swing.load_1h(pair)
        allowed = allowed_series(pair, h1)
        buy, sell = swing.taker_rates(pd.DatetimeIndex(h1.index))
        switch = switch_by_year(h1, allowed, buy, sell)
        hourly = pd.Series(np.concatenate(list(switch.pop("_hourly").values())),
                           index=h1.index[h1.index.year.isin(YEARS)])
        daily[pair] = (1 + hourly).resample("1D").prod() - 1
        report["pairs"][pair] = {"switch": switch,
                                 "c02": c02_by_year(pair, h1, allowed, label_cost)}
        print(pair, json.dumps(report["pairs"][pair], default=float)[:2000], flush=True)
    report["selection"] = selection(daily)
    print(json.dumps(report["selection"], default=float), flush=True)
    btc4 = swing.to_4h(swing.load_1h("btc_idr"))
    data = {p: swing.build_pair(p, btc4) for p in swing.PAIRS}
    swing_report = json.loads((ROOT / "docs/research/swing-models-2026-12.json").read_text(encoding="utf-8"))
    report["random_baseline_2026"] = random_baseline(data, swing_report)
    print(json.dumps(report["random_baseline_2026"], indent=1), flush=True)
    report["fees"]["time_valid_taker_intervals"] = swing.FEE_INTERVALS
    args.out.write_text(json.dumps(report, indent=1, default=float), encoding="utf-8")


if __name__ == "__main__":
    main()
