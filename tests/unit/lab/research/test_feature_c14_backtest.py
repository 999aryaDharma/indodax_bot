"""Self-check of the C14 study's daily simulator: next-open fills, fees once per leg, fixed stop."""

import math

import numpy as np
import pandas as pd
import pytest

from scripts.feature_c14_backtest import simulate

BUY, SELL = 0.002, 0.004


def _days(opens, lows, closes):
    idx = pd.date_range("2024-01-01", periods=len(opens), freq="1D", tz="UTC")
    d = pd.DataFrame({"open": opens, "high": closes, "low": lows, "close": closes}, index=idx)
    d["logret"] = np.log(d["close"]).diff()
    return d


def test_long_then_flat_pays_each_fee_once_at_the_next_open():
    d = _days([100, 100, 110, 120], [100, 100, 110, 120], [100, 110, 120, 120])
    target = np.array([1.0, 1.0, 0.0, 0.0])
    sim = simulate(d, target, np.ones(4, dtype=bool), BUY, SELL, vol_target=False)
    # buy at day 1 open 100, sell at day 3 open 120
    assert sim["equity"][-1] == pytest.approx((1 - BUY) * 120 / 100 * (1 - SELL))
    assert sim["round_trips"] == 1


def test_disaster_stop_fills_at_the_stop_or_the_gapped_open_and_blocked_entries_wait():
    d = _days([100, 100, 80, 80], [100, 100, 70, 80], [100, 100, 75, 80])
    target = np.array([1.0, 1.0, 1.0, math.nan])
    sim = simulate(d, target, np.ones(4, dtype=bool), BUY, SELL, vol_target=False)
    # stop 85 (15% under the signal close 100); day 2 opens at 80, below it -> filled at 80;
    # still LONG at day 2's close -> buys again at day 3's open
    after_stop = (1 - BUY) * 80 / 100 * (1 - SELL)
    assert sim["equity"][2] == pytest.approx(after_stop)
    assert sim["equity"][3] == pytest.approx(after_stop * (1 - BUY))
    blocked = simulate(d, target, np.zeros(4, dtype=bool), BUY, SELL, vol_target=False)
    assert blocked["equity"][-1] == 1.0 and blocked["entries_blocked_days"] == 3


def _store(tmp_path, monkeypatch, csv_rows):
    import scripts.feature_c14_backtest as study
    from indodax_lab.features.external_factors import FactorStore, load_factor_registry

    registry, _ = load_factor_registry(study.ROOT / "configs/factors/market_v1.yaml")
    store = FactorStore(tmp_path, {f.factor_id: f for f in registry.factors})
    store.ingest_csv("factor_id,asset,observed_at,value\n" + "\n".join(csv_rows) + "\n")
    monkeypatch.setattr(study, "FACTOR_ROOT", tmp_path)
    return study


def test_as_of_respects_availability_and_the_registered_fx_staleness(tmp_path, monkeypatch):
    # ECB fixing Friday 2023-12-29 14:15, available 16:15; staleness 4 days.
    study = _store(tmp_path, monkeypatch, ["usd_idr,usd,2023-12-29T14:15:00Z,16000"])
    at = pd.Series(pd.to_datetime([
        "2023-12-29T16:00:00Z",  # before publication
        "2023-12-31T00:00:00Z",  # weekend: Friday's fixing
        "2024-01-02T16:14:00Z",  # 3.99 days old
        "2024-01-02T16:16:00Z",  # 4 days + 1 minute: stale
    ], utc=True))
    values = study.as_of("usd_idr", "usd", at)["value"].tolist()
    assert math.isnan(values[0]) and values[1:3] == [16000.0, 16000.0] and math.isnan(values[3])


def test_prior_quantile_window_excludes_the_current_day_and_old_history():
    from indodax_lab.pipelines.entry_gates import idr_premium_gate
    from scripts.feature_c14_backtest import HISTORY_DAYS, _prior_quantile_gate

    values = np.array([10.0] * 100 + [0.0] * HISTORY_DAYS + [0.5])
    verdicts = _prior_quantile_gate(values, lambda cur, prior, i: idr_premium_gate(cur, prior))
    # The 100 old 10.0s are outside the 365-day window, so p90 = 0 and 0.5 is blocked.
    assert verdicts[-1].reason == "IDR_PREMIUM_ABOVE_P90"
    assert verdicts[50].reason == "IDR_PREMIUM_HISTORY_UNAVAILABLE"  # only 50 prior values


def test_premium_pairs_closes_at_the_same_instant_and_never_reads_ahead(tmp_path, monkeypatch):
    study = _store(tmp_path, monkeypatch, [
        "usd_idr,usd,2023-12-29T14:15:00Z,16000",
        *(f"global_close_usdt,btc,2024-01-0{d}T00:00:00Z,{v}" for d, v in ((1, 1.0), (2, 1.1),
                                                                           (3, 1.0))),
        *(f"fear_greed_index,crypto,2024-01-0{d}T00:00:00Z,50" for d in (1, 2, 3)),
        *(f"funding_rate_daily,btc,2024-01-0{d}T00:00:00Z,0.0001" for d in (1, 2, 3)),
    ])
    days = pd.date_range("2024-01-01", periods=3, freq="1D", tz="UTC")
    d = pd.DataFrame({"close_ts": days + pd.Timedelta(days=1), "exp_move": [0.1] * 3},
                     index=days)
    h1 = pd.DataFrame({
        "close_time": pd.to_datetime(["2024-01-01", "2024-01-02", "2024-01-03"], utc=True),
        "close": [16500.0, 17000.0, 18000.0],
    })
    gs = study.gates("btc_idr", d, h1, 0.00632)
    # Day 0 decides at 2024-01-02 00:00: Binance's Jan-1 close is available only a minute later,
    # so the premium uses the Dec-31 close (observed 01-01 00:00) and Indodax at that instant.
    assert gs["premium"][0] == pytest.approx(16500 / 16000 - 1)
    assert gs["premium"][1] == pytest.approx(17000 / (1.1 * 16000) - 1)
    assert math.isnan(gs["premium"][2])  # FX fixing is more than 4 days old by then
    assert not gs["idr_premium"].any()  # no 90-day history: fail closed
    assert not gs["crowding"].any()
