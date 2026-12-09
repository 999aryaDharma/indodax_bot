"""Swing research (owner request 2026-12-09): every model family on 4h bars, judged on net money.

Why 4h: on 1h bars a ~0.6% taker round trip is as large as the typical move, and batch 2 showed
gross -3..-14% turning into net -34..-93%. Here the decision is taken at a 4h close, the entry is
the NEXT 4h open, the exit the close H bars later, net of the verified taker schedule.

Rules fixed before any result was seen (see docs/research/swing-models-2026-12.md):
  * train: decisions whose exit closes before 2025-01-01; validation: 2025 (early stopping,
    threshold and config choice); test: 2026-01-01..2026-12-08, scored once for the chosen config.
  * <= 30 trials per model family, failed ones included; 3 seeds; median and worst are reported.
  * a model trades alone: flat -> long when its probability >= the threshold chosen on 2025 by
    net log-return (>= 20 validation trades), one position, held exactly H bars.
  * PASS: test median AND worst seed net return > 0, median beats entering at every chance,
    and >= 30 test trades. Anything else is reported as a fail; nothing is retuned on 2026.

Part 2 (C02 meta-label, M05 family): trades from `labels/base_trades.py` on 1h bars; trained on
trades exited before 2025, threshold chosen on 2025 net PnL, 2026 scored once.

    python scripts/research_swing_models.py --out docs/research/swing-models-2026-12.json
"""

from __future__ import annotations

import argparse
import json
import math
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))

import numpy as np  # noqa: E402
import pandas as pd  # noqa: E402

from indodax_lab.web.fee_rates import resolve_fee_rates  # noqa: E402

PAIRS = ("btc_idr", "eth_idr", "sol_idr")
VAL_START = pd.Timestamp("2025-01-01", tz="UTC")
TEST_START = pd.Timestamp("2026-01-01", tz="UTC")
SEEDS = (11, 22, 33)
SEQ = 42  # 7 days of 4h bars for the sequence models
MIN_VAL_TRADES = 20
MIN_TEST_TRADES = 30
MAX_TRIALS = 30


def load_1h(pair: str) -> pd.DataFrame:
    base = ROOT / "lab-data-fetch2/bronze/dataset=candles/schema=v1/interval=1h" / f"pair={pair}"
    bars = pd.concat([pd.read_parquet(p) for p in sorted(base.rglob("*.parquet"))])
    bars = bars.drop_duplicates("open_time").sort_values("open_time").set_index("open_time")
    for column in ("open", "high", "low", "close", "base_volume"):
        bars[column] = bars[column].astype(float)
    return bars[["close_time", "open", "high", "low", "close", "base_volume"]]


def to_4h(h1: pd.DataFrame) -> pd.DataFrame:
    """Closed 4h bars; a 4h bucket missing any hour is dropped, never filled."""
    g = h1.drop(columns="close_time").resample("4h", label="left", closed="left")
    bars = g.agg({"open": "first", "high": "max", "low": "min", "close": "last", "base_volume": "sum"})
    bars["n"] = g["close"].count()
    return bars[bars["n"] == 4].drop(columns="n")


def features(b: pd.DataFrame, btc: pd.DataFrame) -> pd.DataFrame:
    c, h, lo = b["close"], b["high"], b["low"]
    lc = np.log(c)
    tr = pd.concat([h - lo, (h - c.shift()).abs(), (lo - c.shift()).abs()], axis=1).max(axis=1)
    ema = lambda s, n: s.ewm(span=n, adjust=False, min_periods=n).mean()  # noqa: E731
    delta = c.diff()
    up = delta.clip(lower=0).ewm(alpha=1 / 14, adjust=False, min_periods=14).mean()
    down = (-delta.clip(upper=0)).ewm(alpha=1 / 14, adjust=False, min_periods=14).mean()
    mean20, std20 = c.rolling(20).mean(), c.rolling(20).std(ddof=0)
    lv = np.log(b["base_volume"].where(b["base_volume"] > 0))
    blc = np.log(btc["close"]).reindex(b.index)
    f = pd.DataFrame(
        {
            "r1": lc.diff(1), "r6": lc.diff(6), "r42": lc.diff(42), "r180": lc.diff(180),
            "atr_pct": tr.ewm(alpha=1 / 14, adjust=False, min_periods=14).mean() / c,
            "ema_20_50": ema(c, 20) / ema(c, 50) - 1, "ema_50_200": ema(c, 50) / ema(c, 200) - 1,
            "bb_z": (c - mean20) / std20, "bb_width": 4 * std20 / mean20,
            "rsi": 100 - 100 / (1 + up / down) - 50,
            "vol_z": (lv - lv.rolling(42).mean()) / lv.rolling(42).std(ddof=0),
            "dist_high_42": c / h.rolling(42).max() - 1, "rv_42": lc.diff().rolling(42).std(ddof=0),
            "btc_r6": blc.diff(6), "btc_r42": blc.diff(42),
        }
    )
    return f.replace([np.inf, -np.inf], np.nan)


