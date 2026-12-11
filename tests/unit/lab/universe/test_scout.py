"""Scout: closed daily bars only, honest exclusions, ranked watchlist, immutable reports."""

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta
from decimal import Decimal

import pytest

from indodax_lab.cli.scout import run_once
from indodax_lab.data.indodax_candles import HttpResponse
from indodax_lab.universe.scout import (
    POLICY_VERSION,
    DailyBar,
    read_latest,
    scout,
    track_record,
    write_report,
)

AS_OF = datetime(2026, 12, 9, 6, tzinfo=UTC)
TODAY = datetime(2026, 12, 9, tzinfo=UTC)


def series(daily_growth: float, *, days: int = 100, volume: float = 1e8, last_day_jump: float = 0):
    """Synthetic TEST ONLY closed bars ending yesterday, plus today's partial bar."""
    out, price = [], 100.0
    for i in range(days, 0, -1):
        price *= 1 + daily_growth
        out.append(DailyBar(TODAY - timedelta(days=i), Decimal(str(price * 1.01)),
                            Decimal(str(price * 0.99)), Decimal(str(round(price, 6))),
                            Decimal(str(volume))))
    jump = price * (1 + last_day_jump)
    out.append(DailyBar(TODAY, Decimal(str(jump)), Decimal(str(price)), Decimal(str(jump)),
                        Decimal("1")))
    return out


def cap(coin: str, usd: float = 5e7, fdv: float | None = 5e7, volume: float = 5e6, ath=-50.0):
    """Synthetic TEST ONLY CoinGecko fields for one pair."""
    return {"coin_id": coin, "market_cap_usd": usd, "fdv_usd": fdv, "volume_24h_usd": volume,
            "ath_change_pct": ath, "market_cap_rank": 500}


def caps(*coins: str) -> dict:
    return {f"{coin}_idr": cap(coin) for coin in coins}


def row(coin: str, **extra):
    return {"ticker_id": f"{coin}_idr", "symbol": f"{coin.upper()}IDR", "base_currency": "idr",
            "traded_currency": coin, "description": f"{coin.upper()}/IDR", **extra}


def test_ranks_scoutable_altcoins_and_counts_every_exclusion():
    pairs = [row("btc"), row("usdt"), row("up"), row("flat"), row("down"), row("sleepy"),
             row("young"), row("halted", is_maintenance=1)]
    bars = {
        "btc_idr": series(0.001), "usdt_idr": series(0), "up_idr": series(0.01),
        "flat_idr": series(0.0), "down_idr": series(-0.01),
        "sleepy_idr": series(0.02, volume=10),  # ~Rp 1.000 a day: too illiquid to trade
        "young_idr": series(0.05, days=30),
    }
    report = scout(pairs, bars, AS_OF, caps("up", "flat", "down", "sleepy", "young"))

    assert report["universe"]["excluded"] == {
        "MAJOR": 1, "PEGGED": 1, "SUSPENDED": 1, "TOO_ILLIQUID": 1, "HISTORY_TOO_SHORT": 1}
    assert [p["pair"] for p in report["prospects"]] == ["up_idr", "flat_idr", "down_idr"]
    best = report["prospects"][0]
    assert best["attributes"]["momentum"] == 100.0 and best["attributes"]["trend"] == 100.0
    assert report["prospects"][-1]["attributes"]["trend"] == 0.0
    assert report["btc_return_30d"] == pytest.approx(1.001 ** 30 - 1, rel=1e-6)


def test_todays_partial_bar_never_counts():
    pairs = [row("up"), row("calm")]
    market = caps("up", "calm")
    quiet = scout(pairs, {"up_idr": series(0.0), "calm_idr": series(0.0)}, AS_OF, market)
    jumped = scout(pairs, {"up_idr": series(0.0, last_day_jump=3.0), "calm_idr": series(0.0)},
                   AS_OF, market)
    assert quiet["prices"]["up_idr"] == jumped["prices"]["up_idr"]
    quiet.pop("prices"), jumped.pop("prices")
    assert quiet["prospects"] == jumped["prospects"]
    assert "PUMP" not in jumped["prospects"][0]["flags"]


