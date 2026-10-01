"""APP-08: durable exact bytes, integrity refusal and publication recovery."""

import hashlib
import json
import os
import subprocess
from datetime import UTC, datetime, timedelta

import pytest

from indodax_lab.data.dataset_registry import (
    DatasetNotFoundError,
    DatasetPartitionHashError,
    DatasetPublicationPartialError,
    DatasetRegistry,
    DatasetRequest,
    DatasetZeroBarsError,
)
from indodax_lab.data.manifest import ImmutableContentConflictError
from indodax_lab.data.publication import IndeterminatePublicationError

START = datetime(2024, 1, 2, tzinfo=UTC)
END = START + timedelta(days=1)


def request(start=START, end=END, version="v1"):
    return DatasetRequest(
        venue="indodax",
        pair="btcidr",
        timeframe="1h",
        start=start,
        end=end,
        source_id="fake",
        source_version="v1",
        version=version,
    )


def partition(content=b"exact\x00partition\xff", start=START, end=END, **extra):
    return {
        "bytes": content,
        "row_count": 24,
        "start_ts": start.isoformat(),
        "end_ts": end.isoformat(),
        **extra,
    }


def create(root, records=None, **kwargs):
    records = [partition()] if records is None else records
    registry = DatasetRegistry(root, fetch_provider=lambda _: records, **kwargs)
    manifest = registry.create(request())
    return registry, manifest.to_artifact_ref()


def object_path(root, content=b"exact\x00partition\xff"):
    return root / "partitions" / f"{hashlib.sha256(content).hexdigest()}.bin"


def edit_catalog(root, mutate):
    path = root / "dataset_catalog.json"
    catalog = json.loads(path.read_bytes())
    mutate(catalog["entries"][0])
    path.write_text(json.dumps(catalog), encoding="utf-8")


def test_exact_bytes_survive_reopen_and_both_sided_extension(tmp_path):
    calls = []

    def fetch(req):
        calls.append((req.start, req.end))
        body = {START - timedelta(days=1): b"before", START: b"parent", END: b"after"}[req.start]
        return [partition(body, req.start, req.end)]

    registry = DatasetRegistry(tmp_path, fetch_provider=fetch)
    parent = registry.create(request()).to_artifact_ref()
    path = object_path(tmp_path, b"parent")
    assert path.read_bytes() == b"parent"
    parent_stat = path.stat()
    reopened = DatasetRegistry(tmp_path, fetch_provider=fetch)
    assert reopened.read_partitions(parent) == (b"parent",)
    assert reopened.create(request()).to_artifact_ref() == parent
    child = reopened.extend(
        parent, request(START - timedelta(days=1), END + timedelta(days=1), "v2")
    )
    assert calls == [
        (START, END),
        (START - timedelta(days=1), START),
        (END, END + timedelta(days=1)),
    ]
    reader = DatasetRegistry(tmp_path)
    assert reader.read_partitions(child.to_artifact_ref()) == (b"before", b"parent", b"after")
    assert reader.read_partitions(parent) == (b"parent",)
    assert reader.get(child.to_artifact_ref()).parent_dataset_ref == parent
    assert path.stat().st_mtime_ns == parent_stat.st_mtime_ns
    assert reader.validate(child.to_artifact_ref()).silver_eligible


@pytest.mark.parametrize(
    "record",
    [
        {"row_count": 24, "sha256": "a" * 64},
        partition(b""),
        partition("text"),
        partition(bytearray(b"bytes")),
        partition(sha256="a" * 64),
        partition(sha256="A" * 64),
        partition(sha256="../escape"),
        partition(sha256=17),
        partition(sha256=None),
    ],
)
def test_new_partitions_require_real_matching_bytes_before_catalog(tmp_path, record):
    with pytest.raises(DatasetPartitionHashError):
        create(tmp_path, [record])
    assert DatasetRegistry(tmp_path).list_datasets() == ()
    assert not (tmp_path / "dataset_catalog.json").exists()