def outcomes(b: pd.DataFrame, horizon: int, buy: float, sell: float) -> pd.Series:
    """Net return of a trade decided at bar i's close: buy at i+1 open, sell at i+H close."""
    entry = b["open"].shift(-1)
    exit_ = b["close"].shift(-horizon)
    # The hold must be contiguous 4h bars: a hole inside it makes the outcome unknown, not zero.
    span = b.index.to_series().shift(-horizon) - b.index.to_series()
    ok = span == pd.Timedelta(hours=4 * horizon)
    return (exit_ / entry * (1 - buy) * (1 - sell) - 1).where(ok)


def simulate(p: np.ndarray, net: np.ndarray, horizon: int, threshold: float) -> dict:
    """One position, flat -> long at p >= threshold, held H bars. Compounded on the decision grid."""
    trades, i = [], 0
    while i < len(p):
        if p[i] >= threshold and np.isfinite(net[i]):
            trades.append(net[i])
            i += horizon
        else:
            i += 1
    t = np.array(trades)
    if len(t) == 0:
        return {"trades": 0, "net_return": 0.0, "win_rate": None, "max_drawdown": 0.0}
    eq = np.cumprod(1 + t)
    dd = float(np.max(1 - eq / np.maximum.accumulate(np.concatenate([[1.0], eq]))[1:]))
    return {"trades": len(t), "net_return": float(eq[-1] - 1), "win_rate": float((t > 0).mean()),
            "max_drawdown": dd, "mean_trade": float(t.mean())}


def pick_threshold(p: np.ndarray, net: np.ndarray, horizon: int) -> tuple[float, dict]:
    best = None
    for q in (0.4, 0.5, 0.6, 0.7, 0.8, 0.85, 0.9, 0.95):
        thr = float(np.quantile(p, q))
        r = simulate(p, net, horizon, thr)
        if r["trades"] < MIN_VAL_TRADES:
            continue
        score = math.log1p(r["net_return"]) if r["net_return"] > -1 else -1e9
        if best is None or score > best[0]:
            best = (score, thr, r)
    if best is None:
        return math.inf, {"trades": 0, "net_return": 0.0}
    return best[1], best[2]


# ---------------------------------------------------------------- model families
def tabular(kind: str, params: dict, seed: int):
    from sklearn.ensemble import IsolationForest, RandomForestClassifier
    from sklearn.linear_model import LogisticRegression
    from xgboost import XGBClassifier

    if kind == "M01_logistic":
        return LogisticRegression(C=params["C"], max_iter=2000)
    if kind == "M02_xgboost":
        return XGBClassifier(n_estimators=400, max_depth=params["depth"], learning_rate=params["lr"],
                             subsample=0.8, colsample_bytree=0.8, min_child_weight=params["mcw"],
                             random_state=seed, n_jobs=8, eval_metric="logloss",
                             early_stopping_rounds=40)
    if kind == "M03_random_forest":
        return RandomForestClassifier(n_estimators=300, max_depth=params["depth"],
                                      min_samples_leaf=params["leaf"], random_state=seed, n_jobs=8)
    if kind == "M06_anomaly":
        return IsolationForest(n_estimators=300, contamination=params["contamination"], random_state=seed)
    raise ValueError(kind)


