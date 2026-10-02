from __future__ import annotations

import sqlite3
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from indodax_lab.api.audit import CommandAuditError, record_command_audit
from indodax_lab.api.services.audit_log import AuditLogStore, audit_log_reader


def store(tmp_path: Path) -> AuditLogStore:
    return AuditLogStore(tmp_path / "audit.sqlite3")


def add(log: AuditLogStore, action: str = "X", actor_class: str = "system", result: str = "OK"):
    return log.append(
        actor="operator_arya" if actor_class == "operator" else "system",
        actor_class=actor_class,
        action=action,
        resource="res",
        reason="because",
        result=result,
    )


def test_entries_are_chained_and_listed_newest_first(tmp_path: Path) -> None:
    log = store(tmp_path)
    ids = [add(log, f"A{i}") for i in range(3)]
    assert ids == ["audit-000001", "audit-000002", "audit-000003"]
    entries, total = log.entries()
    assert total == 3 and [e.action for e in entries] == ["A2", "A1", "A0"]
    assert log.verify_chain() == (True, 3, None)


def test_editing_an_entry_breaks_the_chain_at_that_entry(tmp_path: Path) -> None:
    log = store(tmp_path)
    for i in range(3):
        add(log, f"A{i}")
    with sqlite3.connect(log.path) as conn:
        conn.execute("UPDATE audit_log SET reason = 'edited' WHERE seq = 2")
    assert log.verify_chain() == (False, 3, 2)


def test_deleting_an_entry_is_detected(tmp_path: Path) -> None:
    log = store(tmp_path)
    for i in range(3):
        add(log, f"A{i}")
    with sqlite3.connect(log.path) as conn:
        conn.execute("DELETE FROM audit_log WHERE seq = 2")
    intact, _, broken_at = log.verify_chain()
    assert intact is False and broken_at == 3


def test_filters_summary_and_paging(tmp_path: Path) -> None:
    log = store(tmp_path)
    add(log, "APPROVED_ORDER", "operator")
    add(log, "BACKUP_UPLOAD", "system", "FAILED")
    add(log, "RECON", "system")
    only_operator, total = log.entries(actor="operator_arya")
    assert total == 1 and only_operator[0].action == "APPROVED_ORDER"
    assert log.entries(result="FAILED")[1] == 1
    page, total = log.entries(limit=2, offset=2)
    assert total == 3 and [e.action for e in page] == ["APPROVED_ORDER"]
    summary = log.summary(datetime.now(UTC) - timedelta(hours=1))
    assert summary == {"entries": 3, "operator": 1, "system": 2, "failed": 1}
    assert log.distinct("result") == ["FAILED", "OK"]
    with pytest.raises(ValueError, match="COLUMN_NOT_FILTERABLE"):
        log.distinct("reason; DROP TABLE audit_log")


def test_command_audit_prefers_the_rich_durable_sink_and_returns_its_id(tmp_path: Path) -> None:
    log = store(tmp_path)
    event_id = record_command_audit(
        request_id="req-1",
        actor="operator",
        actor_class="operator",
        command_type="pause-entry",
        status="APPLIED",
        reason="maintenance window",
        expected_revision=3,
        effective_revision=4,
        payload_hash="abc",
        audit_sink=log,
    )
    assert event_id == "audit-000001"
    entry = log.entries()[0][0]
    assert (
        entry.action == "PAUSE_ENTRY" and entry.result == "OK" and entry.correlation_id == "req-1"
    )
    assert entry.details["effective_revision"] == 4


def test_a_failing_durable_sink_blocks_the_command(tmp_path: Path) -> None:
    class Broken:
        def record(self, event):
            raise OSError("disk full")

    with pytest.raises(CommandAuditError, match="AUDIT_SINK_FAILURE"):
        record_command_audit(
            request_id="r",
            actor="a",
            actor_class="operator",
            command_type="resume",
            status="APPLIED",
            reason="x",
            expected_revision=1,
            audit_sink=Broken(),
        )


def test_blocked_commands_are_logged_as_blocked(tmp_path: Path) -> None:
    log = store(tmp_path)
    log.record(
        {
            "command_type": "kill-switch/reset",
            "status": "BLOCKED",
            "actor": "op",
            "actor_class": "operator",
        }
    )
    assert log.entries()[0][0].result == "BLOCKED"


def test_reader_exposes_the_newest_entry_under_the_owner_source(tmp_path: Path) -> None:
    log = store(tmp_path)
    assert audit_log_reader(log)().evidence.status == "UNAVAILABLE"
    add(log, "MODE_TRANSITION")
    view = audit_log_reader(log)()
    assert view.evidence.source == "production.audit" and view.evidence.status == "AVAILABLE"
    assert view.last_event and view.last_event["kind"] == "MODE_TRANSITION"
