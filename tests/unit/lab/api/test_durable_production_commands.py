"""Router-level durability tests for production commands (GAP J2 / Task 3.1).

Uses real temp-file SQLite stores only: a durable command store plus the durable
append-only AuditLogStore. No live keys, no network.
"""

from __future__ import annotations

from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from indodax_lab.api.app import create_app
from indodax_lab.api.auth import ActorClass, Principal
from indodax_lab.api.capabilities import Capability
from indodax_lab.api.services.audit_log import AuditLogStore
from indodax_lab.control.command_store import DurableCommandStore
from indodax_lab.control.mode import DurableModeStore, ExecutionMode


def _operator() -> Principal:
    return Principal(
        subject="operator-1",
        actor_class=ActorClass.OPERATOR,
        capabilities=frozenset({Capability.PRODUCTION_CONTROL, Capability.PRODUCTION_READ}),
    )


class _FakeReadonlyClient:
    authority = "production.indodax.account"


def _make_client(
    tmp_path: Path,
    command_db: Path,
    audit_db: Path,
    mode_file: Path,
) -> TestClient:
    command_store = DurableCommandStore(command_db)
    audit_log = AuditLogStore(audit_db)
    mode_store = DurableModeStore(mode_file, initial_mode=ExecutionMode.READ_ONLY)
    app = create_app(
        production_namespace="production_main",
        production_state_root=tmp_path,
        venue_account_source=_FakeReadonlyClient(),  # type: ignore[arg-type]
        mode_store=mode_store,
        enable_commands=True,
        command_audit_sink=audit_log,
        command_store=command_store,
    )
    app.state.principal_resolver = lambda request: _operator()  # noqa: E731
    return TestClient(app)


def test_pause_entry_survives_restart_with_same_receipt(tmp_path: Path) -> None:
    command_db = tmp_path / "commands.db"
    audit_db = tmp_path / "audit.db"
    mode_file = tmp_path / "mode.json"
    client = _make_client(tmp_path, command_db, audit_db, mode_file)
    payload = {"request_id": "req-restart-1", "reason": "pause", "expected_revision": 1}
    first = client.post("/api/v1/production/commands/pause-entry", json=payload)
    assert first.status_code == 200, first.text
    receipt = first.json()
    assert receipt["status"] == "APPLIED"
    assert receipt["effective_revision"] == 2

    # Simulate restart: close file handles, rebuild the app on the same files.
    client.app.state.command_store.close()
    client2 = _make_client(tmp_path, command_db, audit_db, mode_file)
    state = client2.get("/api/v1/production/command-state")
    assert state.status_code == 200, state.text
    assert state.json()["data"]["command_store_durable"] is True
    assert state.json()["data"]["command_revision"] == 2
    assert state.json()["data"]["entries_paused"] is True

    # Same request-id replays the identical receipt without a second effect.
    replay = client2.post("/api/v1/production/commands/pause-entry", json=payload)
    assert replay.status_code == 200
    assert replay.json() == receipt
    client2.app.state.command_store.close()


def test_stale_revision_rejected_with_named_reason(tmp_path: Path) -> None:
    client = _make_client(
        tmp_path, tmp_path / "c.db", tmp_path / "a.db", tmp_path / "m.json"
    )
    try:
        resp = client.post(
            "/api/v1/production/commands/pause-entry",
            json={"request_id": "req-stale", "reason": "x", "expected_revision": 99},
        )
        assert resp.status_code == 409
        assert resp.json()["detail"]["code"] == "STALE_REVISION"
    finally:
        client.app.state.command_store.close()


def test_command_audit_is_durable_and_hash_chained(tmp_path: Path) -> None:
    command_db = tmp_path / "commands.db"
    audit_db = tmp_path / "audit.db"
    client = _make_client(tmp_path, command_db, audit_db, tmp_path / "mode.json")
    try:
        resp = client.post(
            "/api/v1/production/commands/pause-entry",
            json={"request_id": "req-audit-1", "reason": "pause", "expected_revision": 1},
        )
        assert resp.status_code == 200
        sink: AuditLogStore = client.app.state.command_audit_sink
        intact, checked, broken = sink.verify_chain()
        assert intact is True
        assert checked >= 1
        assert broken is None
        # The chain survives reopen: it is a file, not a log call.
        reopened = AuditLogStore(audit_db)
        intact2, checked2, _ = reopened.verify_chain()
        assert intact2 is True
        assert checked2 == checked
    finally:
        client.app.state.command_store.close()