def torch_model(kind: str, n_feat: int, params: dict):
    import torch
    from torch import nn

    width = params["width"]

    class MLP(nn.Module):  # D01 family: the last bar's features only
        def __init__(self):
            super().__init__()
            self.net = nn.Sequential(nn.Linear(n_feat, width), nn.GELU(), nn.Dropout(params["dropout"]),
                                     nn.Linear(width, width), nn.GELU(), nn.Linear(width, 1))

        def forward(self, x):
            return self.net(x[:, -1])

    class TCN(nn.Module):  # D02 family: causal dilated convolutions
        def __init__(self):
            super().__init__()
            layers, ch = [], n_feat
            for d in (1, 2, 4, 8):
                layers += [nn.ConstantPad1d((2 * d, 0), 0.0), nn.Conv1d(ch, width, 3, dilation=d), nn.GELU(),
                           nn.Dropout(params["dropout"])]
                ch = width
            self.net, self.head = nn.Sequential(*layers), nn.Linear(width, 1)

        def forward(self, x):
            return self.head(self.net(x.transpose(1, 2))[:, :, -1])

    class ResNetLSTM(nn.Module):  # D03 family: residual conv block, then a one-way LSTM
        def __init__(self):
            super().__init__()
            self.inp = nn.Conv1d(n_feat, width, 1)
            self.block = nn.Sequential(nn.ConstantPad1d((2, 0), 0.0), nn.Conv1d(width, width, 3), nn.GELU(),
                                       nn.ConstantPad1d((2, 0), 0.0), nn.Conv1d(width, width, 3))
            self.lstm, self.head = nn.LSTM(width, width, batch_first=True), nn.Linear(width, 1)
            self.drop = nn.Dropout(params["dropout"])

        def forward(self, x):
            z = self.inp(x.transpose(1, 2))
            z = torch.relu(z + self.block(z)).transpose(1, 2)
            out, _ = self.lstm(self.drop(z))
            return self.head(out[:, -1])

    class ITransformer(nn.Module):  # D04 family: each feature's history is one token
        def __init__(self):
            super().__init__()
            self.embed = nn.Linear(SEQ, width)
            layer = nn.TransformerEncoderLayer(width, 4, 2 * width, params["dropout"], batch_first=True)
            self.enc, self.head = nn.TransformerEncoder(layer, 2), nn.Linear(width * n_feat, 1)

        def forward(self, x):
            return self.head(self.enc(self.embed(x.transpose(1, 2))).flatten(1))

    return {"D01_mlp": MLP, "D02_tcn": TCN, "D03_resnet_lstm": ResNetLSTM, "D04_itransformer": ITransformer}[kind]()


def fit_torch(kind, params, seed, xtr, ytr, xva, yva):
    import torch

    torch.manual_seed(seed)
    np.random.seed(seed)
    dev = "cuda" if torch.cuda.is_available() else "cpu"
    model = torch_model(kind, xtr.shape[2], params).to(dev)
    opt = torch.optim.AdamW(model.parameters(), lr=params["lr"], weight_decay=1e-3)
    loss_fn = torch.nn.BCEWithLogitsLoss()
    xt, yt = torch.tensor(xtr, device=dev), torch.tensor(ytr, device=dev)
    xv, yv = torch.tensor(xva, device=dev), torch.tensor(yva, device=dev)
    best, best_state, patience = math.inf, None, 0
    for _epoch in range(50):  # repo DL budget: 50 epochs, patience 7
        model.train()
        order = torch.randperm(len(xt), device=dev)
        for k in range(0, len(xt), 256):
            idx = order[k:k + 256]
            opt.zero_grad()
            loss_fn(model(xt[idx]).squeeze(1), yt[idx]).backward()
            opt.step()
        model.eval()
        with torch.no_grad():
            v = float(loss_fn(model(xv).squeeze(1), yv))
        if v < best - 1e-5:
            best, best_state, patience = v, {k: t.clone() for k, t in model.state_dict().items()}, 0
        else:
            patience += 1
            if patience >= 7:
                break
    model.load_state_dict(best_state)
    model.eval()

    def predict(x):
        with torch.no_grad():
            return torch.sigmoid(model(torch.tensor(x, device=dev)).squeeze(1)).cpu().numpy()

    return predict


