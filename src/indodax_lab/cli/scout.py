"""Scout service: public Indodax pairs and daily candles -> one watchlist report per run.

Credential-free and Research only: it reads public endpoints, stores every response's bytes before
parsing (scout/wire), and writes immutable reports (scout/reports) that the console reads. It never
creates an order, a candidate or an agent.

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
LOOKBACK = timedelta(days=130)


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


def wanted(row: dict[str, Any]) -> bool:
    coin = str(row.get("traded_currency", "")).lower()
    if row.get("ticker_id") == "btc_idr":
        return True  # the benchmark for "stronger than BTC"
    return (row.get("base_currency") == "idr" and coin not in MAJORS and coin not in PEGGED
            and not row.get("is_maintenance") and not row.get("is_market_suspended"))


def run_once(
    root: Path, *, transport: Any = None, clock: Callable[[], datetime] = lambda: datetime.now(UTC),
    pause_seconds: float = 0.3,
) -> Path:
    transport = transport or UrllibTransport()
    scout_root = Path(root) / "scout"
    now = clock()
    pairs = fetch_pairs(transport, scout_root / "wire", now)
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
    report = scout(pairs, bars, now)
    report["universe"]["fetch_failed"] = failed
    report["notice"] = (
        "Watchlist, not a buy signal. Ranks altcoins by closed daily bars (momentum, volume, trend,"
        " liquidity). Market cap is not measured: no cap source is approved yet."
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
