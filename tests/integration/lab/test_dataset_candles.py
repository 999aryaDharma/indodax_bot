"""APP09 causal evidence: fake public transport and temporary durable state."""

import json
from datetime import UTC, datetime, timedelta
from decimal import Decimal

import pytest

from indodax_lab.data.dataset_registry import DatasetQualityError, DatasetRegistry, DatasetRequest
from indodax_lab.data.indodax_candles import HttpResponse
from indodax_lab.data.selectable_collection import SelectableCollector

START = datetime(2026, 1, 1, tzinfo=UTC)
END = START + timedelta(hours=2)
NOW = START + timedelta(days=100)


class Transport:
    def __init__(self):
        self.calls = 0

    def get(self, url, *, params, timeout):
        self.calls += 1
        return HttpResponse(
            200,
            {},
            json.dumps(
                {
                    "t": [int(START.timestamp()), int(START.timestamp()) + 3600],
                    "o": ["100.10", "101"],
                    "h": ["102", "103"],
                    "l": ["99", "100"],
                    "c": ["101", "102"],
                    "v": ["0.10", "2"],
                }
            ).encode(),
        )


def collected(tmp_path):
    transport = Transport()
    service = SelectableCollector(
        data_root=tmp_path / "wire",
        registry_root=tmp_path / "registry",
        queue_path=tmp_path / "jobs.sqlite",
        transport=transport,
        clock=lambda: NOW,
    )
    request = DatasetRequest(
        venue="indodax",
        pair="btc_idr",
        timeframe="1h",
        start=START,
        end=END,
        source_id="indodax-history-v2",
        source_version="v1",
    )
    result = service.collect(request, "causal")
    assert result.status == "COLLECTED", result.reason
    return service, request, result.dataset_ref, transport


def test_collector_preserves_actual_event(tmp_path):
    service, _, ref, _ = collected(tmp_path)
    row = json.loads(service.registry.read_partitions(ref)[0])[0]
    assert row["event"] == "sha256:b4d9c402d989b5ab8dbd47b17ec45f35dd7ca8885bafabc63d96a379daab911a"


def test_collector_preserves_actual_availability(tmp_path):
    service, _, ref, _ = collected(tmp_path)
    row = json.loads(service.registry.read_partitions(ref)[0])[0]
    assert row.get("candle", {}).get("available_at") == NOW.isoformat().replace("+00:00", "Z")


def test_reopened_candles_retain_causal_evidence_and_retry(tmp_path):
    from indodax_lab.data.dataset_candles import read_dataset_candles

    service, request, ref, transport = collected(tmp_path)
    original = service.registry.read_partitions(ref)
    registry = DatasetRegistry(tmp_path / "registry")
    items = read_dataset_candles(registry, ref)
    assert isinstance(items, tuple) and len(items) == 2
    candle = items[0].candle
    assert candle.available_at == candle.ingested_at == NOW
    assert candle.available_at > END
    assert candle.open == Decimal("100.10")
    assert candle.base_volume == Decimal("0.10")
    assert candle.quote_volume is None and candle.trade_count is None
    assert candle.quality_status == "PASS" and candle.quality_flags == []
    assert items[0].source_event_id == json.loads(original[0])[0]["event"]
    assert items[0].wire_metadata["dataset_ref"] == ref.model_dump(mode="json")
    assert items[0].wire_metadata["partition_ref"] == registry.get(ref).partition_refs[
        0
    ].model_dump(mode="json")
    assert items[0].wire_metadata["original_epoch"] == 1767225600
    assert items[0].row_index == 0
    assert [item.candle for item in items] == list(service._evidence[0]["batch"].records)
    assert service.collect(request, "causal").resumed
    assert transport.calls == 1
    assert registry.read_partitions(ref) == original


