from __future__ import annotations

import logging
import os
import time
from pathlib import Path

import pytest

from indodax_lab.web.system_api import SourceSnapshot, create_system_app
from indodax_lab.web.system_readers import (
    RingLogHandler,
    backup_reader,
    clock_reader,
    host_reader,
    logs_reader,
    notifications_reader,
    parse_probes,
    public_market_reader,
    services_reader,
    settings_reader,
)


def texts(snapshot: SourceSnapshot) -> dict[str, str]:
    return {item["id"]: item["text"] for item in snapshot.items}


def test_clock_reports_offset_in_milliseconds_and_flags_an_unsafe_clock() -> None:
    assert texts(clock_reader(probe=lambda: 0.084)())["ntp_offset"] == "+84 ms"
    unsafe = texts(clock_reader(probe=lambda: -0.4)())
    assert unsafe["ntp_offset"] == "-400 ms" and unsafe["clock_state"] == "UNSAFE"


def test_clock_failure_propagates_so_the_source_reads_unavailable() -> None:
    def broken() -> float:
        raise TimeoutError

    with pytest.raises(TimeoutError):
        clock_reader(probe=broken)()


def test_clock_probe_is_cached_between_reads() -> None:
    calls = []
    reader = clock_reader(probe=lambda: calls.append(1) or 0.0, ttl_seconds=60)
    reader()
    reader()
    assert len(calls) == 1


def test_backup_reader_reports_the_newest_file_and_fails_without_one(tmp_path: Path) -> None:
    with pytest.raises(FileNotFoundError):
        backup_reader(tmp_path)()
    old = tmp_path / "old.tar"
    old.write_bytes(b"x")
    os.utime(old, (time.time() - 7200, time.time() - 7200))
    (tmp_path / "new.tar").write_bytes(b"yy")
    items = texts(backup_reader(tmp_path)())
    assert items["last_backup"] == "0 min ago" and items["backup_count"] == "2"


def test_market_reader_derives_age_and_spread_from_the_ticker() -> None:
    now = time.time()

    def fetch(url: str, timeout: float) -> object:
        row = {"server_time": now - 2, "last": "100", "buy": "99", "sell": "101"}
        return {"tickers": {"btc_idr": row, "eth_idr": {**row, "server_time": now - 300}}}

    snapshot = public_market_reader(("btc_idr", "eth_idr"), fetch=fetch)()
    states = texts(snapshot)
    assert states["btc_idr"].startswith("HEALTHY") and states["eth_idr"].startswith("STALE")
    assert "spread 1.98%" in next(i for i in snapshot.items if i["id"] == "btc_idr")["detail"]


def test_log_reader_lists_newest_first_and_keeps_long_messages_as_detail() -> None:
    handler = RingLogHandler(capacity=3)
    logger = logging.getLogger("system-readers-test")
    logger.addHandler(handler)
    logger.setLevel(logging.INFO)
    try:
        for index in range(5):
            logger.info("message %s %s", index, "x" * (300 if index == 4 else 0))
    finally:
        logger.removeHandler(handler)
    items = logs_reader(handler)().items
    assert len(items) == 3
    assert items[0]["text"].startswith("message 4") and "detail" in items[0]
    assert "message 2" in items[-1]["text"]


def test_services_reader_marks_a_failed_probe_down_and_keeps_going() -> None:
    def fetch(url: str, timeout: float) -> object:
        if "8101" in url:
            raise ConnectionRefusedError
        return 200

    snapshot = services_reader(
        [
            ("research-api", "Research", "http://127.0.0.1:8101/h"),
            ("web", "UI", "http://127.0.0.1:5173/"),
        ],
        fetch=fetch,
    )()
    states = texts(snapshot)
    assert states == {"system-api": "UP", "research-api": "DOWN", "web": "UP"}


def test_probes_must_be_loopback_only() -> None:
    assert parse_probes("a|role|http://127.0.0.1:1/x; b|r|http://localhost:2/") == [
        ("a", "role", "http://127.0.0.1:1/x"),
        ("b", "r", "http://localhost:2/"),
    ]
    with pytest.raises(ValueError, match="SERVICE_PROBE_MUST_BE_LOOPBACK"):
        parse_probes("x|r|http://example.com/")


def test_settings_reader_exposes_only_the_allowed_setting_ids() -> None:
    assert set(texts(settings_reader()())) == {
        "log_level",
        "timezone",
        "environment",
        "api_version",
    }


def test_the_system_app_accepts_the_host_clock_and_backup_owners() -> None:
    create_system_app(
        {
            "local.host": lambda: SourceSnapshot(
                "local.host",
                "r",
                __import__("datetime").datetime.now(__import__("datetime").UTC),
                [],
            ),
            "local.clock": clock_reader(probe=lambda: 0.0),
        }
    )


