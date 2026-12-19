"""Read-only valuation and history built from observations, never from invented numbers.

Nothing here owns financial truth. Balances still come from the venue account authority; this
module only values them at public mark prices and remembers what was observed, so the console can
draw an equity series and limit utilization with an honest "observed since" label.
"""

from __future__ import annotations

import json
import sqlite3
import threading
import urllib.request
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Protocol

TICKER_URL = "https://indodax.com/api/ticker_all"
_CENT = Decimal("0.01")


class MarksUnavailable(RuntimeError):
    """No usable mark prices were obtained."""


@dataclass(frozen=True)
class MarkSnapshot:
    prices: Mapping[str, Decimal]  # pair (btc_idr) -> last traded price
    as_of: datetime
    source: str


class MarkPriceSource(Protocol):
    def get_marks(self) -> MarkSnapshot: ...


def _fetch_json(url: str, timeout: float) -> object:
    request = urllib.request.Request(url, headers={"User-Agent": "indodax-console/1"})
    with urllib.request.urlopen(request, timeout=timeout) as response:  # noqa: S310 - fixed https URL
        return json.loads(response.read().decode("utf-8"))


class PublicTickerMarks:
    """Last prices from Indodax's public ticker. Cached briefly; no credentials involved."""

    source = "indodax.public.ticker_all"

    def __init__(
        self,
        *,
        fetch: Callable[[str, float], object] = _fetch_json,
        ttl: timedelta = timedelta(seconds=15),
        timeout: float = 5.0,
        clock: Callable[[], datetime] | None = None,
    ) -> None:
        self._fetch = fetch
        self._ttl = ttl
        self._timeout = timeout
        self._clock = clock or (lambda: datetime.now(UTC))
        self._lock = threading.Lock()
        self._cached: MarkSnapshot | None = None

    def get_marks(self) -> MarkSnapshot:
        with self._lock:
            now = self._clock()
            if self._cached is not None and now - self._cached.as_of < self._ttl:
                return self._cached
            try:
                payload = self._fetch(TICKER_URL, self._timeout)
                tickers = payload["tickers"]  # type: ignore[index]
                prices: dict[str, Decimal] = {}
                for pair, row in tickers.items():
                    try:
                        last = Decimal(str(row["last"]))
                    except (KeyError, InvalidOperation, TypeError):
                        continue
                    if last.is_finite() and last > 0:
                        prices[str(pair).lower()] = last
            except Exception as exc:
                raise MarksUnavailable(type(exc).__name__) from exc
            if not prices:
                raise MarksUnavailable("EMPTY_TICKER")
            self._cached = MarkSnapshot(prices=prices, as_of=now, source=self.source)
            return self._cached


@dataclass(frozen=True)
class AssetValue:
    currency: str
    total: Decimal
    mark_price: Decimal | None
    value: Decimal | None  # in the quote currency


@dataclass(frozen=True)
class Valuation:
    quote_currency: str
    cash: Decimal  # quote total (available + hold)
    assets: tuple[AssetValue, ...]
    equity: Decimal | None  # None while any held asset has no mark
    exposure: Decimal | None  # value of non-quote assets
    unpriced: tuple[str, ...]
    marks_as_of: datetime | None


def value_portfolio(
    totals: Mapping[str, Decimal], marks: MarkSnapshot | None, quote: str = "idr"
) -> Valuation:
    quote = quote.lower()
    cash = totals.get(quote, Decimal("0"))
    assets: list[AssetValue] = []
    unpriced: list[str] = []
    exposure = Decimal("0")
    for currency, total in sorted(totals.items()):
        if currency == quote or total <= 0:
            continue
        mark = marks.prices.get(f"{currency}_{quote}") if marks else None
        if mark is None:
            unpriced.append(currency)
            assets.append(AssetValue(currency, total, None, None))
            continue
        value = total * mark
        exposure += value
        assets.append(AssetValue(currency, total, mark, value))
    complete = not unpriced and (marks is not None or not assets)
    return Valuation(
        quote_currency=quote,
        cash=cash,
        assets=tuple(assets),
        equity=cash + exposure if complete else None,
        exposure=exposure if complete else None,
        unpriced=tuple(unpriced),
        marks_as_of=marks.as_of if marks else None,
    )


@dataclass(frozen=True)
class EquityPoint:
    at: datetime
    equity: Decimal
    cash: Decimal
    exposure: Decimal