def republish(tmp_path, rows, *, changes=None, raw=None, split=False):
    parts = [rows[:1], rows[1:]] if split else [rows]

    def fetch(request):
        return [
            {
                "bytes": raw if raw is not None else json.dumps(part).encode(),
                "row_count": max(1, len(part)),
                "start_ts": START.isoformat(),
                "end_ts": END.isoformat(),
            }
            for part in parts
        ]

    registry = DatasetRegistry(tmp_path / "other", fetch_provider=fetch)
    request = DatasetRequest(
        venue="indodax",
        pair="btc_idr",
        timeframe="1h",
        start=START,
        end=END,
        source_id="indodax-history-v2",
        source_version="v1",
    )
    manifest = registry.create(request)
    if changes:
        # Publish honest alternate manifest via the existing temp catalog, with matching identity.
        changed = manifest.model_copy(update=changes)
        entry = registry._catalog.get(
            f"{manifest.to_artifact_ref().kind}:{manifest.dataset_id}:{manifest.version}:{manifest.to_artifact_ref().sha256}"
        )
        for key in changes:
            entry[key] = changed.model_dump(mode="json")[key]
        ref = changed.to_artifact_ref()
        entry["ref"] = ref.model_dump(mode="json")
        registry._catalog.register(f"{ref.kind}:{ref.id}:{ref.version}:{ref.sha256}", entry)
        return registry, ref
    return registry, manifest.to_artifact_ref()


@pytest.mark.parametrize(
    "defect",
    [
        "legacy",
        "encoding",
        "missing",
        "extra",
        "nan",
        "infinity",
        "negative",
        "quote_nan",
        "quote_negative",
        "utc",
        "available",
        "unclosed",
        "quality",
        "flags",
        "source",
        "pair",
        "interval",
        "schema",
        "event",
        "duplicate",
        "reverse",
        "overlap",
        "gap",
        "redundant",
        "empty",
        "row_index",
        "metadata",
        "duration",
        "fabricated_event",
        "epoch",
    ],
)
def test_bad_rows_reject_entire_dataset(tmp_path, defect):
    from indodax_lab.data.dataset_candles import read_dataset_candles

    service, _, ref, _ = collected(tmp_path)
    rows = json.loads(service.registry.read_partitions(ref)[0])
    row = rows[-1]
    candle = row["candle"]
    if defect == "legacy":
        rows = [
            {
                key: value
                for key, value in item.items()
                if key in {"event", "open", "close", "o", "h", "l", "c", "v"}
            }
            for item in rows
        ]
    elif defect == "encoding":
        row["encoding"] = "unknown"
    elif defect == "missing":
        del candle["available_at"]
    elif defect == "extra":
        candle["regime"] = "trend"
    elif defect == "nan":
        candle["close"] = "NaN"
    elif defect == "infinity":
        candle["high"] = "Infinity"
    elif defect == "negative":
        candle["base_volume"] = "-1"
    elif defect == "quote_nan":
        candle["quote_volume"] = "NaN"
    elif defect == "quote_negative":
        candle["quote_volume"] = "-1"
    elif defect == "utc":
        candle["available_at"] = "2026-04-11T08:00:00+08:00"
    elif defect == "available":
        candle["available_at"] = candle["close_time"]
    elif defect == "unclosed":
        candle["is_closed"] = False
    elif defect == "quality":
        candle["quality_status"] = "WARN"
    elif defect == "flags":
        candle["quality_flags"] = ["CLOCK_ANOMALY"]
    elif defect == "source":
        candle["source"] = "other"
    elif defect == "pair":
        candle["pair"] = {"pair": "eth_idr"}
    elif defect == "interval":
        candle["interval"] = "5m"
    elif defect == "schema":
        candle["schema_version"] = "99"
    elif defect == "event":
        row["event"] = ""
    elif defect == "duplicate":
        row["event"] = rows[0]["event"]
    elif defect == "reverse":
        rows.reverse()
    elif defect == "overlap":
        candle["open_time"] = rows[0]["candle"]["open_time"]
    elif defect == "gap":
        rows = rows[:1]
    elif defect == "redundant":
        row["c"] = "999"
    elif defect == "empty":
        rows = []
    elif defect == "row_index":
        row["row_index"] = -1
    elif defect == "metadata":
        row["wire_metadata"] = []
    elif defect == "duration":
        candle["close_time"] = "2026-01-01T03:00:00Z"
    elif defect == "fabricated_event":
        row["event"] = "fabricated"
    elif defect == "epoch":
        row["wire_metadata"]["original_epoch"] = 0
    registry, ref = republish(tmp_path, rows)
    before = registry.read_partitions(ref)
    with pytest.raises(DatasetQualityError, match="DATASET_CANDLE"):
        read_dataset_candles(registry, ref)
    assert registry.read_partitions(ref) == before