def test_backup_reader_reads_a_verified_bundle_directory(tmp_path: Path) -> None:
    bundle = tmp_path / "20261002T000000Z"
    bundle.mkdir()
    (bundle / "transfer_manifest.json").write_text("{}", encoding="utf-8")
    items = texts(backup_reader(tmp_path)())
    assert items["last_backup"] == "0 min ago"
    assert items["backup_count"] == "1"


@pytest.mark.parametrize(
    "env, state, chats",
    [
        ({}, "NOT_CONFIGURED", "0"),
        ({"INDODAX_APPROVAL_BOT_TOKEN": "123:secret"}, "INCOMPLETE", "0"),
        ({"INDODAX_APPROVAL_BOT_TOKEN": "123:secret", "INDODAX_APPROVAL_CHAT_IDS": "11, 22,"}, "CONFIGURED", "2"),
        ({"INDODAX_APPROVAL_CHAT_IDS": "11"}, "NOT_CONFIGURED", "1"),
    ],
)
def test_notifications_report_the_approvals_channel_without_revealing_it(env, state, chats) -> None:
    item = notifications_reader(env)().items[0]
    assert item["id"] == "approvals_telegram" and item["text"] == state
    assert f"authorized chats: {chats}" in item["detail"]
    assert "secret" not in str(item)
    assert "11" not in str(item) and "22" not in str(item)  # no chat id anywhere in the item


def test_the_legacy_telegram_token_is_never_read_as_the_approvals_channel() -> None:
    item = notifications_reader({"TELEGRAM_BOT_TOKEN": "1:legacy", "TELEGRAM_CHAT_ID": "9"})().items[0]
    assert item["text"] == "NOT_CONFIGURED"


@pytest.mark.parametrize(
    "extra, state",
    [
        ({}, "ENABLED"),
        ({"INDODAX_INCIDENT_ESCALATION": "off"}, "DISABLED"),
    ],
)
def test_incident_escalation_follows_the_bot_and_its_switch(extra, state) -> None:
    env = {"INDODAX_APPROVAL_BOT_TOKEN": "1:t", "INDODAX_APPROVAL_CHAT_IDS": "5", **extra}
    items = {i["id"]: i for i in notifications_reader(env)().items}
    assert items["incident_escalation"]["text"] == state
    assert "re-sent every 10 min" in items["incident_escalation"]["detail"] or state == "DISABLED"
    assert notifications_reader({})().items[1]["text"] == "NOT_CONFIGURED"


def test_backup_size_of_a_bundle_is_the_whole_bundle_not_its_manifest(tmp_path: Path) -> None:
    bundle = tmp_path / "20261002T000000Z"
    (bundle / "data").mkdir(parents=True)
    (bundle / "transfer_manifest.json").write_bytes(b"{}")
    (bundle / "data" / "ledger.sqlite").write_bytes(b"x" * 3 * 2**20)
    assert texts(backup_reader(tmp_path)())["backup_size"] == "3.0 MB"


def test_backup_size_comes_from_the_manifest_once_per_bundle(tmp_path: Path) -> None:
    """Walking ~40k wire files per request pushed the System API past nginx's timeout (504)."""
    bundle = tmp_path / "20261002T000000Z"
    bundle.mkdir()
    manifest = bundle / "transfer_manifest.json"
    manifest.write_text('{"total_bytes": 5242880}', encoding="utf-8")
    read = backup_reader(tmp_path)
    assert texts(read())["backup_size"] == "5.0 MB"
    manifest.write_text('{"total_bytes": 1}', encoding="utf-8")  # bundles are immutable
    assert texts(read())["backup_size"] == "5.0 MB"


def labels(snapshot: SourceSnapshot) -> dict[str, str]:
    return {item["id"]: item["label"] for item in snapshot.items}


def test_host_reader_names_the_measured_mount_not_its_root(tmp_path: Path) -> None:
    disk = labels(host_reader(tmp_path, container=False)())["disk"]
    assert disk == f"Disk {tmp_path}"


def test_host_reader_inside_a_container_labels_container_facts_honestly(tmp_path: Path) -> None:
    snapshot = host_reader(tmp_path, container=True)()
    names, items = labels(snapshot), {item["id"]: item for item in snapshot.items}
    # The container's hostname and network counters are not the host's: say so.
    assert names["host"] == "Container" and "container view" in items["host"]["detail"]
    assert names["network"] == "Network I/O (container)"
    assert "container view" in items["disk"]["detail"]