@pytest.mark.parametrize("operation", ["read_partitions", "validate"])
@pytest.mark.parametrize("damage", ["missing", "corrupt", "empty"])
def test_actual_object_damage_rejects_all_reads_and_readiness(tmp_path, operation, damage):
    _, ref = create(tmp_path, [partition(b"first"), partition(b"second")])
    path = object_path(tmp_path, b"second")
    # On the old implementation no partition objects exist at all.
    path.parent.mkdir(parents=True, exist_ok=True)
    if damage == "missing":
        path.unlink(missing_ok=True)
    else:
        path.write_bytes(b"corrupt" if damage == "corrupt" else b"")
    reader = DatasetRegistry(tmp_path)
    with pytest.raises(DatasetPartitionHashError):
        getattr(reader, operation)(ref)
    assert reader.get(ref).bar_count == 48  # Legacy metadata remains observable.


@pytest.mark.parametrize(
    "field,value",
    [
        ("partition_byte_hashes", []),
        ("partition_byte_hashes", ["a" * 64]),
        ("partition_byte_hashes", ["a" * 64, "b" * 64]),
        ("source_id", "forged"),
        ("dataset_id", "forged"),
        ("version", "v2"),
        ("schema_version", "v2"),
        ("bar_count", 99),
    ],
)
def test_catalog_tampering_cannot_prove_readiness(tmp_path, field, value):
    _, ref = create(tmp_path)
    edit_catalog(tmp_path, lambda entry: entry.update({field: value}))
    reader = DatasetRegistry(tmp_path)
    with pytest.raises(DatasetPartitionHashError):
        reader.validate(ref)


def test_reference_schema_and_catalog_identity_are_verified(tmp_path):
    registry, ref = create(tmp_path)
    with pytest.raises(DatasetPartitionHashError):
        registry.read_partitions(ref.model_copy(update={"schema_version": "v2"}))
    edit_catalog(tmp_path, lambda entry: entry["ref"].update({"kind": "forged"}))
    with pytest.raises(DatasetPartitionHashError):
        DatasetRegistry(tmp_path).read_partitions(ref)


@pytest.mark.parametrize(
    "field,value", [("kind", "other"), ("id", "other"), ("version", "v2"), ("sha256", "0" * 64)]
)
def test_reader_never_substitutes_a_different_requested_identity(tmp_path, field, value):
    registry, ref = create(tmp_path)
    with pytest.raises(DatasetNotFoundError):
        registry.read_partitions(ref.model_copy(update={field: value}))


def test_invalid_partition_digest_never_becomes_a_path(tmp_path):
    _, ref = create(tmp_path)
    edit_catalog(tmp_path, lambda entry: entry["partition_refs"][0].update({"sha256": "../escape"}))
    with pytest.raises(DatasetPartitionHashError):
        DatasetRegistry(tmp_path).validate(ref)


def symlink_or_skip(link, target, *, directory=False):
    try:
        link.symlink_to(target, target_is_directory=directory)
    except OSError as error:
        pytest.skip(f"platform cannot create symlinks: {error}")


@pytest.mark.parametrize("redirect", ["object", "directory", "root"])
def test_redirected_reads_fail_even_when_target_bytes_match(tmp_path, redirect):
    root = tmp_path / "root"
    _, ref = create(root)
    path = object_path(root)
    outside = tmp_path / "outside"
    outside.mkdir()
    if redirect == "object":
        target = outside / path.name
        target.write_bytes(b"exact\x00partition\xff")
        path.unlink(missing_ok=True)
        symlink_or_skip(path, target)
    elif redirect == "directory":
        path.parent.mkdir(parents=True, exist_ok=True)
        path.unlink(missing_ok=True)
        path.parent.rmdir()
        (outside / path.name).write_bytes(b"exact\x00partition\xff")
        symlink_or_skip(path.parent, outside, directory=True)
    else:
        redirected = tmp_path / "redirected"
        symlink_or_skip(redirected, root, directory=True)
        root = redirected
    reader = DatasetRegistry(root)
    with pytest.raises(DatasetPartitionHashError):
        reader.read_partitions(ref)
    with pytest.raises(DatasetPartitionHashError):
        reader.validate(ref)


def test_redirected_publication_never_writes_outside_root(tmp_path):
    root, outside = tmp_path / "root", tmp_path / "outside"
    root.mkdir()
    outside.mkdir()
    symlink_or_skip(root / "partitions", outside, directory=True)
    with pytest.raises(DatasetPartitionHashError):
        create(root)
    assert list(outside.iterdir()) == []
    assert DatasetRegistry(root).list_datasets() == ()


