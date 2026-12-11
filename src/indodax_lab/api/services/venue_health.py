"""Observed Indodax request health: counts, latency and error kinds this process saw.

Nothing here is measured by probing the venue. The recorder wraps the read-only client and notes
each call it makes, so an idle process reports "no observations" rather than a healthy zero. Error
messages are never kept (they may echo request details); only the exception type is.
"""

from __future__ import annotations

import threading
import time
from collections import deque
from collections.abc import Callable
from datetime import UTC, datetime
from decimal import Decimal
from typing import Any

DEFAULT_WINDOW_SECONDS = 15 * 60
DEFAULT_MAX_SAMPLES = 500
READ_METHODS = (
    "get_account_snapshot",
    "get_open_orders",
    "get_trade_fills",
    "get_order",
    "get_order_by_client_order_id",
)


class VenueHealthRecorder:
    def __init__(
        self,
        *,
        window_seconds: float = DEFAULT_WINDOW_SECONDS,
        max_samples: int = DEFAULT_MAX_SAMPLES,
        now: Callable[[], datetime] = lambda: datetime.now(UTC),
        monotonic: Callable[[], float] = time.monotonic,
    ) -> None:
        self._window = window_seconds
        self._now = now
        self._monotonic = monotonic
        self._samples: deque[tuple[float, datetime, str, bool, float, str | None]] = deque(
            maxlen=max_samples
        )
        self._lock = threading.Lock()

    def record(self, method: str, ok: bool, latency_ms: float, error_kind: str | None) -> None:
        with self._lock:
            self._samples.append(
                (self._monotonic(), self._now(), method, ok, latency_ms, error_kind)
            )

    def _live(self) -> list[tuple[float, datetime, str, bool, float, str | None]]:
        cutoff = self._monotonic() - self._window
        return [sample for sample in self._samples if sample[0] >= cutoff]

    def summary(self) -> dict[str, Any]:
        with self._lock:
            samples = self._live()
        total = len(samples)
        errors = [s for s in samples if not s[3]]
        successes = [s for s in samples if s[3]]
        latencies = sorted(s[4] for s in samples)

        def percentile(q: float) -> float | None:
            if not latencies:
                return None
            index = min(len(latencies) - 1, max(0, round(q * (len(latencies) - 1))))
            return latencies[index]

        by_method: dict[str, dict[str, Any]] = {}
        for _, at, method, ok, _latency, _kind in samples:
            row = by_method.setdefault(
                method, {"method": method, "count": 0, "errors": 0, "last_at": at}
            )
            row["count"] += 1
            row["errors"] += 0 if ok else 1
            row["last_at"] = max(row["last_at"], at)
        return {
            "window_seconds": int(self._window),
            "requests_total": total,
            "errors_total": len(errors),
            "error_rate": (Decimal(len(errors)) / Decimal(total)) if total else None,
            "latency_p50_ms": percentile(0.5),
            "latency_p95_ms": percentile(0.95),
            "last_success_at": max((s[1] for s in successes), default=None),
            "last_error_at": max((s[1] for s in errors), default=None),
            "last_error_kind": errors[-1][5] if errors else None,
            "by_method": sorted(by_method.values(), key=lambda row: row["method"]),
        }


class InstrumentedVenueClient:
    """Read-only passthrough that records every call. Trading methods are not reachable."""

    def __init__(
        self,
        inner: Any,
        recorder: VenueHealthRecorder,
        *,
        timer: Callable[[], float] = time.perf_counter,
    ) -> None:
        self._inner = inner
        self._recorder = recorder
        self._timer = timer

    def _call(self, method: str, *args: Any, **kwargs: Any) -> Any:
        started = self._timer()
        try:
            result = getattr(self._inner, method)(*args, **kwargs)
        except Exception as exc:
            elapsed = (self._timer() - started) * 1000
            self._recorder.record(method, False, elapsed, type(exc).__name__)
            raise
        self._recorder.record(method, True, (self._timer() - started) * 1000, None)
        return result

    def get_account_snapshot(self) -> Any:
        return self._call("get_account_snapshot")

    def get_open_orders(self, pair: str) -> Any:
        return self._call("get_open_orders", pair)

    def get_trade_fills(self, pair: str, **kwargs: Any) -> Any:
        return self._call("get_trade_fills", pair, **kwargs)

    def get_order(self, pair: str, order_id: str) -> Any:
        return self._call("get_order", pair, order_id)

    def get_order_by_client_order_id(self, pair: str, client_order_id: str) -> Any:
        return self._call("get_order_by_client_order_id", pair, client_order_id)
