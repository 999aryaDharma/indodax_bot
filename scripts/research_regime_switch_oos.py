"""Out-of-sample test of the BTC daily regime switch, pre-registered in
docs/research/regime-switch-oos-2026-12.md (every rule below is fixed there; do not tune here).

    python scripts/research_regime_switch_oos.py --fetch      # download raw data once
    python scripts/research_regime_switch_oos.py --out docs/research/regime-switch-oos-2026-12.json

Downloaded files are untrusted data: parsed as JSON only, stored with URL, sha256 and retrieval
date under lab-data-external/<source>/.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import sys
import urllib.request
from datetime import UTC, datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT / "scripts"))

import numpy as np  # noqa: E402
import pandas as pd  # noqa: E402

from indodax_lab.evaluation.research_stats import (  # noqa: E402
    selection_statistics,
    turnover_hurdle,
)
from indodax_lab.features.technical import adx_di  # noqa: E402

EXT = ROOT / "lab-data-external"
SETTINGS = [(ema, adx) for ema in (100, 150, 200, 250) for adx in (0.00, 0.10, 0.20, 0.25)]
BUY, SELL = 0.002111, 0.004211  # 0.632% round trip, taker + PPh
BAND, VOL_TARGET, VOL_WINDOW = 0.20, 0.40, 30
DRAWS, SEED = 1000, 7
TRIALS_COUNTED = 34  # 16 in-sample settings + runtime rule + 16 settings + ensemble run here
FX_MAX_AGE = pd.Timedelta(days=4)
OOS = (pd.Timestamp("2014-01-01", tz="UTC"), pd.Timestamp("2020-12-31", tz="UTC"))
OOS_BLOCKS = [("2014-2015", "2014-01-01", "2015-12-31"), ("2016-2017", "2016-01-01", "2017-12-31"),
              ("2018-2019", "2018-01-01", "2019-12-31"), ("2020", "2020-01-01", "2020-12-31")]
IS_END = pd.Timestamp("2026-12-08", tz="UTC")


# ---------------------------------------------------------------- data
def _get(url: str) -> bytes:
    req = urllib.request.Request(url, headers={"User-Agent": "research-client/1.0"})
    with urllib.request.urlopen(req, timeout=60) as resp:  # noqa: S310 - fixed public https URLs
        return resp.read()


def _save(source: str, name: str, url: str, raw: bytes, manifest: list) -> None:
    folder = EXT / source
    folder.mkdir(parents=True, exist_ok=True)
    (folder / name).write_bytes(raw)
    manifest.append({"file": name, "url": url, "sha256": hashlib.sha256(raw).hexdigest(),
                     "retrieved_at": datetime.now(UTC).isoformat()})


def fetch() -> None:
    files: list = []
    start = int(datetime(2012, 1, 1, tzinfo=UTC).timestamp())
    stop = int(datetime(2021, 1, 1, tzinfo=UTC).timestamp())
    while start < stop:
        url = f"https://www.bitstamp.net/api/v2/ohlc/btcusd/?step=86400&limit=1000&start={start}"
        _save("bitstamp", f"btcusd_d_{start}.json", url, _get(url), files)
        start += 1000 * 86400
    (EXT / "bitstamp" / "SOURCE.json").write_text(json.dumps(files, indent=1), encoding="utf-8")
    fx: list = []
    url = "https://api.frankfurter.app/2012-01-01..2020-12-31?from=USD&to=IDR"
    _save("frankfurter", "usd_idr_2012_2020.json", url, _get(url), fx)
    (EXT / "frankfurter" / "SOURCE.json").write_text(json.dumps(fx, indent=1), encoding="utf-8")


def _verified_files(source: str) -> list[Path]:
    """Files listed in SOURCE.json whose sha256 still matches; anything else is refused."""
    manifest = json.loads((EXT / source / "SOURCE.json").read_text(encoding="utf-8"))
    out = []
    for item in manifest:
        path = EXT / source / item["file"]
        if hashlib.sha256(path.read_bytes()).hexdigest() != item["sha256"]:
            raise SystemExit(f"EXTERNAL_DATA_HASH_MISMATCH:{path}")
        out.append(path)
    return out


def load_bitstamp() -> pd.DataFrame:
    rows = []
    for path in _verified_files("bitstamp"):
        for r in json.loads(path.read_text(encoding="utf-8"))["data"]["ohlc"]:
            rows.append({k: float(r[k]) for k in ("open", "high", "low", "close")}
                        | {"t": pd.Timestamp(int(r["timestamp"]), unit="s", tz="UTC")})
    df = pd.DataFrame(rows).drop_duplicates("t").set_index("t").sort_index()
    df = df[(df.index <= OOS[1]) & (df[["open", "high", "low", "close"]] > 0).all(axis=1)]
    return df


def load_fx() -> pd.Series:
    (path,) = _verified_files("frankfurter")
    rates = json.loads(path.read_text(encoding="utf-8"))["rates"]
    s = pd.Series({pd.Timestamp(d, tz="UTC"): float(v["IDR"]) for d, v in rates.items()})
    return s.sort_index()


def to_idr(bars: pd.DataFrame, fx: pd.Series) -> tuple[pd.DataFrame, float]:
    """Each day's prices x the latest ECB rate published that day or before (<= 4 days old)."""
    left = pd.DataFrame({"t": bars.index})
    right = pd.DataFrame({"a": fx.index, "fx": fx.to_numpy()})
    rate = pd.merge_asof(left, right, left_on="t", right_on="a", direction="backward",
                         tolerance=FX_MAX_AGE)["fx"].to_numpy()
    out = bars.mul(rate, axis=0)
    window = (bars.index >= OOS[0]) & (bars.index <= OOS[1])
    return out, float(np.isfinite(rate[window]).mean())