def test_conflicting_object_is_never_clobbered(tmp_path):
    path = object_path(tmp_path)
    path.parent.mkdir(parents=True)
    path.write_bytes(b"existing corrupted object")
    with pytest.raises(ImmutableContentConflictError):
        create(tmp_path)
    assert path.read_bytes() == b"existing corrupted object"
    assert DatasetRegistry(tmp_path).list_datasets() == ()


def test_object_failure_never_registers_and_retry_reuses_parent(tmp_path, monkeypatch):
    registry, parent = create(tmp_path, [partition(b"parent")])
    registry._fetch_provider = lambda req: [partition(b"child", req.start, req.end)]
    real_fsync = registry._fsync_fn
    failed = False

    def fail(directory):
        nonlocal failed
        if directory.name == "partitions" and not failed:
            failed = True
            raise OSError("object durability failure")
        real_fsync(directory)

    monkeypatch.setattr(registry, "_fsync_fn", fail)
    extension = request(end=END + timedelta(days=1), version="v2")
    with pytest.raises(OSError, match="object durability"):
        registry.extend(parent, extension)
    assert DatasetRegistry(tmp_path).list_datasets() == (parent,)
    assert object_path(tmp_path, b"parent").read_bytes() == b"parent"
    monkeypatch.setattr(registry, "_fsync_fn", real_fsync)
    child = registry.extend(parent, extension)
    assert DatasetRegistry(tmp_path).read_partitions(child.to_artifact_ref()) == (
        b"parent",
        b"child",
    )


@pytest.mark.parametrize("existing", [False, True])
def test_catalog_fsync_failure_restores_truth_and_reuses_immutable_objects(
    tmp_path, monkeypatch, existing
):
    if existing:
        registry, parent = create(tmp_path, [partition(b"parent")])
        before = (tmp_path / "dataset_catalog.json").read_bytes()
    else:
        registry, parent, before = DatasetRegistry(tmp_path), None, None
    registry._fetch_provider = lambda req: [partition(b"child", req.start, req.end)]
    real_fsync = registry._fsync_fn
    failed = False

    def fail_once(directory):
        nonlocal failed
        if directory == tmp_path and not failed:
            failed = True
            raise OSError("catalog durability failure")
        real_fsync(directory)

    # Directory creation uses the same fsync hook; make the namespace first.
    (tmp_path / "partitions").mkdir(exist_ok=True)
    monkeypatch.setattr(registry, "_fsync_fn", fail_once)
    req = request(end=END + timedelta(days=1), version="v2")
    with pytest.raises(OSError, match="catalog durability"):
        registry.extend(parent, req) if parent else registry.create(req)
    assert DatasetRegistry(tmp_path).list_datasets() == ((parent,) if parent else ())
    assert registry.list_datasets() == ((parent,) if parent else ())
    catalog = tmp_path / "dataset_catalog.json"
    assert (catalog.read_bytes() if catalog.exists() else None) == before
    path = object_path(tmp_path, b"child")
    assert path.read_bytes() == b"child"  # Immutable orphan survives catalog rollback.
    stat = path.stat()
    monkeypatch.setattr(registry, "_fsync_fn", real_fsync)
    child = registry.extend(parent, req) if parent else registry.create(req)
    assert DatasetRegistry(tmp_path).read_partitions(child.to_artifact_ref()) == (
        (b"parent", b"child") if parent else (b"child",)
    )
    assert path.stat().st_mtime_ns == stat.st_mtime_ns
    assert not list(tmp_path.rglob("*.partial"))


def test_catalog_rollback_failure_reports_indeterminate(tmp_path):
    (tmp_path / "partitions").mkdir()

    def fail_catalog(directory):
        if directory == tmp_path:
            raise OSError("cannot fsync catalog namespace")

    registry = DatasetRegistry(
        tmp_path, fetch_provider=lambda _: [partition()], fsync_fn=fail_catalog
    )
    with pytest.raises(IndeterminatePublicationError):
        registry.create(request())
    assert object_path(tmp_path).read_bytes() == b"exact\x00partition\xff"
    with pytest.raises(DatasetPublicationPartialError):
        registry.create(request())


