"""Decode complete causal candles only from verified immutable dataset bytes."""

from __future__ import annotations

import json
from datetime import datetime, timedelta
from decimal import Decimal
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from indodax_lab.runtime.candidate import CanonicalMarketEvent

from indodax_lab.contracts.identity import ArtifactRef
from indodax_lab.contracts.market import CandleRecord
from indodax_lab.data.dataset_registry import DatasetQualityError, DatasetRegistry
from indodax_lab.data.indodax_candles import (
    INTERVAL_TO_SECONDS,
    SOURCE,
    ParsedCandle,
    _source_event_id,
)

_ROW_FIELDS = {
    "encoding",
    "event",
    "candle",
    "wire_metadata",
    "row_index",
    "open",
    "close",
    "o",
    "h",
    "l",
    "c",
    "v",
}
_DECIMALS = ("open", "high", "low", "close", "base_volume", "quote_volume")
_TIMES = ("open_time", "close_time", "available_at", "ingested_at")


def _object(pairs: list[tuple[str, object]]) -> dict[str, object]:
    result: dict[str, object] = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("duplicate JSON key")
        result[key] = value
    return result


def _constant(value: str) -> object:
    raise ValueError("nonfinite JSON constant")


def read_dataset_candles(registry: DatasetRegistry, ref: ArtifactRef) -> tuple[ParsedCandle, ...]:
    """Validate every byte, row and manifest boundary before returning any candles.

    Legacy rows remain immutable but lack the evidence required by this reader.
    Retained availability is ingestion availability, never inferred historical readiness.
    """
    payloads = registry.read_partitions(ref)
    try:
        manifest = registry.get(ref)
        if (
            manifest.schema_version != "v1"
            or manifest.venue != "indodax"
            or manifest.source_id != SOURCE
            or manifest.source_version != "v1"
            or manifest.missing_intervals
            or manifest.duplicate_count
            or manifest.timeframe not in INTERVAL_TO_SECONDS
        ):
            raise ValueError("incompatible manifest")
        step = timedelta(seconds=INTERVAL_TO_SECONDS[manifest.timeframe])
        items: list[ParsedCandle] = []
        events: set[str] = set()
        for partition, payload in zip(manifest.partition_refs, payloads, strict=True):
            rows = json.loads(payload, object_pairs_hook=_object, parse_constant=_constant)
            if not isinstance(rows, list) or not rows:
                raise ValueError("nonempty array required")
            for row in rows:
                if (
                    not isinstance(row, dict)
                    or set(row) != _ROW_FIELDS
                    or row["encoding"] != "selectable-candle-v2"
                ):
                    raise ValueError("complete v2 evidence required")
                event = row["event"]
                index = row["row_index"]
                metadata = row["wire_metadata"]
                raw = row["candle"]
                if (
                    not isinstance(event, str)
                    or not event.strip()
                    or event in events
                    or type(index) is not int
                    or index < 0
                    or not isinstance(metadata, dict)
                    or not isinstance(raw, dict)
                    or set(raw) != set(CandleRecord.model_fields)
                ):
                    raise ValueError("invalid candle evidence")
                values = dict(raw)
                for name in _DECIMALS:
                    value = values[name]
                    if name == "quote_volume" and value is None:
                        continue
                    if not isinstance(value, str):
                        raise ValueError("exact Decimal string required")
                    number = Decimal(value)
                    if not number.is_finite():
                        raise ValueError("finite Decimal required")
                    values[name] = number
                for name in _TIMES:
                    if not isinstance(values[name], str):
                        raise ValueError("UTC ISO timestamp required")
                    values[name] = datetime.fromisoformat(values[name])
                if type(values["is_closed"]) is not bool or not isinstance(
                    values["quality_flags"], list
                ):
                    raise ValueError("invalid quality evidence")
                candle = CandleRecord.model_validate(values)
                epoch = metadata.get("original_epoch")
                if (
                    type(epoch) is not int
                    or epoch != candle.open_time.timestamp()
                    or metadata.get("epoch_unit") != "seconds"
                    or event
                    != _source_event_id(
                        pair=candle.pair.pair,
                        venue_symbol=candle.venue_symbol,
                        interval=candle.interval,
                        open_epoch=epoch,
                    )
                ):
                    raise ValueError("source event identity disagreement")
                if (
                    candle.schema_version != "1.0.0"
                    or candle.source != manifest.source_id
                    or candle.pair.pair != manifest.pair
                    or candle.interval != manifest.timeframe
                    or not candle.is_closed
                    or candle.quality_status != "PASS"
                    or candle.quality_flags
                    or candle.available_at < candle.ingested_at
                    or candle.ingested_at < candle.close_time
                    or candle.close_time - candle.open_time != step
                ):
                    raise ValueError("incompatible candle quality or identity")
                redundant = {
                    "open": candle.open_time.isoformat(),
                    "close": candle.close_time.isoformat(),
                    "o": str(candle.open),
                    "h": str(candle.high),
                    "l": str(candle.low),
                    "c": str(candle.close),
                    "v": str(candle.base_volume),
                }
                if any(row[key] != value for key, value in redundant.items()):
                    raise ValueError("conflicting redundant fields")
                if items and candle.open_time != items[-1].candle.close_time:
                    raise ValueError("noncontiguous or unordered candles")
                events.add(event)
                items.append(
                    ParsedCandle(
                        candle,
                        event,
                        {
                            **metadata,
                            "dataset_ref": ref.model_dump(mode="json"),
                            "partition_ref": partition.model_dump(mode="json"),
                        },
                        index,
                    )
                )
        if (
            len(items) != manifest.bar_count
            or items[0].candle.open_time != manifest.actual_start
            or items[-1].candle.close_time != manifest.actual_end
            or manifest.actual_start != manifest.requested_start
            or manifest.actual_end != manifest.requested_end
        ):
            raise ValueError("manifest coverage disagreement")
        return tuple(items)
    except (ValueError, TypeError, KeyError, IndexError, OverflowError, ArithmeticError):
        raise DatasetQualityError("DATASET_CANDLE_INVALID: unavailable causal evidence") from None