GRIDS = {
    "M01_logistic": [{"C": c} for c in (0.01, 0.1, 1.0)],
    "M02_xgboost": [{"depth": d, "lr": lr, "mcw": m} for d in (2, 3) for lr in (0.03,) for m in (5, 20)],
    "M03_random_forest": [{"depth": d, "leaf": leaf} for d in (4, 8) for leaf in (20,)],
    "M06_anomaly": [{"contamination": c} for c in (0.1, 0.2)],
    "D01_mlp": [{"width": 32, "dropout": 0.2, "lr": 1e-3}],
    "D02_tcn": [{"width": 32, "dropout": 0.2, "lr": 1e-3}],
    "D03_resnet_lstm": [{"width": 32, "dropout": 0.2, "lr": 1e-3}],
    "D04_itransformer": [{"width": 32, "dropout": 0.2, "lr": 5e-4}],
}
HORIZONS = (6, 18)  # 1 day and 3 days of 4h bars


FACTOR_ROOT = ROOT / "lab-data-fetch2/factors"


def _as_of(factor_id: str, asset: str, at: pd.DatetimeIndex) -> pd.Series:
    """Point-in-time factor value at each decision: latest row available, within its staleness."""
    from indodax_lab.features.external_factors import FactorStore, load_factor_registry

    registry, _ = load_factor_registry(ROOT / "configs/factors/market_v1.yaml")
    spec = {x.factor_id: x for x in registry.factors}
    rows = [o for o in FactorStore(FACTOR_ROOT, spec).observations(factor_id) if o.asset == asset]
    obs = pd.DataFrame({"available_at": pd.to_datetime([o.available_at for o in rows], utc=True),
                        "value": [float(o.value) for o in rows]}).sort_values("available_at")
    left = pd.DataFrame({"t": at}).sort_values("t")
    merged = pd.merge_asof(left, obs, left_on="t", right_on="available_at", direction="backward",
                           tolerance=pd.Timedelta(seconds=spec[factor_id].max_staleness_seconds))
    return pd.Series(merged["value"].to_numpy(), index=at)


def factor_features(pair: str, b: pd.DataFrame, h1: pd.DataFrame) -> pd.DataFrame:
    """Fixed before any v2 result: funding (level, 7-day mean), fear & greed (level, 7-day change),
    Indodax premium over the global price in IDR. Decided at the 4h close (open_time + 4h)."""
    asset = pair.split("_")[0]
    at = b.index + pd.Timedelta(hours=4)
    funding = _as_of("funding_rate_daily", asset, at)
    fng = _as_of("fear_greed_index", "crypto", at)
    # Premium at each daily close, from the 1h bar closing at 00:00 UTC, known once both are.
    day_close = h1["close"][h1["close_time"].dt.hour.eq(0) & h1["close_time"].dt.minute.eq(0)]
    day_ts = pd.DatetimeIndex(h1.loc[day_close.index, "close_time"])
    glob = _as_of("global_close_usdt", asset, day_ts + pd.Timedelta(minutes=1))
    fx = _as_of("usd_idr", "usd", day_ts + pd.Timedelta(minutes=1))
    premium = pd.Series(day_close.to_numpy() / (glob.to_numpy() * fx.to_numpy()) - 1,
                        index=day_ts + pd.Timedelta(minutes=1))
    prem = pd.merge_asof(pd.DataFrame({"t": at}), premium.rename("p").rename_axis("a").reset_index(),
                         left_on="t", right_on="a", direction="backward",
                         tolerance=pd.Timedelta(days=2))["p"].to_numpy()
    out = pd.DataFrame({"funding": funding.to_numpy(), "fng": fng.to_numpy(), "premium": prem},
                       index=b.index)
    out["funding_7d"] = out["funding"].rolling(42).mean()
    out["fng_chg_7d"] = out["fng"].diff(42)
    return out


WITH_FACTORS = False


def build_pair(pair: str, btc4: pd.DataFrame, buy: float, sell: float):
    h1 = load_1h(pair)
    b = to_4h(h1)
    f = features(b, btc4)
    if WITH_FACTORS:
        f = f.join(factor_features(pair, b, h1))
    return b, f, {h: outcomes(b, h, buy, sell) for h in HORIZONS}


