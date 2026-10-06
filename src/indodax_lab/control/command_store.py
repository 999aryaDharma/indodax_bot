"""Durable SQLite command store for guarded Production commands (GAP J2).

Receipts, proposals, idempotency keys, the revision fence and the entries-paused
flag survive close/reopen from a local file. One writer: a single connection
guarded by a lock, explicit ``journal_mode=DELETE`` (never cross-host WAL) and
``synchronous=FULL``. Each mutating commit runs in one SQLite transaction, so a
kill mid-transaction rolls back to exactly one effect on retry.

The store keeps plain JSON-serializable dicts on purpose: the control layer
never imports API contracts. The router serializes receipts at its boundary.
"""

from __future__ import annotations

import json
import sqlite3
import threading
from pathlib import Path
from typing import Any


class StaleRevisionError(ValueError):
    """Named fence failure: expected revision does not match current state."""


class IdempotencyConflictError(ValueError):
    """Named replay failure: same request_id with a different payload hash."""


_SCHEMA = """
CREATE TABLE IF NOT EXISTS meta (key TEXT PRIMARY KEY, value TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS idempotency (
    request_id TEXT PRIMARY KEY,
    payload_hash TEXT NOT NULL,
    receipt_json TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS proposals (
    proposal_id TEXT PRIMARY KEY,
    data_json TEXT NOT NULL
);
"""


