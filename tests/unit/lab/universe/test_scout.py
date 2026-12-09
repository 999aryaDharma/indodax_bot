"""Scout: closed daily bars only, honest exclusions, ranked watchlist, immutable reports."""

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta
from decimal import Decimal

import pytest

from indodax_lab.cli.scout import run_once
from indodax_lab.data.indodax_candles import HttpResponse
from indodax_lab.universe.scout import DailyBar, read_latest, scout, write_report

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
    report = scout(pairs, bars, AS_OF)

    assert report["universe"]["excluded"] == {
        "MAJOR": 1, "PEGGED": 1, "SUSPENDED": 1, "TOO_ILLIQUID": 1, "HISTORY_TOO_SHORT": 1}
    assert [p["pair"] for p in report["prospects"]] == ["up_idr", "flat_idr", "down_idr"]
    best = report["prospects"][0]
    assert best["attributes"]["momentum_30d"] == 100.0 and best["attributes"]["trend"] == 100.0
    assert report["prospects"][-1]["attributes"]["trend"] == 0.0
    assert report["btc_return_30d"] == pytest.approx(1.001 ** 30 - 1, rel=1e-6)


def test_todays_partial_bar_never_counts():
    pairs = [row("up"), row("calm")]
    quiet = scout(pairs, {"up_idr": series(0.0), "calm_idr": series(0.0)}, AS_OF)
    jumped = scout(pairs, {"up_idr": series(0.0, last_day_jump=3.0), "calm_idr": series(0.0)},
                   AS_OF)
    assert quiet["prospects"] == jumped["prospects"]
    assert "PUMP" not in jumped["prospects"][0]["flags"]


def test_flags_a_pump_and_thin_liquidity():
    bars = series(0.0, volume=5e6)  # ~Rp 500 jt a day: tradable but thin
    spike = bars[-3]
    bars[-3] = DailyBar(spike.open_time, spike.close * 2, spike.low, spike.close * 2,
                        spike.base_volume)
    report = scout([row("pumpy")], {"pumpy_idr": bars}, AS_OF)
    assert set(report["prospects"][0]["flags"]) >= {"PUMP", "THIN_LIQUIDITY"}


def test_reports_are_immutable_and_the_newest_is_served(tmp_path):
    assert read_latest(tmp_path)["status"] == "UNAVAILABLE"
    report = scout([row("up")], {"up_idr": series(0.01)}, AS_OF)
    write_report(tmp_path, report)
    with pytest.raises(FileExistsError):
        write_report(tmp_path, report)
    later = {**report, "as_of": (AS_OF + timedelta(days=1)).isoformat()}
    write_report(tmp_path, later)
    served = read_latest(tmp_path)
    assert served["status"] == "AVAILABLE" and served["data"]["as_of"] == later["as_of"]
    assert served["data"]["runs"] == 2


class FakeTransport:
    """Public endpoints only; a broken coin must not stop the run."""

    def __init__(self):
        self.calls = []

    def get(self, url, *, params, timeout):
        self.calls.append(params.get("symbol", url))
        if url.endswith("/api/pairs"):
            return HttpResponse(200, {}, json.dumps([row("btc"), row("up"), row("bad")]).encode())
        if params["symbol"] == "BADIDR":
            return HttpResponse(500, {}, b"oops")
        bars = series(0.01)[:-1]
        body = [{"Time": int(b.open_time.timestamp()), "Open": float(b.close),
                 "High": float(b.high), "Low": float(b.low), "Close": float(b.close),
                 "Volume": str(b.base_volume)} for b in bars]
        return HttpResponse(200, {}, json.dumps(body).encode())


def test_a_run_stores_raw_bytes_and_writes_one_report(tmp_path):
    transport = FakeTransport()
    path = run_once(tmp_path, transport=transport, clock=lambda: AS_OF, pause_seconds=0)
    report = json.loads(path.read_text(encoding="utf-8"))
    assert transport.calls[1:] == ["BTCIDR", "UPIDR", "BADIDR"]
    assert report["universe"]["fetch_failed"] == 1
    assert [p["pair"] for p in report["prospects"]] == ["up_idr"]
    assert any((tmp_path / "scout" / "wire" / "pairs").iterdir())
    assert "not a buy signal" in report["notice"]