def run_family(kind: str, data: dict) -> dict:
    """data[pair] = (bars, feats, outcomes). One model per pair, configs x horizons x seeds."""
    trials, results = 0, []
    for horizon in HORIZONS:
        for params in GRIDS[kind]:
            trials += 1
            assert trials <= MAX_TRIALS, kind
            per_pair = {}
            for pair, (b, f, outs) in data.items():
                net = outs[horizon]
                ts = f.index
                valid = f.notna().all(axis=1)
                if kind.startswith("D"):
                    # Sequence rows: SEQ consecutive complete 4h bars ending at the decision.
                    contiguous = (ts.to_series().diff(SEQ - 1) == pd.Timedelta(hours=4 * (SEQ - 1)))
                    valid &= contiguous & valid.rolling(SEQ).sum().eq(SEQ)
                exit_ts = ts + pd.Timedelta(hours=4 * horizon)
                train = valid & net.notna() & (exit_ts < VAL_START)
                val = valid & net.notna() & (ts >= VAL_START) & (exit_ts < TEST_START)
                test = valid & net.notna() & (ts >= TEST_START)
                mu, sd = f[train].mean(), f[train].std(ddof=0).replace(0, 1)
                z = ((f - mu) / sd).fillna(0.0).to_numpy(np.float32)  # filled rows are never `valid`
                y = (net > 0).astype(np.float32).to_numpy()
                n = net.to_numpy()

                def rows(mask):
                    idx = np.flatnonzero(mask.to_numpy())
                    if kind.startswith("D"):
                        return np.stack([z[i - SEQ + 1:i + 1] for i in idx]), idx
                    return z[idx], idx

                (xtr, itr), (xva, iva), (xte, ite) = rows(train), rows(val), rows(test)
                seeds = []
                for seed in SEEDS:
                    if kind.startswith("D"):
                        predict = fit_torch(kind, params, seed, xtr, y[itr], xva, y[iva])
                        pv, pt = predict(xva), predict(xte)
                    else:
                        m = tabular(kind, params, seed)
                        if kind == "M06_anomaly":
                            m.fit(xtr)
                            pv, pt = m.score_samples(xva), m.score_samples(xte)  # high = normal: enter
                        elif kind == "M02_xgboost":
                            m.fit(xtr, y[itr], eval_set=[(xva, y[iva])], verbose=False)
                            pv, pt = m.predict_proba(xva)[:, 1], m.predict_proba(xte)[:, 1]
                        else:
                            m.fit(xtr, y[itr])
                            pv, pt = m.predict_proba(xva)[:, 1], m.predict_proba(xte)[:, 1]
                    thr, val_r = pick_threshold(pv, n[iva], horizon)
                    seeds.append({"seed": seed, "threshold": thr, "val": val_r, "_pt": pt, "_nt": n[ite]})
                    if kind in ("M01_logistic",):
                        break  # deterministic: one seed is all three
                per_pair[pair] = seeds
            val_med = float(np.median([s["val"]["net_return"] for ss in per_pair.values() for s in ss]))
            results.append({"horizon": horizon, "params": params, "val_median": val_med, "per_pair": per_pair})
    # Choose the config on 2025 only, then open 2026 for it alone.
    chosen = max(results, key=lambda r: r["val_median"])
    report = {"family": kind, "trials": trials, "chosen": {"horizon": chosen["horizon"], "params": chosen["params"]},
              "validation_by_trial": [{"horizon": r["horizon"], "params": r["params"], "val_median_net": r["val_median"]}
                                      for r in results], "pairs": {}}
    for pair, seeds in chosen["per_pair"].items():
        h = chosen["horizon"]
        tests = [simulate(s["_pt"], s["_nt"], h, s["threshold"]) for s in seeds]
        always = simulate(np.ones_like(seeds[0]["_nt"]), seeds[0]["_nt"], h, 0.5)
        nets = sorted(t["net_return"] for t in tests)
        med, worst = float(np.median(nets)), nets[0]
        trades = int(np.median([t["trades"] for t in tests]))
        passed = med > 0 and worst > 0 and med > always["net_return"] and trades >= MIN_TEST_TRADES
        report["pairs"][pair] = {
            "validation_2025": [s["val"] | {"seed": s["seed"], "threshold": s["threshold"]} for s in seeds],
            "test_2026": tests, "test_2026_median_net": med, "test_2026_worst_net": worst,
            "test_2026_enter_every_chance": always, "verdict": "PASS" if passed else "FAIL",
        }
    return report


