"""Time-valid USDT -> IDR valuation (B5, R-10).

Cross-currency value is a versioned, as-of conversion kept separate from unit accounting:

- the rate is the close of the latest CLOSED ``usdt_idr`` bar whose ``available_at`` is not after
  the valuation time (no bar from the future, no backfill);
- a rate older than ``FX_MAX_AGE`` is stale and the value is UNAVAILABLE, never carried forward;
- unknown is never zero: a missing source, stale rate or unsupported currency yields
  ``UNAVAILABLE`` with a named reason;
- an aggregate is UNAVAILABLE as soon as one part is, so a partial sum is never reported as an
  IDR total.

Pure functions over bars the caller already holds; no network, no clocks, no credentials.
"""

from __future__ import annotations

from collections.abc import Iterable, Sequence
from datetime import datetime, timedelta
from decimal import Decimal
from typing import Literal

from pydantic import BaseModel, ConfigDict

from indodax_lab.backtest.events import MarketBar

FX_POLICY_ID = "fx-usdt-idr-asof"
FX_POLICY_VERSION = "1.0.0"
FX_PAIR = "usdt_idr"
#: A rate bar closed more than two hours before the valuation time is stale.
FX_MAX_AGE = timedelta(hours=2)


def _utc(ts: datetime, name: str) -> datetime:
    if ts.tzinfo is None or ts.utcoffset() != timedelta(0):
        raise ValueError(f"UTC_TIMEZONE_AWARE_REQUIRED:{name}")
    return ts


class FxValuation(BaseModel):
    """One conversion result; ``idr_value`` is None unless ``status`` is VALUED."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    status: Literal["VALUED", "UNAVAILABLE"]
    currency: str
    amount: Decimal
    at: datetime
    idr_value: Decimal | None = None
    rate: Decimal | None = None
    rate_bar_close: datetime | None = None
    reason: str | None = None
    policy_id: str = FX_POLICY_ID
    policy_version: str = FX_POLICY_VERSION


class FxRateSeries:
    """Closed ``usdt_idr`` bars with as-of lookup by availability."""

    def __init__(self, bars: Sequence[MarketBar]) -> None:
        self._bars = tuple(sorted(bars, key=lambda b: b.close_time))

    @classmethod
    def from_bars(cls, bars: Iterable[MarketBar]) -> FxRateSeries:
        kept = []
        for bar in bars:
            if bar.pair != FX_PAIR:
                raise ValueError(f"FX_SERIES_PAIR_MISMATCH:{bar.pair}")
            if bar.is_closed:
                kept.append(bar)
        return cls(kept)

    def __len__(self) -> int:
        return len(self._bars)

    def latest_available(self, at: datetime) -> MarketBar | None:
        """Latest closed bar already available at ``at`` (by close time among those)."""
        _utc(at, "at")
        ready = [b for b in self._bars if (b.available_at or b.close_time) <= at]
        return max(ready, key=lambda b: b.close_time) if ready else None

    def has_future_only(self, at: datetime) -> bool:
        return bool(self._bars) and self.latest_available(at) is None


def _unavailable(amount: Decimal, currency: str, at: datetime, reason: str) -> FxValuation:
    return FxValuation(
        status="UNAVAILABLE", currency=currency, amount=amount, at=at, reason=reason
    )


def value_in_idr(
    amount: Decimal, currency: str, at: datetime, series: FxRateSeries | None
) -> FxValuation:
    """Value ``amount`` of ``currency`` in IDR at time ``at`` (as-of, fail closed)."""
    _utc(at, "at")
    code = currency.strip().lower()
    if code == "idr":
        return FxValuation(
            status="VALUED", currency=code, amount=amount, at=at, idr_value=amount, rate=Decimal(1)
        )
    if code != "usdt":
        return _unavailable(amount, code, at, f"FX_CURRENCY_UNSUPPORTED:{code}")
    if series is None or not len(series):
        return _unavailable(amount, code, at, "FX_RATE_SOURCE_MISSING")
    bar = series.latest_available(at)
    if bar is None:
        return _unavailable(amount, code, at, "FX_RATE_NOT_YET_AVAILABLE")
    if at - bar.close_time > FX_MAX_AGE:
        return _unavailable(amount, code, at, "FX_RATE_STALE")
    rate = Decimal(bar.close)
    if rate <= 0:
        return _unavailable(amount, code, at, "FX_RATE_INVALID")
    return FxValuation(
        status="VALUED",
        currency=code,
        amount=amount,
        at=at,
        idr_value=amount * rate,
        rate=rate,
        rate_bar_close=bar.close_time,
    )


def valuation_rate_for(currency: str, at: datetime, series: FxRateSeries | None) -> Decimal | None:
    """Rate to pass as ``valuation_rate`` when recording an external cash flow (J6-3).

    ``None`` means no time-valid rate: the flow then stays UNKNOWN and blocks entry instead of
    being valued with a guess.
    """
    return value_in_idr(Decimal(1), currency, at, series).rate


class FxAggregate(BaseModel):
    """IDR total, or UNAVAILABLE when any part (or no part) is available."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    status: Literal["VALUED", "UNAVAILABLE"]
    idr_value: Decimal | None = None
    reason: str | None = None
    parts: int = 0
    policy_id: str = FX_POLICY_ID
    policy_version: str = FX_POLICY_VERSION


def aggregate_idr(parts: Sequence[FxValuation]) -> FxAggregate:
    """Sum valued parts; one UNAVAILABLE part makes the whole UNAVAILABLE (no partial total)."""
    if not parts:
        return FxAggregate(status="UNAVAILABLE", reason="FX_NO_PARTS")
    for part in parts:
        if part.status != "VALUED" or part.idr_value is None:
            return FxAggregate(
                status="UNAVAILABLE",
                reason=f"FX_PART_UNAVAILABLE:{part.reason}",
                parts=len(parts),
            )
    total = sum((p.idr_value for p in parts if p.idr_value is not None), Decimal(0))
    return FxAggregate(status="VALUED", idr_value=total, parts=len(parts))


__all__ = [
    "FX_MAX_AGE",
    "FX_PAIR",
    "FX_POLICY_ID",
    "FX_POLICY_VERSION",
    "FxAggregate",
    "FxRateSeries",
    "FxValuation",
    "aggregate_idr",
    "valuation_rate_for",
    "value_in_idr",
]
