"""Scout service: Indodax pairs and daily candles + CoinGecko market caps -> one report per run.

Credential-free and Research only: it reads public endpoints (Indodax; CoinGecko's keyless public
API, data attributed to CoinGecko), stores every response's bytes before parsing (scout/wire), and
writes immutable reports (scout/reports) that the console reads. It never creates an order, a
candidate or an agent. If CoinGecko cannot be read the run fails and the last report stays.

    python -m indodax_lab.cli.scout --research-root <root> run --once
"""

from __future__ import annotations

import argparse
import json
import time
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from indodax_lab.cli.backfill_candles import UrllibTransport
from indodax_lab.data.indodax_candles import IndodaxCandleClient
from indodax_lab.data.wire_store import WireStore
from indodax_lab.universe.scout import MAJORS, PEGGED, DailyBar, scout, write_report

PAIRS_ENDPOINT = "https://indodax.com/api/pairs"
COINGECKO = "https://api.coingecko.com/api/v3"
LOOKBACK = timedelta(days=130)
COINGECKO_PAUSE_SECONDS = 6.0  # the keyless API allows a handful of calls a minute


def fetch_pairs(transport: Any, wire_root: Path, now: datetime) -> list[dict[str, Any]]:
    response = transport.get(PAIRS_ENDPOINT, params={}, timeout=30)
    folder = wire_root / "pairs"
    folder.mkdir(parents=True, exist_ok=True)
    # Bytes first, then parsing (the same rule as every market-data adapter).
    (folder / f"{now.strftime('%Y%m%dT%H%M%SZ')}.json").write_bytes(response.body)
    if not 200 <= response.status_code < 300:
        raise RuntimeError(f"PAIRS_HTTP_{response.status_code}")
    rows = json.loads(response.body)
    if not isinstance(rows, list):
        raise RuntimeError("PAIRS_PAYLOAD_INVALID")
    return [row for row in rows if isinstance(row, dict) and row.get("ticker_id")]


def _coingecko(transport: Any, wire: Path, name: str, path: str, params: dict[str, Any],
               pause: float) -> Any:
    """One CoinGecko call: bytes saved first; one retry after a rate limit, then fail the run."""
    for attempt in range(2):
        time.sleep(pause)
        response = transport.get(f"{COINGECKO}{path}", params=params, timeout=30)
        wire.mkdir(parents=True, exist_ok=True)
        (wire / f"{name}-{attempt}.json").write_bytes(response.body)
        if response.status_code == 429 and attempt == 0:
            time.sleep(60 if pause else 0)
            continue
        if not 200 <= response.status_code < 300:
            raise RuntimeError(f"COINGECKO_HTTP_{response.status_code}:{path}")
        return json.loads(response.body)
    raise RuntimeError(f"COINGECKO_RATE_LIMITED:{path}")


def fetch_market(transport: Any, wire_root: Path, now: datetime, pairs: list[dict[str, Any]],
                 pause: float) -> dict[str, dict[str, Any]]:
    """Market data by Indodax pair, using the CoinGecko id Indodax itself publishes per pair."""
    wire = wire_root / "coingecko" / now.strftime("%Y%m%dT%H%M%SZ")
    coin_of = {row["ticker_id"]: str(row["coingecko_id"]) for row in pairs
               if wanted(row) and row.get("coingecko_id")}
    ids = sorted(set(coin_of.values()))
    rows: dict[str, dict[str, Any]] = {}
    for start in range(0, len(ids), 250):
        chunk = ids[start:start + 250]
        for row in _coingecko(transport, wire, f"markets-{start // 250}", "/coins/markets",
                              {"vs_currency": "usd", "ids": ",".join(chunk), "per_page": 250},
                              pause):
            rows[row["id"]] = row
    out = {}
    for pair, coin in coin_of.items():
        row = rows.get(coin)
        if row and row.get("market_cap"):
            out[pair] = {"coin_id": coin, "market_cap_usd": row["market_cap"],
                         "fdv_usd": row.get("fully_diluted_valuation"),
                         "volume_24h_usd": row.get("total_volume"),
                         "ath_change_pct": row.get("ath_change_percentage"),
                         "market_cap_rank": row.get("market_cap_rank")}
    return out


def wanted(row: dict[str, Any]) -> bool:
    coin = str(row.get("traded_currency", "")).lower()
    if row.get("ticker_id") == "btc_idr":
        return True  # the benchmark for "stronger than BTC"
    return (row.get("base_currency") == "idr" and coin not in MAJORS and coin not in PEGGED
            and not row.get("is_maintenance") and not row.get("is_market_suspended"))


def run_once(
    root: Path, *, transport: Any = None, clock: Callable[[], datetime] = lambda: datetime.now(UTC),
    pause_seconds: float = 0.3, coingecko_pause_seconds: float = COINGECKO_PAUSE_SECONDS,
) -> Path:
    transport = transport or UrllibTransport()
    scout_root = Path(root) / "scout"
    now = clock()
    pairs = fetch_pairs(transport, scout_root / "wire", now)
    market = fetch_market(transport, scout_root / "wire", now, pairs, coingecko_pause_seconds)
    client = IndodaxCandleClient(transport=transport, wire_store=WireStore(scout_root / "wire"))
    bars: dict[str, list[DailyBar]] = {}
    failed = 0
    for row in filter(wanted, pairs):
        try:
            fetched = client.fetch_window(
                pair=row["ticker_id"], interval="1d", start=now - LOOKBACK, end=now,
                received_at=clock(), venue_symbol=str(row["symbol"]),
            )
            bars[row["ticker_id"]] = [
                DailyBar(c.open_time, c.high, c.low, c.close, c.base_volume)
                for c in fetched.batch.records if c.is_closed
            ]
        except Exception:  # one coin's failure is counted, never fatal to the watchlist
            failed += 1
        time.sleep(pause_seconds)
    report = scout(pairs, bars, now, market)
    report["universe"]["fetch_failed"] = failed
    report["sources"] = {"market": "CoinGecko public API (coingecko.com)", "bars": "Indodax"}
    report["notice"] = (
        "Watchlist, not a buy signal. Ranks Indodax small caps (< USD 1 bn) by size, momentum,"
        " float, volume/market cap and trend; picks are scored forward against BTC."
    )
    return write_report(scout_root, report)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--research-root", type=Path, required=True)
    sub = parser.add_subparsers(dest="command", required=True)
    run = sub.add_parser("run", help="scan now, then every --every-hours (or once)")
    run.add_argument("--once", action="store_true")
    run.add_argument("--every-hours", type=float, default=24.0)
    args = parser.parse_args(argv)
    while True:
        started = time.perf_counter()
        ok = True
        try:
            print(f"scout report: {run_once(args.research_root)}", flush=True)
        except Exception as error:  # the next cycle retries; a failed run writes no report
            ok = False
            print(f"scout run failed: {type(error).__name__}: {error}", flush=True)
        if args.once:
            return 0 if ok else 1
        time.sleep(max(60.0, args.every_hours * 3600 - (time.perf_counter() - started)))


if __name__ == "__main__":
    raise SystemExit(main())