@pytest.mark.parametrize(
    "raw", [b"{", b"{}", b"[NaN]", b'[{"encoding":"x","encoding":"selectable-candle-v2"}]']
)
def test_malformed_and_duplicate_json_reject(tmp_path, raw):
    from indodax_lab.data.dataset_candles import read_dataset_candles

    registry, ref = republish(tmp_path, [1], raw=raw)
    with pytest.raises(DatasetQualityError, match="DATASET_CANDLE"):
        read_dataset_candles(registry, ref)


@pytest.mark.parametrize(
    "changes",
    [
        {"bar_count": 3},
        {"pair": "eth_idr"},
        {"timeframe": "5m"},
        {"actual_start": START + timedelta(hours=1)},
        {"actual_end": END + timedelta(hours=1)},
        {"requested_start": START - timedelta(hours=1)},
        {"source_id": "other"},
        {"source_version": "99"},
        {"duplicate_count": 1},
        {"missing_intervals": ((START, START + timedelta(hours=1)),)},
    ],
)
def test_incompatible_manifest_rejects(tmp_path, changes):
    from indodax_lab.data.dataset_candles import read_dataset_candles

    service, _, ref, _ = collected(tmp_path)
    rows = json.loads(service.registry.read_partitions(ref)[0])
    registry, ref = republish(tmp_path, rows, changes=changes)
    with pytest.raises(DatasetQualityError, match="DATASET_CANDLE"):
        read_dataset_candles(registry, ref)


def test_cross_partition_order_is_not_sorted(tmp_path):
    from indodax_lab.data.dataset_candles import read_dataset_candles

    service, _, ref, _ = collected(tmp_path)
    rows = json.loads(service.registry.read_partitions(ref)[0])
    registry, ref = republish(tmp_path, rows, split=True)
    assert len(read_dataset_candles(registry, ref)) == 2
    rows.reverse()
    registry, ref = republish(tmp_path / "reverse", rows, split=True)
    with pytest.raises(DatasetQualityError):
        read_dataset_candles(registry, ref)


def test_later_partition_corruption_rejects_before_decoding(tmp_path):
    from indodax_lab.data.dataset_candles import read_dataset_candles

    service, _, ref, _ = collected(tmp_path)
    rows = json.loads(service.registry.read_partitions(ref)[0])
    registry, ref = republish(tmp_path, rows, split=True)
    last = registry.get(ref).partition_refs[-1]
    (tmp_path / "other" / "partitions" / f"{last.sha256}.bin").write_bytes(b"corrupt")
    with pytest.raises(DatasetQualityError, match="PARTITION_HASH_ERROR"):
        read_dataset_candles(registry, ref)


def test_legacy_collection_resumes_without_rewriting_evidence(tmp_path):
    from indodax_lab.data.dataset_candles import read_dataset_candles

    service, request, ref, _ = collected(tmp_path)
    rows = json.loads(service.registry.read_partitions(ref)[0])
    legacy = [
        {
            key: value
            for key, value in row.items()
            if key in {"event", "open", "close", "o", "h", "l", "c", "v"}
        }
        for row in rows
    ]
    registry, old_ref = republish(tmp_path, legacy)
    original = registry.read_partitions(old_ref)
    transport = Transport()
    fresh = SelectableCollector(
        data_root=tmp_path / "fresh",
        registry_root=tmp_path / "other",
        queue_path=tmp_path / "fresh.sqlite",
        transport=transport,
        clock=lambda: NOW,
    )
    result = fresh.collect(request, "legacy-retry")
    assert result.status == "COLLECTED" and result.resumed
    assert result.dataset_ref == old_ref and transport.calls == 0
    with pytest.raises(DatasetQualityError, match="DATASET_CANDLE_INVALID"):
        read_dataset_candles(fresh.registry, old_ref)
    assert DatasetRegistry(tmp_path / "other").read_partitions(old_ref) == original