def meta_label_c02(buy: float, sell: float) -> dict:
    """Part 2: retrain the C02 TAKE/SKIP filter through 2024, threshold on 2025 net PnL, test 2026."""
    from indodax_lab.features.builder import build_feature_frame
    from indodax_lab.features.registry import load_feature_registry
    from indodax_lab.labels.base_trades import c02_meta_samples
    from indodax_lab.models.m05_meta_label import M05Config, M05MetaLabelTrainer
    from indodax_lab.strategies.c02 import load_c02_specification

    names = ["log_ret_1_1h", "log_ret_6_1h", "log_ret_24_1h", "atr_pct_14_1h", "ema_ratio_20_50_1h",
             "bb_z_20_1h", "bb_width_20_1h", "rsi_centered_14_1h", "adx_14_1h", "volume_z_20_1h"]
    registry = load_feature_registry(ROOT / "configs/features/tabular_bar_v1.yaml")
    atr_mult = float(load_c02_specification(ROOT / "configs/strategies/C02_v1.yaml").parameters.get("atr_multiplier", 1.5))
    out, cost = {}, buy + sell
    for pair in PAIRS:
        base = ROOT / "lab-data-fetch2/bronze/dataset=candles/schema=v1/interval=1h" / f"pair={pair}"
        h1 = pd.concat([pd.read_parquet(x) for x in sorted(base.rglob("*.parquet"))])
        h1 = h1.drop_duplicates("open_time").sort_values("open_time").reset_index(drop=True)
        for column in ("open", "high", "low", "close", "base_volume"):
            h1[column] = h1[column].astype(float)
        frame = build_feature_frame(h1, registry=registry, dataset_snapshot_id=f"local-{pair}-1h")
        samples = c02_meta_samples(h1, frame, names, atr_multiplier=atr_mult, horizon=24, round_trip_cost=cost)
        tr = [s for s in samples if s.exit_time < VAL_START.to_pydatetime()]
        va = [s for s in samples if VAL_START.to_pydatetime() <= s.entry_time and s.exit_time < TEST_START.to_pydatetime()]
        te = [s for s in samples if s.entry_time >= TEST_START.to_pydatetime()]

        def pnl(sel):
            r = np.array([s.realized_return for s in sel])
            return {"trades": len(r), "net_return": float(np.prod(1 + r) - 1) if len(r) else 0.0,
                    "win_rate": float((r > 0).mean()) if len(r) else None}

        trials = []
        for depth in (3, 5):
            for n_est in (100, 300):
                seeds = []
                for seed in SEEDS:
                    t = M05MetaLabelTrainer(M05Config(model_id=f"M05_{pair}", version="2.0.0", take_threshold=0.5,
                                                      n_estimators=n_est, max_depth=depth, seed=seed))
                    t.train(tr)
                    pv, pt = t.predict_take_proba(va), t.predict_take_proba(te)
                    best = None
                    for q in (0.0, 0.3, 0.5, 0.7, 0.8, 0.9):
                        thr = float(np.quantile(pv, q))
                        r = pnl([s for s, p in zip(va, pv) if p >= thr])
                        if r["trades"] >= MIN_VAL_TRADES and (best is None or r["net_return"] > best[1]["net_return"]):
                            best = (thr, r)
                    seeds.append({"seed": seed, "threshold": best[0], "val": best[1], "_pt": pt})
                trials.append({"depth": depth, "n_estimators": n_est, "seeds": seeds,
                               "val_median": float(np.median([s["val"]["net_return"] for s in seeds]))})
        chosen = max(trials, key=lambda t: t["val_median"])
        tests = [pnl([s for s, p in zip(te, sd["_pt"]) if p >= sd["threshold"]]) for sd in chosen["seeds"]]
        nets = sorted(t["net_return"] for t in tests)
        base = pnl(te)
        med = float(np.median(nets))
        passed = med > 0 and nets[0] > 0 and med > base["net_return"] and int(np.median([t["trades"] for t in tests])) >= MIN_TEST_TRADES
        out[pair] = {"train_trades": len(tr), "val_trades": len(va), "test_trades": len(te), "trials": len(trials),
                     "chosen": {"depth": chosen["depth"], "n_estimators": chosen["n_estimators"]},
                     "validation_2025": [s["val"] | {"seed": s["seed"], "threshold": s["threshold"]} for s in chosen["seeds"]],
                     "test_2026_base_c02": base, "test_2026_filtered": tests,
                     "verdict": "PASS" if passed else "FAIL"}
    return out