class DurableCommandStore:
    """Thread-safe, file-durable store for command receipts and proposals."""

    def __init__(self, path: Path | str | None = None) -> None:
        self.path = Path(path) if path is not None else None
        if self.path is not None:
            self.path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        self._conn = sqlite3.connect(
            str(self.path) if self.path is not None else ":memory:",
            timeout=5.0,
            check_same_thread=False,
            isolation_level=None,
        )
        self._conn.row_factory = sqlite3.Row
        with self._lock:
            self._conn.execute("PRAGMA journal_mode=DELETE")
            self._conn.execute("PRAGMA synchronous=FULL")
            self._conn.execute("PRAGMA foreign_keys=ON")
            self._conn.executescript(_SCHEMA)
            if self._conn.execute("SELECT value FROM meta WHERE key='revision'").fetchone() is None:
                self._conn.execute(
                    "INSERT INTO meta (key, value) VALUES ('revision', '1'),"
                    " ('entries_paused', '0')"
                )
        self._crash_after_claim = False

    @property
    def is_durable(self) -> bool:
        """True only for file-backed stores; memory stores do not survive restart."""
        return self.path is not None

    def arm_crash_after_claim(self, armed: bool) -> None:
        """Test hook: raise inside the commit transaction to simulate a mid-write kill."""
        with self._lock:
            self._crash_after_claim = armed

    # -- reads ------------------------------------------------------------------
    def get_revision(self) -> int:
        with self._lock:
            row = self._conn.execute("SELECT value FROM meta WHERE key='revision'").fetchone()
        return int(row["value"])

    def is_entries_paused(self) -> bool:
        with self._lock:
            row = self._conn.execute(
                "SELECT value FROM meta WHERE key='entries_paused'"
            ).fetchone()
        return row["value"] == "1"

    def replay(self, request_id: str, payload_hash: str) -> dict[str, Any] | None:
        """Return the stored receipt for an identical replay, else None.

        Raises IdempotencyConflictError when the request_id exists with another hash.
        """
        with self._lock:
            row = self._conn.execute(
                "SELECT payload_hash, receipt_json FROM idempotency WHERE request_id=?",
                (request_id,),
            ).fetchone()
        if row is None:
            return None
        if row["payload_hash"] != payload_hash:
            raise IdempotencyConflictError("CONFLICTING_IDEMPOTENCY_PAYLOAD")
        return json.loads(row["receipt_json"])

    def get_proposal(self, proposal_id: str) -> dict[str, Any] | None:
        with self._lock:
            row = self._conn.execute(
                "SELECT data_json FROM proposals WHERE proposal_id=?", (proposal_id,)
            ).fetchone()
        return json.loads(row["data_json"]) if row is not None else None

    def get_receipt(self, request_id: str) -> dict[str, Any] | None:
        """Public reader for the stored receipt of one idempotent request."""
        with self._lock:
            row = self._conn.execute(
                "SELECT receipt_json FROM idempotency WHERE request_id=?",
                (request_id,),
            ).fetchone()
        return json.loads(row["receipt_json"]) if row is not None else None

    def get_payload_hash(self, request_id: str) -> str | None:
        """Public reader for the stored payload hash of one idempotent request."""
        with self._lock:
            row = self._conn.execute(
                "SELECT payload_hash FROM idempotency WHERE request_id=?",
                (request_id,),
            ).fetchone()
        return str(row["payload_hash"]) if row is not None else None

    # -- atomic commits ----------------------------------------------------------
    def commit_applied(
        self,
        *,
        request_id: str,
        payload_hash: str,
        receipt: dict[str, Any],
        expected_revision: int,
        meta_updates: dict[str, str] | None = None,
    ) -> int:
        """Claim idempotency and bump the revision in one transaction.

        Returns the existing revision on identical replay (no double effect).
        Raises IdempotencyConflictError on payload mismatch, StaleRevisionError
        when expected_revision no longer matches current state. `meta_updates`
        applies extra meta keys atomically with the commit.
        """
        with self._lock:
            self._conn.execute("BEGIN IMMEDIATE")
            try:
                existing = self._conn.execute(
                    "SELECT payload_hash, receipt_json FROM idempotency WHERE request_id=?",
                    (request_id,),
                ).fetchone()
                if existing is not None:
                    if existing["payload_hash"] != payload_hash:
                        raise IdempotencyConflictError("CONFLICTING_IDEMPOTENCY_PAYLOAD")
                    self._conn.execute("ROLLBACK")
                    return int(json.loads(existing["receipt_json"])["effective_revision"])
                current = int(
                    self._conn.execute(
                        "SELECT value FROM meta WHERE key='revision'"
                    ).fetchone()["value"]
                )
                if expected_revision != current:
                    raise StaleRevisionError(
                        f"STALE_REVISION: expected {expected_revision} != current {current}"
                    )
                if self._crash_after_claim:
                    raise RuntimeError("SIMULATED_CRASH_MID_TRANSACTION")
                new_rev = current + 1
                committed = {
                    **receipt,
                    "request_id": request_id,
                    "effective_revision": new_rev,
                }
                self._conn.execute("UPDATE meta SET value=? WHERE key='revision'", (str(new_rev),))
                for key, value in (meta_updates or {}).items():
                    self._conn.execute(
                        "INSERT INTO meta (key, value) VALUES (?, ?)"
                        " ON CONFLICT(key) DO UPDATE SET value=excluded.value",
                        (key, value),
                    )
                self._conn.execute(
                    "INSERT INTO idempotency (request_id, payload_hash, receipt_json)"
                    " VALUES (?, ?, ?)",
                    (request_id, payload_hash, json.dumps(committed, sort_keys=True, default=str)),
                )
                self._conn.execute("COMMIT")
                return new_rev
            except Exception:
                try:
                    self._conn.execute("ROLLBACK")
                except sqlite3.Error:
                    pass
                raise

    def commit_record(
        self,
        *,
        request_id: str,
        payload_hash: str,
        receipt: dict[str, Any],
        expected_revision: int,
        proposal_id: str | None = None,
        proposal: dict[str, Any] | None = None,
    ) -> int:
        """Record a non-bumping receipt (plus optional proposal) in one transaction.

        Same replay/conflict/fencing semantics as commit_applied, but the revision
        fence is echoed, not incremented (proposals, rejections, blocked replies).
        """
        with self._lock:
            self._conn.execute("BEGIN IMMEDIATE")
            try:
                existing = self._conn.execute(
                    "SELECT payload_hash, receipt_json FROM idempotency WHERE request_id=?",
                    (request_id,),
                ).fetchone()
                if existing is not None:
                    if existing["payload_hash"] != payload_hash:
                        raise IdempotencyConflictError("CONFLICTING_IDEMPOTENCY_PAYLOAD")
                    self._conn.execute("ROLLBACK")
                    return int(json.loads(existing["receipt_json"])["effective_revision"])
                current = int(
                    self._conn.execute(
                        "SELECT value FROM meta WHERE key='revision'"
                    ).fetchone()["value"]
                )
                if expected_revision != current:
                    raise StaleRevisionError(
                        f"STALE_REVISION: expected {expected_revision} != current {current}"
                    )
                if self._crash_after_claim:
                    raise RuntimeError("SIMULATED_CRASH_MID_TRANSACTION")
                committed = {
                    **receipt,
                    "request_id": request_id,
                    "effective_revision": current,
                }
                if proposal_id is not None and proposal is not None:
                    self._conn.execute(
                        "INSERT OR REPLACE INTO proposals (proposal_id, data_json)"
                        " VALUES (?, ?)",
                        (proposal_id, json.dumps(proposal, sort_keys=True, default=str)),
                    )
                self._conn.execute(
                    "INSERT INTO idempotency (request_id, payload_hash, receipt_json)"
                    " VALUES (?, ?, ?)",
                    (request_id, payload_hash, json.dumps(committed, sort_keys=True, default=str)),
                )
                self._conn.execute("COMMIT")
                return current
            except Exception:
                try:
                    self._conn.execute("ROLLBACK")
                except sqlite3.Error:
                    pass
                raise

    def save_proposal(self, proposal_id: str, data: dict[str, Any]) -> None:
        with self._lock:
            self._conn.execute(
                "INSERT OR REPLACE INTO proposals (proposal_id, data_json) VALUES (?, ?)",
                (proposal_id, json.dumps(data, sort_keys=True, default=str)),
            )
            self._conn.commit()

    def set_entries_paused(self, paused: bool) -> None:
        with self._lock:
            self._conn.execute(
                "UPDATE meta SET value=? WHERE key='entries_paused'",
                ("1" if paused else "0",),
            )
            self._conn.commit()

    def close(self) -> None:
        with self._lock:
            self._conn.commit()
            self._conn.close()


__all__ = [
    "DurableCommandStore",
    "IdempotencyConflictError",
    "StaleRevisionError",
]