def indodax_daily() -> pd.DataFrame:
    import research_swing_models as swing

    h1 = swing.load_1h("btc_idr").drop(columns="close_time")
    g = h1.resample("1D", label="left", closed="left")
    d = g.agg({"open": "first", "high": "max", "low": "min", "close": "last"})
    d["n"] = g["close"].count()
    return d[d["n"] == 24].drop(columns="n")  # complete UTC days only, never filled


# ---------------------------------------------------------------- rules
def bull_matrix(bars: pd.DataFrame) -> pd.DataFrame:
    """16 bull indicators per close; a missing day restarts warmup; warmup = not bull (NaN)."""
    seg = (bars.index.to_series().diff() != pd.Timedelta(days=1)).cumsum()
    cols = {}
    for ema_n, thr in SETTINGS:
        parts = []
        for _, b in bars.groupby(seg):
            ema = b["close"].ewm(span=ema_n, adjust=False, min_periods=ema_n).mean()
            adx = adx_di(b["high"], b["low"], b["close"], period=14)["adx"]
            warm = ema.notna() & adx.notna()
            parts.append(((adx >= thr) & (b["close"] > ema)).astype(float).where(warm))
        cols[f"ema{ema_n}_adx{thr:.2f}"] = pd.concat(parts)
    return pd.DataFrame(cols)


def targets(bars: pd.DataFrame, signal: pd.Series) -> pd.Series:
    sigma = np.log(bars["close"]).diff().rolling(VOL_WINDOW).std(ddof=1) * math.sqrt(365)
    w = signal.fillna(0.0) * np.minimum(1.0, VOL_TARGET / sigma)
    return w.fillna(0.0)  # unknown volatility: no exposure


def execute(opens: np.ndarray, closes: np.ndarray, tgt: np.ndarray, buy: float = BUY,
            sell: float = SELL) -> dict:
    """tgt[k] is executed at opens[k] (decided at the previous close). Units and cash, so weights
    drift; trade only past the band or for a full exit. Equity marked at each close."""
    cash, q, turnover, trades = 1.0, 0.0, 0.0, 0
    eq = np.empty(len(opens))
    for k in range(len(opens)):
        o = opens[k]
        value = cash + q * o
        w_act = q * o / value
        t = tgt[k]
        if abs(t - w_act) > BAND or (t == 0 and q > 0):
            diff = t * value - q * o
            if diff > 0:
                q += diff * (1 - buy) / o
                cash -= diff
            else:
                q += diff / o
                cash += -diff * (1 - sell)
            turnover += abs(diff) / value
            trades += 1
        eq[k] = cash + q * closes[k]
    return {"equity": eq, "turnover": turnover, "trades": trades}