def read_dataset_events(
    registry: DatasetRegistry,
    dataset_ref: ArtifactRef,
    pair: str | None = None,
) -> tuple[CanonicalMarketEvent, ...]:
    """Read verified dataset candles and transform into chronological CanonicalMarketEvents.

    Preserves exact ``available_at`` from CandleRecord (never overwritten with bar close).
    Sets ``event_time = max(candle.close_time, candle.available_at)``.
    Chronological causality:
    event.available_at <= event.event_time and observation.close_time <= event.event_time.
    """
    from indodax_lab.backtest.events import MarketBar
    from indodax_lab.runtime.candidate import CanonicalMarketEvent

    parsed_candles = read_dataset_candles(registry, dataset_ref)
    events: list[CanonicalMarketEvent] = []
    sequence = 1
    for parsed in parsed_candles:
        c = parsed.candle
        pair_str = c.pair.pair if hasattr(c.pair, "pair") else str(c.pair)
        if pair is not None and pair_str != pair:
            continue
        bar = MarketBar(
            pair=pair_str,
            open_time=c.open_time,
            close_time=c.close_time,
            open=c.open,
            high=c.high,
            low=c.low,
            close=c.close,
            base_volume=c.base_volume,
            quote_volume=c.quote_volume if c.quote_volume is not None else Decimal("0"),
        )
        event_time = max(c.close_time, c.available_at)
        evt = CanonicalMarketEvent(
            event_id=f"evt_{pair_str}_{sequence}",
            feed_id=f"feed_{pair_str}",
            sequence=sequence,
            pair=pair_str,
            event_time=event_time,
            available_at=c.available_at,
            observation=bar,
            quality_ref=parsed.source_event_id,
        )
        events.append(evt)
        sequence += 1
    return tuple(events)


__all__ = [
    "read_dataset_candles",
    "read_dataset_events",
]