def test_flags_a_pump_and_thin_liquidity():
    bars = series(0.0, volume=5e6)  # ~Rp 500 jt a day: tradable but thin
    spike = bars[-3]
    bars[-3] = DailyBar(spike.open_time, spike.close * 2, spike.low, spike.close * 2,
                        spike.base_volume)
    report = scout([row("pumpy")], {"pumpy_idr": bars}, AS_OF, caps("pumpy"))
    assert set(report["prospects"][0]["flags"]) >= {"PUMP", "THIN_LIQUIDITY"}


def test_reports_are_immutable_and_the_newest_is_served(tmp_path):
    assert read_latest(tmp_path)["status"] == "UNAVAILABLE"
    report = scout([row("up")], {"up_idr": series(0.01)}, AS_OF, caps("up"))
    write_report(tmp_path, report)
    with pytest.raises(FileExistsError):
        write_report(tmp_path, report)
    later = {**report, "as_of": (AS_OF + timedelta(days=1)).isoformat()}
    write_report(tmp_path, later)
    served = read_latest(tmp_path)
    assert served["status"] == "AVAILABLE" and served["data"]["as_of"] == later["as_of"]
    assert served["data"]["runs"] == 2
    assert "prices" not in served["data"]  # scoring input, not for the page
    assert served["data"]["track_record"]["status"] == "UNAVAILABLE"  # nothing 7 days old yet


def test_small_caps_only_scored_on_size_float_activity_and_unknown_is_never_zero():
    coins = ("big", "tiny", "lowfloat", "nofdv", "unmapped")
    pairs = [row(c) for c in coins]
    bars = {f"{c}_idr": series(0.005) for c in coins}
    market = {
        "big_idr": cap("big", usd=2e9, fdv=2e9),  # above USD 1 bn: not a small cap
        "tiny_idr": cap("tiny", usd=1e7, fdv=1e7, volume=1e6),  # 10 % volume/cap: healthy
        "lowfloat_idr": cap("lowfloat", usd=5e7, fdv=2e8, volume=1e5),  # 25 % float, 0.2 % volume
        "nofdv_idr": cap("nofdv", usd=5e7, fdv=None, ath=-95.0),
    }
    report = scout(pairs, bars, AS_OF, market)
    assert report["universe"]["excluded"] == {"NOT_SMALL_CAP": 1, "NO_MARKET_DATA": 1}
    by = {p["pair"]: p for p in report["prospects"]}
    assert by["tiny_idr"]["attributes"]["size"] == 100.0  # the smallest cap
    assert by["tiny_idr"]["attributes"]["float"] == 100.0
    assert by["tiny_idr"]["attributes"]["activity"] == 100.0
    assert by["lowfloat_idr"]["attributes"]["float"] == 25.0
    assert by["lowfloat_idr"]["attributes"]["activity"] == 0.0
    assert "LOW_FLOAT" in by["lowfloat_idr"]["flags"]
    no_fdv = by["nofdv_idr"]
    assert no_fdv["attributes"]["float"] is None and "DEEP_DRAWDOWN" in no_fdv["flags"]
    known = {k: w for k, w in report["weights"].items() if k != "float"}
    expected = sum(w * no_fdv["attributes"][k] for k, w in known.items()) / sum(known.values())
    assert no_fdv["overall"] == pytest.approx(expected, abs=0.05)


def test_picks_are_scored_forward_against_btc_and_missing_ones_are_counted():
    def report(day: int, prices: dict, top: list[str], policy: str = POLICY_VERSION) -> dict:
        return {"policy_version": policy, "as_of": (AS_OF + timedelta(days=day)).isoformat(),
                "prices": prices, "prospects": [{"pair": p} for p in top]}

    first = report(0, {"btc_idr": "100", "a_idr": "10", "b_idr": "10", "gone_idr": "5"},
                   ["a_idr", "b_idr", "gone_idr"])
    young = report(5, {"btc_idr": "100", "a_idr": "11"}, ["a_idr"])  # under 7 days: not judged
    old_policy = report(0, {"btc_idr": "100", "a_idr": "1"}, ["a_idr"], policy="scout_v1")
    latest = report(8, {"btc_idr": "110", "a_idr": "20", "b_idr": "10"}, [])
    record = track_record([old_policy, first, young, latest])
    assert record["status"] == "AVAILABLE" and record["reports"] == 1
    assert record["picks"] == 2 and record["missing"] == 1  # gone_idr has no price now
    assert record["mean_return"] == pytest.approx((1.0 + 0.0) / 2)
    assert record["mean_btc_return"] == pytest.approx(0.10)
    assert record["beat_btc_rate"] == 0.5  # a doubled, b flat while BTC +10 %