def test_zero_bars_error_precedes_missing_bytes_and_tampered_metadata(tmp_path):
    _, ref = create(tmp_path, [partition(row_count=0)])
    object_path(tmp_path).unlink(missing_ok=True)
    edit_catalog(tmp_path, lambda entry: entry.update({"source_id": "forged"}))
    with pytest.raises(DatasetZeroBarsError):
        DatasetRegistry(tmp_path).validate(ref)


def test_missing_parent_bytes_are_not_refetched_or_repaired(tmp_path):
    registry, parent = create(tmp_path)
    object_path(tmp_path).unlink(missing_ok=True)
    calls = []
    registry._fetch_provider = lambda req: calls.append(req) or [partition(b"repair")]
    with pytest.raises(DatasetPartitionHashError):
        registry.create(request())
    with pytest.raises(DatasetPartitionHashError):
        registry.extend(parent, request(end=END + timedelta(days=1), version="v2"))
    assert calls == []
    assert registry.list_datasets() == (parent,)


@pytest.mark.parametrize("operation", ["read_partitions", "validate"])
def test_string_zero_in_legacy_catalog_cannot_be_ready(tmp_path, operation):
    _, ref = create(tmp_path, [partition(row_count=0)])
    edit_catalog(tmp_path, lambda entry: entry.update({"bar_count": "0"}))
    with pytest.raises(DatasetZeroBarsError):
        getattr(DatasetRegistry(tmp_path), operation)(ref)


@pytest.mark.parametrize(
    "field,value",
    [
        ("partition_byte_hashes", []),
        ("partition_byte_hashes", ["a" * 64]),
        ("partition_byte_hashes", ["a" * 64, "b" * 64]),
        ("partition_refs", []),
    ],
)
def test_matching_manifest_digest_still_requires_partition_alignment(tmp_path, field, value):
    _, ref = create(tmp_path)
    edit_catalog(tmp_path, lambda entry: entry.update({field: value}))
    canonical_ref = DatasetRegistry(tmp_path).get(ref).to_artifact_ref()

    def rekey(entry):
        entry["ref"] = canonical_ref.model_dump()
        entry["ref_key"] = (
            f"{canonical_ref.kind}:{canonical_ref.id}:{canonical_ref.version}:"
            f"{canonical_ref.sha256}"
        )

    edit_catalog(tmp_path, rekey)
    with pytest.raises(DatasetPartitionHashError):
        DatasetRegistry(tmp_path).read_partitions(canonical_ref)


@pytest.mark.skipif(os.name != "nt", reason="Windows junction regression")
@pytest.mark.parametrize("redirect", ["directory", "root"])
def test_windows_junction_read_and_publication_fail_closed(tmp_path, redirect):
    root = tmp_path / "root"
    _, ref = create(root)
    outside = tmp_path / "outside"
    outside.mkdir()
    if redirect == "directory":
        path = object_path(root)
        path.unlink()
        path.parent.rmdir()
        link, target = root / "partitions", outside
        (outside / path.name).write_bytes(b"exact\x00partition\xff")
    else:
        link, target = tmp_path / "redirected", root
    result = subprocess.run(
        ["cmd", "/c", "mklink", "/J", str(link), str(target)],
        capture_output=True,
        text=True,
        check=False,
    )
    if result.returncode:
        pytest.skip(f"platform cannot create junction: {result.stderr.strip()}")
    before = {p.relative_to(target): p.read_bytes() for p in target.rglob("*") if p.is_file()}
    try:
        if redirect == "root":
            root = link
        reader = DatasetRegistry(
            root, fetch_provider=lambda req: [partition(b"new outside write", req.start, req.end)]
        )
        with pytest.raises(DatasetPartitionHashError):
            reader.read_partitions(ref)
        with pytest.raises(DatasetPartitionHashError):
            reader.validate(ref)
        with pytest.raises(DatasetPartitionHashError):
            reader.create(request(end=END + timedelta(days=1)))
        assert {
            p.relative_to(target): p.read_bytes() for p in target.rglob("*") if p.is_file()
        } == before
    finally:
        # rmdir removes only the junction entry, never the target tree.
        link.rmdir()
