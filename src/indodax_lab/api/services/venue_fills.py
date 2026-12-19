"""Read-only fills reader over a venue client that only knows history calls."""

from __future__ import annotations

import hashlib
from collections.abc import Callable, Collection
from datetime import UTC, datetime, timedelta
from typing import Any

from indodax_lab.api.contracts.production import FillsView, ResourceEvidence

QUOTE_CURRENCIES = frozenset({"idr", "usd", "usdt"})
FILL_SOURCE = "production.fill_history"
# Indodax rejects trade-history windows over 7 days; stay just inside the limit.
MAX_FILL_WINDOW = timedelta(days=7) - timedelta(minutes=1)


class VenueFillsReader:
    """Real fills (last ~7 days) of held assets and `pairs`, cached briefly for API rate limits.

    `pairs` are the ones the bot trades: a sold position holds nothing, its fills still matter.
    """

    def __init__(
        self,
        client: Any,
        *,
        now: Callable[[], datetime] = lambda: datetime.now(UTC),
        ttl_seconds: float = 20.0,
        lookback: timedelta = MAX_FILL_WINDOW,
        per_pair_limit: int = 100,
        max_rows: int = 200,
        pairs: Collection[str] = (),
    ) -> None:
        self._pairs = frozenset(pairs)
        self._client = client
        self._now = now
        self._ttl = ttl_seconds
        self._lookback = lookback
        self._limit = per_pair_limit
        self._max_rows = max_rows
        self._cached: FillsView | None = None
        self._fetched_at: datetime | None = None

    def __call__(self) -> FillsView:
        current = self._now()
        if (
            self._cached is not None
            and self._fetched_at is not None
            and (current - self._fetched_at).total_seconds() < self._ttl
        ):
            return self._cached
        view = self._fetch(current)
        self._cached, self._fetched_at = view, current
        return view

    def _fill_pairs(self) -> list[str]:
        snapshot = self._client.get_account_snapshot()
        held = {
            f"{currency.lower()}_idr"
            for currency, balance in snapshot.balances.items()
            if currency.lower() not in QUOTE_CURRENCIES and balance.available + balance.hold > 0
        }
        return sorted(held | self._pairs)

    def _fetch(self, current: datetime) -> FillsView:
        pairs = self._fill_pairs()
        start_ms = int((current - self._lookback).timestamp() * 1000)
        end_ms = int(current.timestamp() * 1000)
        rows: list[tuple[datetime, dict[str, object]]] = []
        failed: list[str] = []
        for pair in pairs:
            try:
                fills = self._client.get_trade_fills(
                    pair, start_time_ms=start_ms, end_time_ms=end_ms, limit=self._limit
                )
            except Exception:
                failed.append(pair)
                continue
            for fill in fills:
                rows.append(
                    (
                        fill.timestamp,
                        {
                            "fill_id": fill.fill_id,
                            "order_id": fill.order_id,
                            "pair": fill.pair,
                            "side": getattr(fill.side, "value", str(fill.side)),
                            "price": str(fill.price),
                            "qty": str(fill.qty),
                            "fee": str(fill.commission),
                            "fee_currency": fill.commission_asset,
                            "filled_at": fill.timestamp.astimezone(UTC).isoformat(),
                        },
                    )
                )
        rows.sort(key=lambda item: item[0], reverse=True)
        data = tuple(row for _, row in rows[: self._max_rows])
        revision = hashlib.sha256(
            "|".join(str(row["fill_id"]) for row in data).encode()
        ).hexdigest()[:16]
        if pairs and len(failed) == len(pairs):
            status, reason = "UNAVAILABLE", f"FILLS_UNAVAILABLE_FOR:{','.join(failed)}"
        elif failed:
            status, reason = "PARTIAL", f"FILLS_UNAVAILABLE_FOR:{','.join(failed)}"
        else:
            status, reason = "AVAILABLE", None
        return FillsView(
            evidence=ResourceEvidence(
                status=status,
                source=FILL_SOURCE,
                source_revision=revision,
                as_of=current,
                source_updated_at=current,
                freshness="FRESH",
                reason=reason,
            ),
            data=data,
        )