def buy_and_hold(opens: np.ndarray, closes: np.ndarray) -> np.ndarray:
    return closes * (1 - BUY) / opens[0]


def stats(eq: np.ndarray, idx: pd.DatetimeIndex) -> dict:
    r = np.diff(np.concatenate([[1.0], eq])) / np.concatenate([[1.0], eq[:-1]])
    sd = r.std(ddof=1)
    return {"sharpe": float(r.mean() / sd * math.sqrt(365)) if sd > 0 else None,
            "total_return": float(eq[-1] - 1),
            "max_drawdown": float(np.max(1 - eq / np.maximum.accumulate(np.maximum(eq, 1.0)))),
            "_r": r, "_idx": idx}


def block_sharpe(r: np.ndarray, idx: pd.DatetimeIndex, a: str, b: str) -> float | None:
    m = (idx >= pd.Timestamp(a, tz="UTC")) & (idx <= pd.Timestamp(b, tz="UTC"))
    x = r[m]
    return float(x.mean() / x.std(ddof=1) * math.sqrt(365)) if m.sum() > 2 and x.std() > 0 else None


def shuffle_spells(tgt: np.ndarray, rng: np.random.Generator) -> np.ndarray:
    """Same in-market spells (with weight paths) and flat gaps, each reordered at random."""
    on = tgt > 0
    cuts = np.flatnonzero(np.diff(on.astype(int))) + 1
    runs = np.split(tgt, cuts)
    spells = [x for x in runs if x[0] > 0]
    gaps = [x for x in runs if x[0] == 0]
    rng.shuffle(spells)
    rng.shuffle(gaps)
    first, second = (spells, gaps) if on[0] else (gaps, spells)
    out = []
    for i in range(max(len(first), len(second))):
        out += first[i:i + 1] + second[i:i + 1]
    return np.concatenate(out)