def test_restart_enters_recovery_mode(tmp_path: Path) -> None:
    mode_file = tmp_path / "mode.json"
    DurableModeStore(mode_file, initial_mode=ExecutionMode.READ_ONLY)
    restarted = DurableModeStore(mode_file)
    assert restarted.get_effective_mode() == ExecutionMode.RECOVERY


def test_conflicting_payload_same_request_id_is_409(tmp_path: Path) -> None:
    client = _make_client(
        tmp_path, tmp_path / "c.db", tmp_path / "a.db", tmp_path / "m.json"
    )
    try:
        first = client.post(
            "/api/v1/production/commands/pause-entry",
            json={"request_id": "req-conf", "reason": "one", "expected_revision": 1},
        )
        assert first.status_code == 200, first.text
        second = client.post(
            "/api/v1/production/commands/pause-entry",
            json={"request_id": "req-conf", "reason": "two", "expected_revision": 2},
        )
        assert second.status_code == 409
        assert second.json()["detail"]["code"] == "CONFLICTING_IDEMPOTENCY_PAYLOAD"
    finally:
        client.app.state.command_store.close()


def test_crash_between_commit_and_audit_replays_without_double_effect(
    tmp_path: Path, monkeypatch,
) -> None:
    """Kill after the atomic commit but before the APPLIED audit.

    The receipt is already durable, so the retry replays it identically:
    one revision bump, one paused flag, no second effect.
    """
    import indodax_lab.api.routers.production_commands as commands

    command_db = tmp_path / "commands.db"
    client = _make_client(
        tmp_path, command_db, tmp_path / "a.db", tmp_path / "m.json"
    )
    try:
        real_record = commands._record_audit
        calls = {"n": 0}

        def _kill_on_applied(*args, **kwargs):
            status = kwargs.get("status")
            if status is None and len(args) > 3:
                status = args[3]
            calls["n"] += 1
            if status == "APPLIED" and calls["n"] == 2:
                raise RuntimeError("SIMULATED_KILL_AFTER_COMMIT")
            return real_record(*args, **kwargs)

        monkeypatch.setattr(commands, "_record_audit", _kill_on_applied)
        with pytest.raises(RuntimeError, match="SIMULATED_KILL"):
            client.post(
                "/api/v1/production/commands/pause-entry",
                json={"request_id": "req-kill", "reason": "x", "expected_revision": 1},
            )
        monkeypatch.undo()
        replay = client.post(
            "/api/v1/production/commands/pause-entry",
            json={"request_id": "req-kill", "reason": "x", "expected_revision": 1},
        )
        assert replay.status_code == 200, replay.text
        receipt = replay.json()
        assert receipt["status"] == "APPLIED"
        assert receipt["effective_revision"] == 2
        state = client.get("/api/v1/production/command-state")
        assert state.json()["data"]["command_revision"] == 2
        assert state.json()["data"]["entries_paused"] is True
    finally:
        client.app.state.command_store.close()
def test_commit_helpers_map_conflicts_to_409(tmp_path: Path) -> None:
    """Concurrent same-id-different-payload races become 409, never 500."""
    from datetime import UTC, datetime

    from fastapi import HTTPException

    from indodax_lab.api.routers.production_commands import (
        ProductionCommandStore,
        _commit_applied_or_stale,
        _commit_record_resilient,
    )
    from indodax_lab.api.contracts.production import CommandReceipt

    store = ProductionCommandStore(path=tmp_path / "h.db")
    try:
        receipt = CommandReceipt(
            request_id="req-race",
            command_type="pause-entry",
            status="APPLIED",
            actor="op",
            reason="x",
            expected_revision=1,
            effective_revision=2,
            created_at_utc=datetime.now(UTC),
            data={},
        )
        store.commit_applied("req-race", "hash-a", receipt, 1)
        with __import__("pytest").raises(HTTPException) as exc:
            _commit_applied_or_stale(
                store,
                request_id="req-race",
                payload_hash="hash-b",
                receipt=receipt,
                expected_revision=2,
            )
        assert exc.value.status_code == 409
        assert exc.value.detail["code"] == "CONFLICTING_IDEMPOTENCY_PAYLOAD"
        _commit_record_resilient(
            store,
            request_id="req-echo",
            payload_hash="hash-a",
            receipt=receipt,
        )
    finally:
        store.close()