def self_check() -> None:
    """The money arithmetic the verdicts rest on."""
    idx = pd.date_range("2025-01-01", periods=6, freq="4h", tz="UTC")
    b = pd.DataFrame({"open": [10, 11, 12, 13, 14, 15.0], "close": [11, 12, 13, 14, 15, 16.0]}, index=idx)
    net = outcomes(b, 2, 0.01, 0.01)
    assert abs(net.iloc[0] - (13 / 11 * 0.99 * 0.99 - 1)) < 1e-12  # buy next open, sell close H bars on
    assert net.iloc[-2:].isna().all()  # no future bar: unknown, never zero
    holed = outcomes(b.drop(idx[2]), 2, 0.0, 0.0)
    assert np.isnan(holed.iloc[0])  # a hole inside the hold: unknown
    r = simulate(np.array([1, 1, 0, 1, 1.0]), np.array([0.1, 0.5, 0.5, -0.5, 0.2]), 2, 0.5)
    assert r["trades"] == 2 and abs(r["net_return"] - (1.1 * 0.5 - 1)) < 1e-12  # no overlap
    assert abs(r["max_drawdown"] - (1 - 0.55 / 1.1)) < 1e-12


def main() -> None:
    self_check()
    parser = argparse.ArgumentParser()
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--families", default=",".join(GRIDS))
    parser.add_argument("--skip-meta", action="store_true")
    parser.add_argument("--with-factors", action="store_true")
    args = parser.parse_args()
    fees = resolve_fee_rates(ROOT / "configs/costs/indodax_idr_v1.yaml")
    if "blocked" in fees:
        raise SystemExit(f"cost schedule unusable: {fees['blocked']}")
    buy, sell = float(fees["buy_rate"]), float(fees["sell_rate"])
    btc4 = to_4h(load_1h("btc_idr"))
    global WITH_FACTORS
    WITH_FACTORS = args.with_factors
    data = {pair: build_pair(pair, btc4, buy, sell) for pair in PAIRS}
    report = {"fees": fees, "rules": __doc__, "families": {}, "c02_meta_label": None}
    if args.families == "none":
        report = json.loads(args.out.read_text(encoding="utf-8"))
    for kind in [] if args.families == "none" else args.families.split(","):
        print("==", kind, flush=True)
        report["families"][kind] = run_family(kind, data)
        for pair, r in report["families"][kind]["pairs"].items():
            print(f"  {pair} {r['verdict']} test median {r['test_2026_median_net']:+.1%} worst {r['test_2026_worst_net']:+.1%}"
                  f" always {r['test_2026_enter_every_chance']['net_return']:+.1%}", flush=True)
        args.out.write_text(json.dumps(report, indent=1, default=str), encoding="utf-8")
    if not args.skip_meta:
        print("== C02 meta-label", flush=True)
        report["c02_meta_label"] = meta_label_c02(buy, sell)
        for pair, r in report["c02_meta_label"].items():
            print(f"  {pair} {r['verdict']} base {r['test_2026_base_c02']['net_return']:+.1%} filtered "
                  f"{sorted(t['net_return'] for t in r['test_2026_filtered'])}", flush=True)
    args.out.write_text(json.dumps(report, indent=1, default=str), encoding="utf-8")


if __name__ == "__main__":
    main()