class FakeTransport:
    """Public endpoints only; a broken coin must not stop the run."""

    def __init__(self):
        self.calls = []

    def get(self, url, *, params, timeout):
        self.calls.append(params.get("symbol", url))
        if "coingecko" in url:
            rows = [{"id": i, "market_cap": 3e7, "fully_diluted_valuation": 3e7,
                     "total_volume": 3e6, "ath_change_percentage": -40.0, "market_cap_rank": 700}
                    for i in params["ids"].split(",")]
            return HttpResponse(200, {}, json.dumps(rows).encode())
        if url.endswith("/api/pairs"):
            rows = [row(c, coingecko_id=f"{c}-coin") for c in ("btc", "up", "bad")]
            return HttpResponse(200, {}, json.dumps(rows).encode())
        if params["symbol"] == "BADIDR":
            return HttpResponse(500, {}, b"oops")
        bars = series(0.01)[:-1]
        body = [{"Time": int(b.open_time.timestamp()), "Open": float(b.close),
                 "High": float(b.high), "Low": float(b.low), "Close": float(b.close),
                 "Volume": str(b.base_volume)} for b in bars]
        return HttpResponse(200, {}, json.dumps(body).encode())


def test_a_run_stores_raw_bytes_and_writes_one_report(tmp_path):
    transport = FakeTransport()
    path = run_once(tmp_path, transport=transport, clock=lambda: AS_OF, pause_seconds=0,
                    coingecko_pause_seconds=0)
    report = json.loads(path.read_text(encoding="utf-8"))
    assert transport.calls[-3:] == ["BTCIDR", "UPIDR", "BADIDR"]
    assert report["prospects"][0]["metrics"]["coin_id"] == "up-coin"
    assert any((tmp_path / "scout" / "wire" / "coingecko").rglob("markets-0-0.json"))
    assert report["universe"]["fetch_failed"] == 1
    assert [p["pair"] for p in report["prospects"]] == ["up_idr"]
    assert any((tmp_path / "scout" / "wire" / "pairs").iterdir())
    assert "not a buy signal" in report["notice"]


def _metrics(bars: list[DailyBar]) -> dict:
    report = scout([row("up")], {"up_idr": bars}, AS_OF, caps("up"))
    return report["prospects"][0]["metrics"]


def test_returns_are_measured_over_calendar_days_not_candles():
    """A missing day inside the week must not stretch "7d" to eight days (M6)."""
    bars = series(0.01)
    del bars[-4]  # three days ago: no candle
    m = _metrics(bars)
    assert m["return_7d"] == pytest.approx(1.01 ** 7 - 1, rel=1e-6)
    assert m["return_30d"] == pytest.approx(1.01 ** 30 - 1, rel=1e-6)
    assert m["unavailable"] == []


def test_a_missing_anchor_day_makes_that_return_unavailable_never_longer():
    bars = series(0.01)
    del bars[-9]  # exactly 7 days before the last closed bar (bars[-2])
    m = _metrics(bars)
    assert m["return_7d"] is None
    assert m["unavailable"] == ["return_7d"]
    assert m["return_30d"] == pytest.approx(1.01 ** 30 - 1, rel=1e-6)


def test_a_move_across_a_missing_day_is_not_a_daily_move():
    bars = series(0.25, volume=1e9)
    del bars[-4]
    assert _metrics(bars)["max_day_14d"] == pytest.approx(0.25, rel=1e-6)


def test_an_unknown_pump_input_is_flagged_unknown_never_read_as_calm():
    bars = series(0.01)
    del bars[-9]  # return_7d unavailable
    flags = scout([row("up")], {"up_idr": bars}, AS_OF, caps("up"))["prospects"][0]["flags"]
    assert "PUMP_UNKNOWN" in flags and "PUMP" not in flags


def test_a_known_pump_wins_over_an_unknown_input():
    bars = series(0.0, volume=5e9)
    spike = bars[-3]
    bars[-3] = DailyBar(spike.open_time, spike.close * 2, spike.low, spike.close * 2,
                        spike.base_volume)
    del bars[-9]  # return_7d unavailable, the daily spike is still known
    flags = scout([row("up")], {"up_idr": bars}, AS_OF, caps("up"))["prospects"][0]["flags"]
    assert "PUMP" in flags and "PUMP_UNKNOWN" not in flags