# ---------------------------------------------------------------- study
def study(bars: pd.DataFrame, start: pd.Timestamp, end: pd.Timestamp, blocks: list,
          min_blocks: int) -> dict:
    bull = bull_matrix(bars)
    signal = bull.mean(axis=1, skipna=False)  # any warmup setting: the ensemble is unknown
    window = (bars.index >= start) & (bars.index <= end)
    idx = bars.index[window]
    opens, closes = bars["open"].to_numpy()[window], bars["close"].to_numpy()[window]
    years = len(idx) / 365.25

    def run(sig: pd.Series, mult: float = 1.0) -> tuple[dict, np.ndarray]:
        tgt = targets(bars, sig).shift(1).fillna(0.0).to_numpy()[window]  # decided at prior close
        res = execute(opens, closes, tgt, BUY * mult, SELL * mult)
        return res | stats(res["equity"], idx), tgt

    ens, ens_tgt = run(signal)
    bh = stats(buy_and_hold(opens, closes), idx)
    per_setting = {c: run(bull[c])[0] for c in bull.columns}
    rng = np.random.default_rng(SEED)
    random_sharpes = np.array([
        stats(execute(opens, closes, shuffle_spells(ens_tgt, rng))["equity"], idx)["sharpe"]
        for _ in range(DRAWS)
    ], dtype=float)
    blocks_out = []
    for name, a, b in blocks:
        s, h = block_sharpe(ens["_r"], idx, a, b), block_sharpe(bh["_r"], idx, a, b)
        blocks_out.append({"block": name, "ensemble_sharpe": s, "buy_hold_sharpe": h,
                           "ensemble_better": s is not None and h is not None and s > h})
    trials = [ens] + list(per_setting.values())
    halves = pd.Series(idx.year * 2 + (idx.month > 6), index=idx)
    matrix = np.array([[t["_r"][(halves == g).to_numpy()].mean() for t in trials]
                       for g in sorted(halves.unique())])
    sel = selection_statistics(ens["_r"], [per_period(t["sharpe"]) for t in trials],
                               TRIALS_COUNTED, matrix)
    # A flat equity has no Sharpe: random timing is then NOT_ESTIMABLE, never a TypeError.
    beats_random = (None if ens["sharpe"] is None
                    else float((ens["sharpe"] > random_sharpes).mean()))
    positive = float(np.mean([t["total_return"] > 0 for t in per_setting.values()]))
    rt_year = ens["turnover"] / 2 / years
    criteria = {
        "1_block_sharpe": sum(b["ensemble_better"] for b in blocks_out) >= min_blocks,
        "2_drawdown": ens["max_drawdown"] <= 0.60 * bh["max_drawdown"],
        "3_random_timing": beats_random is not None and beats_random >= 0.90,
        "4_settings_positive": positive >= 0.80,
        "5_deflated_sharpe": bool(sel["deflated_sharpe"]["positive"]),
    }
    clean = lambda d: {k: v for k, v in d.items() if not k.startswith("_") and k != "equity"}  # noqa: E731
    return {
        "window": [str(idx[0].date()), str(idx[-1].date())], "days": len(idx),
        "missing_days": int((idx[-1] - idx[0]).days + 1 - len(idx)),
        "ensemble": clean(ens) | {"trades_per_year": ens["trades"] / years},
        "ensemble_2x_cost": clean(run(signal, 2.0)[0]),
        "buy_and_hold": clean(bh), "blocks": blocks_out,
        "random_timing": {"draws": DRAWS, "share_of_draws_beaten": beats_random,
                          "random_median_sharpe": float(np.nanmedian(random_sharpes))},
        "settings": {c: clean(t) for c, t in per_setting.items()},
        "settings_positive_share": positive, "selection": sel,
        "turnover_hurdle": turnover_hurdle(rt_year),
        "criteria": criteria, "verdict": "PASS" if all(criteria.values()) else "FAIL",
    }


def per_period(sharpe: float | None) -> float:
    """Annualized Sharpe back to per day; None (zero variance) becomes NaN, which the DSR drops."""
    return float("nan") if sharpe is None else sharpe / math.sqrt(365)


def oos_incomplete(bars: pd.DataFrame, start: pd.Timestamp) -> str | None:
    """Amendment 1 (2026-12-10): a verdict needs the exact pre-registered window, every day and
    every block; warmup may only come before 2014-01-01. Otherwise a named reason, no verdict."""
    idx = bars.index[(bars.index >= start) & (bars.index <= OOS[1])]
    if len(idx) == 0:
        return "NO_EVALUATION_DAYS"
    if idx[0] != OOS[0]:
        return f"WINDOW_START:{idx[0].date()}"
    if idx[-1] != OOS[1]:
        return f"WINDOW_END:{idx[-1].date()}"
    missing = (OOS[1] - OOS[0]).days + 1 - len(idx)
    if missing:
        return f"MISSING_DAYS:{missing}"
    for name, a, b in OOS_BLOCKS:
        if ((idx >= pd.Timestamp(a, tz="UTC")) & (idx <= pd.Timestamp(b, tz="UTC"))).sum() < 3:
            return f"BLOCK_MISSING:{name}"
    return None


def first_warm_day(bars: pd.DataFrame) -> pd.Timestamp:
    ok = bull_matrix(bars).notna().all(axis=1)
    return ok[ok].index[0]


