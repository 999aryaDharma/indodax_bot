"""Shared closed-bar journal: one feed owner writes, any number of consumers read (ADR-008).

One process (``cli.market_runtime``) polls the public venue once per pair and appends every new
closed bar to ``<root>/<interval>/<pair>.jsonl``. Shadow tournaments, Portfolio Shadow and other
Research consumers read the journal through ``fetcher`` instead of calling the venue themselves,
each from its own durable cursor (``FeedStateStore``), so a slow or restarted consumer replays
from the journal and never costs another exchange request.

Rules: closed bars only, strictly increasing close time per file, appended with fsync. A bar that
reappears with different OHLCV is never rewritten; the first version stays and the conflict is
recorded in ``<root>/conflicts.jsonl``. A torn final line (crash mid-write) is invisible to
readers and truncated by the next writer. Production Main keeps its own feed: Research market
state is never Production truth.
"""

from __future__ import annotations

import json
import os
from collections.abc import Callable, Iterable, Sequence
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path

from indodax_lab.contracts.market import CandleRecord

_OHLCV = ("open", "high", "low", "close", "base_volume", "quote_volume")
_TIMES = ("open_time", "close_time", "available_at", "ingested_at")


def _load(line: bytes) -> CandleRecord:
    # the contract refuses Decimal-as-text on construction, so restore the types JSON flattened
    raw = json.loads(line)
    for name in _OHLCV:
        if raw[name] is not None:
            raw[name] = Decimal(raw[name])
    for name in _TIMES:
        raw[name] = datetime.fromisoformat(raw[name])
    return CandleRecord.model_validate(raw)


def _pair(candle: CandleRecord) -> str:
    return candle.pair.pair if hasattr(candle.pair, "pair") else str(candle.pair)


class BarJournal:
    def __init__(self, root: Path | str) -> None:
        self.root = Path(root)
        # per file: (bytes consumed, records in close-time order); readers only parse the new tail
        self._cache: dict[Path, tuple[int, list[CandleRecord]]] = {}

    def path(self, pair: str, interval: str) -> Path:
        return self.root / interval / f"{pair}.jsonl"

    def records(self, pair: str, interval: str) -> list[CandleRecord]:
        path = self.path(pair, interval)
        offset, records = self._cache.get(path, (0, []))
        if not path.exists():
            return []
        with path.open("rb") as handle:
            handle.seek(offset)
            tail = handle.read()
        complete = tail[: tail.rfind(b"\n") + 1]  # a torn last line is not visible yet
        if complete:
            records = records + [
                _load(line) for line in complete.splitlines() if line
            ]
            self._cache[path] = (offset + len(complete), records)
        return records

    def last_close(self, pair: str, interval: str) -> datetime | None:
        records = self.records(pair, interval)
        return records[-1].close_time if records else None

    def read(
        self, pair: str, interval: str, start: datetime, end: datetime
    ) -> list[CandleRecord]:
        return [r for r in self.records(pair, interval) if start < r.close_time <= end]

    def fetcher(self, interval: str) -> Callable[[str, datetime, datetime], Sequence[CandleRecord]]:
        """A ``FetchCandles`` that reads the journal instead of the venue."""
        return lambda pair, start, end: self.read(pair, interval, start, end)

    def append(self, candles: Iterable[CandleRecord]) -> int:
        """Append new closed bars; returns how many were written. Single writer only."""
        written = 0
        for candle in sorted(candles, key=lambda c: c.close_time):
            if not candle.is_closed:
                continue
            pair, interval = _pair(candle), candle.interval
            records = self.records(pair, interval)
            if records and candle.close_time <= records[-1].close_time:
                # a hole behind the head is never back-filled into a published journal
                existing = next(
                    (r for r in reversed(records) if r.close_time == candle.close_time), None
                )
                if existing and any(getattr(existing, f) != getattr(candle, f) for f in _OHLCV):
                    self._conflict(existing, candle)
                continue
            self._write_line(self.path(pair, interval), candle.model_dump_json())
            written += 1
        return written

    def _write_line(self, path: Path, line: str) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("ab") as handle:
            size = handle.tell()
            if size:
                with path.open("rb") as check:
                    check.seek(size - 1)
                    torn = check.read(1) != b"\n"
                if torn:  # a line half written by a crashed writer
                    handle.truncate(path.read_bytes().rfind(b"\n") + 1)
            handle.write(line.encode("utf-8") + b"\n")
            handle.flush()
            os.fsync(handle.fileno())

    def _conflict(self, kept: CandleRecord, seen: CandleRecord) -> None:
        record = {
            "recorded_at": datetime.now(UTC).isoformat(),
            "pair": _pair(kept),
            "interval": kept.interval,
            "close_time": kept.close_time.isoformat(),
            "kept": {f: str(getattr(kept, f)) for f in _OHLCV},
            "seen": {f: str(getattr(seen, f)) for f in _OHLCV},
        }
        self._write_line(self.root / "conflicts.jsonl", json.dumps(record, sort_keys=True))
