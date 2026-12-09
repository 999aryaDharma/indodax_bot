"""Fetch the market context factors of configs/factors/market_v1.yaml and ingest them.

Every response body is saved before it is parsed (<data-root>/wire-factors/<source>/), then the
rows go through the point-in-time FactorStore (immutable, content-addressed partitions). A rerun
with the same content writes nothing new. Keyless public endpoints only; no credentials anywhere.

    python scripts/fetch_market_factors.py --data-root lab-data-fetch2
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import io
import json
import sys
import time
import urllib.parse
import urllib.request
from collections import defaultdict
from datetime import UTC, datetime, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))

from indodax_lab.features.external_factors import FactorStore, load_factor_registry  # noqa: E402

REGISTRY = ROOT / "configs/factors/market_v1.yaml"
SYMBOLS = {"btc": "BTCUSDT", "eth": "ETHUSDT", "sol": "SOLUSDT"}
DAY_MS = 86_400_000


class Fetcher:
    def __init__(self, wire_root: Path) -> None:
        self.wire_root = wire_root

    def get(self, source: str, url: str, params: dict) -> object:
        full = f"{url}?{urllib.parse.urlencode(params)}"
        request = urllib.request.Request(full, headers={"User-Agent": "research-client"})
        for attempt in range(3):
            try:
                body = urllib.request.urlopen(request, timeout=30).read()
                break
            except OSError:
                if attempt == 2:
                    raise
                time.sleep(5 * (attempt + 1))
        digest = hashlib.sha256(body).hexdigest()
        target = self.wire_root / source / f"{digest}.json"
        target.parent.mkdir(parents=True, exist_ok=True)
        if not target.exists():
            target.write_bytes(body)
        (target.parent / "requests.jsonl").open("a", encoding="utf-8").write(
            json.dumps({"url": full, "sha256": digest, "received_at": datetime.now(UTC).isoformat()}) + "\n"
        )
        time.sleep(0.3)
        return json.loads(body)


def iso(ms: int) -> str:
    return datetime.fromtimestamp(ms / 1000, UTC).isoformat()


def global_closes(f: Fetcher, until_ms: int) -> list[dict]:
    rows = []
    for asset, symbol in SYMBOLS.items():
        start = 0
        while True:
            page = f.get("binance-klines", "https://api.binance.com/api/v3/klines",
                         {"symbol": symbol, "interval": "1d", "startTime": start, "limit": 1000})
            for k in page:
                close_ms = int(k[0]) + DAY_MS
                if close_ms <= until_ms:  # closed days only
                    rows.append({"factor_id": "global_close_usdt", "asset": asset,
                                 "observed_at": iso(close_ms), "value": k[4]})
            if len(page) < 1000:
                break
            start = int(page[-1][0]) + DAY_MS
    return rows


def funding(f: Fetcher, until_ms: int) -> list[dict]:
    rows = []
    for asset, symbol in SYMBOLS.items():
        by_day: dict[int, list[float]] = defaultdict(list)
        start = 1_567_296_000_000  # 2019-09-01, before the first perpetual; 0 means "latest" here
        while True:
            page = f.get("binance-funding", "https://fapi.binance.com/fapi/v1/fundingRate",
                         {"symbol": symbol, "startTime": start, "limit": 1000})
            for item in page:
                by_day[int(item["fundingTime"]) // DAY_MS].append(float(item["fundingRate"]))
            if len(page) < 1000:
                break
            start = int(page[-1]["fundingTime"]) + 1
        for day, values in sorted(by_day.items()):
            close_ms = (day + 1) * DAY_MS
            if close_ms <= until_ms and len(values) >= 3:  # a day with a missing funding is unknown
                rows.append({"factor_id": "funding_rate_daily", "asset": asset,
                             "observed_at": iso(close_ms), "value": f"{sum(values) / len(values):.10f}"})
    return rows


def fear_greed(f: Fetcher, until_ms: int) -> list[dict]:
    data = f.get("alternative-fng", "https://api.alternative.me/fng/", {"limit": 0, "format": "json"})
    return [{"factor_id": "fear_greed_index", "asset": "crypto", "observed_at": iso(int(d["timestamp"]) * 1000),
             "value": d["value"]} for d in data["data"] if int(d["timestamp"]) * 1000 <= until_ms]


def usd_idr(f: Fetcher, until: datetime) -> list[dict]:
    rows, year = [], 2017
    while year <= until.year:
        data = f.get("frankfurter", f"https://api.frankfurter.app/{year}-01-01..{year}-12-31",
                     {"from": "USD", "to": "IDR"})
        for day, rate in data["rates"].items():
            observed = datetime.fromisoformat(day).replace(hour=14, minute=15, tzinfo=UTC)
            if observed.year == year and observed + timedelta(hours=2) <= until:
                rows.append({"factor_id": "usd_idr", "asset": "usd", "observed_at": observed.isoformat(),
                             "value": str(rate["IDR"])})
        year += 1
    return rows


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--data-root", type=Path, required=True)
    args = parser.parse_args()
    now = datetime.now(UTC)
    until_ms = int(now.timestamp() * 1000)
    fetcher = Fetcher(args.data_root / "wire-factors")
    registry, _ = load_factor_registry(REGISTRY)
    store = FactorStore(args.data_root / "factors", {x.factor_id: x for x in registry.factors})
    for name, rows in (
        ("global_close_usdt", lambda: global_closes(fetcher, until_ms)),
        ("funding_rate_daily", lambda: funding(fetcher, until_ms)),
        ("fear_greed_index", lambda: fear_greed(fetcher, until_ms)),
        ("usd_idr", lambda: usd_idr(fetcher, now)),
    ):
        out = io.StringIO()
        writer = csv.DictWriter(out, fieldnames=["factor_id", "asset", "observed_at", "value"])
        writer.writeheader()
        got = rows()
        writer.writerows(got)
        written = store.ingest_csv(out.getvalue())
        print(f"{name}: {len(got)} rows, new partitions {len(written)}, {store.coverage(name)}", flush=True)


if __name__ == "__main__":
    main()
