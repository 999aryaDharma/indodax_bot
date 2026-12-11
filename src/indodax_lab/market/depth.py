"""Public Indodax order book (`/api/depth/{symbol}`) as the J6-7 liquidity gate's book.

No credentials. A malformed or empty side, or a crossed book (best bid >= best ask), is refused
(never read as zero liquidity or a price); the venue sends no book timestamp, so the gate ages
the book from the local receive time.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from datetime import UTC, datetime
from decimal import Decimal, InvalidOperation
from typing import Any

from indodax_lab.risk.liquidity_gate import BookLevel, OrderBookSnapshot

DEPTH_URL = "https://indodax.com/api/depth/{symbol}"


def _levels(raw: Any, side: str) -> list[BookLevel]:
    if not isinstance(raw, list) or not raw:
        raise ValueError(f"DEPTH_SIDE_EMPTY:{side}")
    levels = []
    for item in raw:
        try:
            price, qty = (Decimal(str(value)) for value in item)
            levels.append(BookLevel(price=price, qty=qty))
        except (TypeError, ValueError, InvalidOperation) as exc:
            raise ValueError(f"DEPTH_LEVEL_INVALID:{side}") from exc
    return levels


def parse_depth(
    pair: str, payload: Mapping[str, Any], *, received_at: datetime
) -> OrderBookSnapshot:
    bids = sorted(_levels(payload.get("buy"), "buy"), key=lambda level: level.price, reverse=True)
    asks = sorted(_levels(payload.get("sell"), "sell"), key=lambda level: level.price)
    if bids[0].price >= asks[0].price:
        raise ValueError(f"DEPTH_CROSSED:{bids[0].price}>={asks[0].price}")
    return OrderBookSnapshot(
        pair=pair, asks=tuple(asks), bids=tuple(bids), venue_ts=None, received_at=received_at
    )


def public_depth_fetcher(
    *,
    session: Any = None,
    timeout: float = 10.0,
    clock: Callable[[], datetime] = lambda: datetime.now(UTC),
) -> Callable[[str], OrderBookSnapshot]:
    if session is None:
        import requests

        session = requests.Session()

    def fetch(pair: str) -> OrderBookSnapshot:
        response = session.get(DEPTH_URL.format(symbol=pair.replace("_", "")), timeout=timeout)
        if response.status_code != 200:
            raise ValueError(f"DEPTH_HTTP_{response.status_code}")
        return parse_depth(pair, response.json(), received_at=clock())

    return fetch
