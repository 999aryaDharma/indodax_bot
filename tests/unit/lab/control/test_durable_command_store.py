"""Unit tests for the durable SQLite production command store (GAP J2 / Task 3.1).

The store must survive close/reopen (receipts, proposals, idempotency, revision),
replay the same request-id without double effect, reject stale revisions with a
named reason, and never use cross-host WAL. Temp DB files only.
"""

from __future__ import annotations

import sqlite3
from pathlib import Path

import pytest

from indodax_lab.control.command_store import (
    DurableCommandStore,
    IdempotencyConflictError,
    StaleRevisionError,
)

RECEIPT_A = {
    "request_id": "req-001",
    "command_type": "pause-entry",
    "status": "APPLIED",
    "effective_revision": 2,
    "audit_event_id": "audit-000001",
}
PROPOSAL_A = {"proposal_id": "prop-1", "revision": 1, "proposal_hash": "abc"}


def test_receipts_proposals_idempotency_survive_reopen(tmp_path: Path) -> None:
    db = tmp_path / "commands.db"
    store = DurableCommandStore(db)
    assert store.get_revision() == 1
    new_rev = store.commit_applied(
        request_id="req-001",
        payload_hash="h1",
        receipt=RECEIPT_A,
        expected_revision=1,
    )
    assert new_rev == 2
    store.save_proposal("prop-1", PROPOSAL_A)
    store.set_entries_paused(True)
    store.close()

    reopened = DurableCommandStore(db)
    try:
        assert reopened.get_revision() == 2
        assert reopened.is_entries_paused() is True
        assert reopened.get_proposal("prop-1") == PROPOSAL_A
        replay = reopened.replay("req-001", "h1")
        assert replay == RECEIPT_A
    finally:
        reopened.close()


def test_same_request_id_replays_without_double_effect(tmp_path: Path) -> None:
    store = DurableCommandStore(tmp_path / "commands.db")
    try:
        first_rev = store.commit_applied(
            request_id="req-dup",
            payload_hash="h1",
            receipt=RECEIPT_A,
            expected_revision=1,
        )
        second = store.commit_applied(
            request_id="req-dup",
            payload_hash="h1",
            receipt={**RECEIPT_A, "audit_event_id": "audit-999999"},
            expected_revision=1,
        )
        assert second == first_rev
        assert store.replay("req-dup", "h1") == {
            **RECEIPT_A,
            "request_id": "req-dup",
            "effective_revision": first_rev,
        }
        assert store.get_revision() == first_rev
    finally:
        store.close()


def test_conflicting_payload_rejected_with_named_reason(tmp_path: Path) -> None:
    store = DurableCommandStore(tmp_path / "commands.db")
    try:
        store.commit_applied(
            request_id="req-c", payload_hash="h1", receipt=RECEIPT_A, expected_revision=1
        )
        with pytest.raises(IdempotencyConflictError, match="CONFLICTING_IDEMPOTENCY_PAYLOAD"):
            store.commit_applied(
                request_id="req-c",
                payload_hash="other-hash",
                receipt=RECEIPT_A,
                expected_revision=2,
            )
        with pytest.raises(IdempotencyConflictError, match="CONFLICTING_IDEMPOTENCY_PAYLOAD"):
            store.replay("req-c", "other-hash")
    finally:
        store.close()


def test_stale_revision_rejected_with_named_reason(tmp_path: Path) -> None:
    store = DurableCommandStore(tmp_path / "commands.db")
    try:
        with pytest.raises(StaleRevisionError, match="STALE_REVISION"):
            store.commit_applied(
                request_id="req-s", payload_hash="h", receipt=RECEIPT_A, expected_revision=99
            )
        assert store.replay("req-s", "h") is None
        assert store.get_revision() == 1
    finally:
        store.close()


def test_kill_mid_transaction_leaves_single_effect(tmp_path: Path) -> None:
    db = tmp_path / "commands.db"
    store = DurableCommandStore(db)
    try:
        store.arm_crash_after_claim(True)
        with pytest.raises(RuntimeError, match="SIMULATED_CRASH_MID_TRANSACTION"):
            store.commit_applied(
                request_id="req-kill",
                payload_hash="h1",
                receipt=RECEIPT_A,
                expected_revision=1,
            )
        store.arm_crash_after_claim(False)
        # The crashed attempt left no partial effect: revision and idempotency unchanged.
        assert store.get_revision() == 1
        assert store.replay("req-kill", "h1") is None
        # Retry applies exactly once; a second identical retry replays the same receipt.
        rev = store.commit_applied(
            request_id="req-kill", payload_hash="h1", receipt=RECEIPT_A, expected_revision=1
        )
        assert rev == 2
        assert store.get_revision() == 2
        assert store.commit_applied(
            request_id="req-kill", payload_hash="h1", receipt=RECEIPT_A, expected_revision=1
        ) == 2
    finally:
        store.close()


def test_no_cross_host_wal_mode(tmp_path: Path) -> None:
    db = tmp_path / "commands.db"
    store = DurableCommandStore(db)
    try:
        with sqlite3.connect(db) as conn:
            mode = conn.execute("PRAGMA journal_mode").fetchone()[0]
        assert mode.lower() == "delete"
        assert not list(tmp_path.glob("*-wal"))
        assert not list(tmp_path.glob("*-shm"))
    finally:
        store.close()