def self_check() -> None:
    o = np.array([100.0, 100, 200, 200])
    c = np.array([100.0, 200, 200, 100])
    r = execute(o, c, np.array([1.0, 1.0, 0.0, 0.0]), 0.01, 0.02)
    q = 0.99 / 100  # buy all at 100 paying 1%
    assert abs(r["equity"][1] - q * 200) < 1e-12
    assert abs(r["equity"][2] - q * 200 * 0.98) < 1e-12 and r["trades"] == 2  # full exit at 200
    assert execute(o, c, np.array([0.15, 0.15, 0.15, 0.15]))["trades"] == 0  # inside the band
    t = np.array([0, 0.5, 0.6, 0, 0, 1.0, 0, 0.3])
    s = shuffle_spells(t, np.random.default_rng(0))
    assert sorted(s.tolist()) == sorted(t.tolist()) and len(s) == len(t) and s[0] == 0
    # Amendment 1: synthetic short / holed / late data never reaches a verdict.
    full = pd.DataFrame({"close": 1.0}, index=pd.date_range("2012-01-01", "2020-12-31", tz="UTC"))
    assert oos_incomplete(full, OOS[0]) is None
    assert oos_incomplete(full[full.index <= "2019-12-31"], OOS[0]) == "WINDOW_END:2019-12-31"
    assert oos_incomplete(full.drop(full.index[1000]), OOS[0]) == "MISSING_DAYS:1"
    assert oos_incomplete(full, pd.Timestamp("2014-03-01", tz="UTC")) == "WINDOW_START:2014-03-01"
    assert stats(np.ones(5), full.index[:5])["sharpe"] is None and math.isnan(per_period(None))


def main() -> None:
    self_check()
    parser = argparse.ArgumentParser()
    parser.add_argument("--fetch", action="store_true")
    parser.add_argument("--out", type=Path)
    args = parser.parse_args()
    if args.fetch:
        fetch()
        return
    report: dict = {"preregistration": "docs/research/regime-switch-oos-2026-12.md", "oos": {}}
    if all((EXT / src / "SOURCE.json").exists() for src in ("bitstamp", "frankfurter")):
        usd = load_bitstamp()
        idr, coverage = to_idr(usd, load_fx())
        primary = "IDR" if coverage == 1.0 else "USD"
        oos_start = max(OOS[0], first_warm_day(usd))
        report |= {"fx_coverage_of_oos_days": coverage, "verdict_currency": primary}
        for cur, bars in (("USD", usd), ("IDR", idr.dropna())):
            reason = oos_incomplete(bars, oos_start)
            report["oos"][cur] = (
                {"verdict": f"NOT_RUN:INCOMPLETE_OOS_DATA:{reason}"} if reason
                else study(bars, oos_start, OOS[1], OOS_BLOCKS, 3)
            )
        report["verdict"] = report["oos"][primary]["verdict"]
    else:  # fail closed: no data, no verdict (never a PASS by omission)
        primary = None
        report["verdict"] = "NOT_RUN:EXTERNAL_DATA_NOT_FETCHED"
    ind = indodax_daily()
    is_start = first_warm_day(ind)
    is_blocks = [("start-2022", str(is_start.date()), "2022-12-31"),
                 ("2023-2024", "2023-01-01", "2024-12-31"),
                 ("2025-2026", "2025-01-01", "2026-12-08")]
    report["indodax_in_sample_reference"] = study(ind, is_start, IS_END, is_blocks, 2)
    text = json.dumps(report, indent=1, default=float)
    if args.out:
        args.out.write_text(text, encoding="utf-8")
    for name, rep in [(f"OOS {c}", r) for c, r in report["oos"].items()] + [
            ("Indodax IN-SAMPLE", report["indodax_in_sample_reference"])]:
        if "ensemble" not in rep:
            print(name, rep["verdict"])
            continue
        e, b = rep["ensemble"], rep["buy_and_hold"]
        print(f"{name} {rep['window']} verdict {rep['verdict']} criteria {rep['criteria']}")
        print(f"  ens sharpe {e['sharpe']:.2f} ret {e['total_return']:+.1%}"
              f" dd {e['max_drawdown']:.1%} | b&h sharpe {b['sharpe']:.2f}"
              f" ret {b['total_return']:+.1%} dd {b['max_drawdown']:.1%}"
              f" | random beaten {rep['random_timing']['share_of_draws_beaten']:.1%}"
              f" | DSR {rep['selection']['deflated_sharpe']['probability']}"
              f" | hurdle {rep['turnover_hurdle']}")
    print("VERDICT", report["verdict"], "currency", primary)


if __name__ == "__main__":
    main()