class EquityHistoryStore:
    """Append-only observed equity. Lives outside the Production state root."""

    def __init__(self, path: Path, *, min_interval: timedelta = timedelta(seconds=60)) -> None:
        self.path = Path(path)
        self.min_interval = min_interval
        self._lock = threading.Lock()
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self._connect() as conn:
            conn.execute(
                "CREATE TABLE IF NOT EXISTS equity_points ("
                "at_utc TEXT PRIMARY KEY, equity TEXT NOT NULL, cash TEXT NOT NULL,"
                " exposure TEXT NOT NULL)"
            )

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.path, timeout=5.0)
        conn.row_factory = sqlite3.Row
        return conn

    def record(self, point: EquityPoint) -> bool:
        """Store a point unless the previous one is newer than `min_interval`."""
        if point.at.tzinfo is None or point.at.utcoffset() != timedelta(0):
            raise ValueError("UTC_TIMEZONE_AWARE_REQUIRED:equity_point")
        with self._lock, self._connect() as conn:
            row = conn.execute("SELECT MAX(at_utc) AS last FROM equity_points").fetchone()
            if row["last"] is not None:
                last = datetime.fromisoformat(row["last"])
                if point.at - last < self.min_interval:
                    return False
            conn.execute(
                "INSERT OR REPLACE INTO equity_points VALUES (?, ?, ?, ?)",
                (
                    point.at.isoformat(),
                    str(point.equity.quantize(_CENT)),
                    str(point.cash.quantize(_CENT)),
                    str(point.exposure.quantize(_CENT)),
                ),
            )
        return True

    def series(self, since: datetime | None = None) -> list[EquityPoint]:
        with self._lock, self._connect() as conn:
            if since is None:
                rows = conn.execute("SELECT * FROM equity_points ORDER BY at_utc").fetchall()
            else:
                rows = conn.execute(
                    "SELECT * FROM equity_points WHERE at_utc >= ? ORDER BY at_utc",
                    (since.isoformat(),),
                ).fetchall()
        return [
            EquityPoint(
                at=datetime.fromisoformat(r["at_utc"]),
                equity=Decimal(r["equity"]),
                cash=Decimal(r["cash"]),
                exposure=Decimal(r["exposure"]),
            )
            for r in rows
        ]

    def last_before(self, moment: datetime) -> EquityPoint | None:
        with self._lock, self._connect() as conn:
            row = conn.execute(
                "SELECT * FROM equity_points WHERE at_utc < ? ORDER BY at_utc DESC LIMIT 1",
                (moment.isoformat(),),
            ).fetchone()
        if row is None:
            return None
        return EquityPoint(
            at=datetime.fromisoformat(row["at_utc"]),
            equity=Decimal(row["equity"]),
            cash=Decimal(row["cash"]),
            exposure=Decimal(row["exposure"]),
        )


@dataclass(frozen=True)
class EquityMetrics:
    current: Decimal
    current_at: datetime
    peak: Decimal
    peak_at: datetime
    drawdown: Decimal  # fraction of peak, 0..1
    day_open: Decimal
    day_open_basis: str  # "PREVIOUS_CLOSE" or "FIRST_OBSERVATION_TODAY"
    week_open: Decimal
    week_open_basis: str
    observed_since: datetime
    points: int


def _utc_day_start(moment: datetime) -> datetime:
    return moment.replace(hour=0, minute=0, second=0, microsecond=0)


def _iso_week_start(moment: datetime) -> datetime:
    return _utc_day_start(moment) - timedelta(days=moment.weekday())


def equity_metrics(store: EquityHistoryStore, now: datetime) -> EquityMetrics | None:
    """Peak, drawdown and period opens over everything observed so far; None with no points."""
    points = store.series()
    if not points:
        return None
    current = points[-1]
    peak = max(points, key=lambda p: p.equity)
    day_start = _utc_day_start(now)
    week_start = _iso_week_start(now)

    def opening(boundary: datetime) -> tuple[Decimal, str]:
        before = store.last_before(boundary)
        if before is not None:
            return before.equity, "PREVIOUS_CLOSE"
        first = next((p for p in points if p.at >= boundary), points[0])
        return first.equity, "FIRST_OBSERVATION"

    day_open, day_basis = opening(day_start)
    week_open, week_basis = opening(week_start)
    drawdown = (peak.equity - current.equity) / peak.equity if peak.equity > 0 else Decimal("0")
    return EquityMetrics(
        current=current.equity,
        current_at=current.at,
        peak=peak.equity,
        peak_at=peak.at,
        drawdown=max(drawdown, Decimal("0")),
        day_open=day_open,
        day_open_basis=day_basis,
        week_open=week_open,
        week_open_basis=week_basis,
        observed_since=points[0].at,
        points=len(points),
    )


def downsample(points: list[EquityPoint], limit: int = 240) -> list[EquityPoint]:
    """Evenly thin a series for charting while always keeping the first and last point."""
    if len(points) <= limit or limit < 2:
        return points
    step = (len(points) - 1) / (limit - 1)
    picked = [points[round(i * step)] for i in range(limit)]
    picked[-1] = points[-1]
    return picked
