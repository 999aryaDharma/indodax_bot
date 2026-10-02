"""Durable, append-only, hash-chained audit log for operator commands and system actions.

Each entry stores the hash of its predecessor, so an edit or deletion anywhere in the chain is
detected when the chain is verified. The hash is an integrity check against tampering, not a
signature and not proof of who wrote the database.
"""

from __future__ import annotations

import hashlib
import json
import sqlite3
import threading
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

GENESIS = "0" * 64
SOURCE = "console.audit_log"
RESULT_BY_STATUS = {"APPLIED": "OK", "ACCEPTED": "OK", "BLOCKED": "BLOCKED", "REJECTED": "BLOCKED"}


@dataclass(frozen=True)
class AuditEntry:
    seq: int
    at: datetime
    actor: str
    actor_class: str
    action: str
    resource: str
    reason: str
    result: str
    correlation_id: str | None
    source: str
    details: Mapping[str, Any]
    entry_hash: str


def _digest(prev: str, fields: Mapping[str, Any]) -> str:
    canonical = json.dumps(fields, sort_keys=True, separators=(",", ":"), default=str)
    return hashlib.sha256(f"{prev}|{canonical}".encode()).hexdigest()


class AuditLogStore:
    def __init__(self, path: Path) -> None:
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.Lock()
        with self._connect() as conn:
            conn.execute(
                "CREATE TABLE IF NOT EXISTS audit_log ("
                "seq INTEGER PRIMARY KEY AUTOINCREMENT, at_utc TEXT NOT NULL, actor TEXT NOT NULL,"
                " actor_class TEXT NOT NULL, action TEXT NOT NULL, resource TEXT NOT NULL,"
                " reason TEXT NOT NULL, result TEXT NOT NULL, correlation_id TEXT,"
                " source TEXT NOT NULL, details_json TEXT NOT NULL, prev_hash TEXT NOT NULL,"
                " entry_hash TEXT NOT NULL)"
            )

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.path, timeout=5.0)
        conn.row_factory = sqlite3.Row
        return conn

    # -- writes -----------------------------------------------------------------------------
    def append(
        self,
        *,
        actor: str,
        actor_class: str,
        action: str,
        resource: str,
        reason: str,
        result: str = "OK",
        correlation_id: str | None = None,
        source: str = "console",
        details: Mapping[str, Any] | None = None,
        at: datetime | None = None,
    ) -> str:
        """Append one entry and return its event id. Raises on any persistence failure."""
        moment = (at or datetime.now(UTC)).astimezone(UTC).isoformat()
        details_json = json.dumps(dict(details or {}), sort_keys=True, default=str)
        with self._lock, self._connect() as conn:
            last = conn.execute(
                "SELECT entry_hash FROM audit_log ORDER BY seq DESC LIMIT 1"
            ).fetchone()
            prev = last["entry_hash"] if last else GENESIS
            fields = {
                "at": moment,
                "actor": actor,
                "actor_class": actor_class,
                "action": action,
                "resource": resource,
                "reason": reason,
                "result": result,
                "correlation_id": correlation_id,
                "source": source,
                "details": details_json,
            }
            cursor = conn.execute(
                "INSERT INTO audit_log (at_utc, actor, actor_class, action, resource, reason,"
                " result, correlation_id, source, details_json, prev_hash, entry_hash)"
                " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    moment,
                    actor,
                    actor_class,
                    action,
                    resource,
                    reason,
                    result,
                    correlation_id,
                    source,
                    details_json,
                    prev,
                    _digest(prev, fields),
                ),
            )
            return f"audit-{int(cursor.lastrowid):06d}"

    def record(self, event: Mapping[str, Any]) -> str:
        """Rich sink used by `record_command_audit`: one operator command decision."""
        status = str(event.get("status", ""))
        return self.append(
            actor=str(event.get("actor", "unknown")),
            actor_class=str(event.get("actor_class", "unknown")),
            action=str(event.get("command_type", "UNKNOWN"))
            .upper()
            .replace("/", "_")
            .replace("-", "_"),
            resource=str(event.get("resource", "production/commands")),
            reason=str(event.get("reason", "")),
            result=RESULT_BY_STATUS.get(status, "FAILED"),
            correlation_id=event.get("request_id"),
            source="production-api",
            details={
                "status": status,
                "expected_revision": event.get("expected_revision"),
                "effective_revision": event.get("effective_revision"),
                "payload_hash": event.get("payload_hash"),
                **dict(event.get("details") or {}),
            },
        )

    # -- reads ------------------------------------------------------------------------------
    @staticmethod
    def _entry(row: sqlite3.Row) -> AuditEntry:
        return AuditEntry(
            seq=int(row["seq"]),
            at=datetime.fromisoformat(row["at_utc"]),
            actor=row["actor"],
            actor_class=row["actor_class"],
            action=row["action"],
            resource=row["resource"],
            reason=row["reason"],
            result=row["result"],
            correlation_id=row["correlation_id"],
            source=row["source"],
            details=json.loads(row["details_json"]),
            entry_hash=row["entry_hash"],
        )

    def entries(
        self,
        *,
        limit: int = 50,
        offset: int = 0,
        since: datetime | None = None,
        actor: str | None = None,
        action: str | None = None,
        result: str | None = None,
    ) -> tuple[list[AuditEntry], int]:
        clauses, params = ["1=1"], []
        if since is not None:
            clauses.append("at_utc >= ?")
            params.append(since.isoformat())
        if actor:
            clauses.append("actor = ?")
            params.append(actor)
        if action:
            clauses.append("action = ?")
            params.append(action)
        if result:
            clauses.append("result = ?")
            params.append(result)
        where = " AND ".join(clauses)
        with self._lock, self._connect() as conn:
            total = conn.execute(
                f"SELECT COUNT(*) AS n FROM audit_log WHERE {where}", params
            ).fetchone()["n"]
            rows = conn.execute(
                f"SELECT * FROM audit_log WHERE {where} ORDER BY seq DESC LIMIT ? OFFSET ?",
                [*params, limit, offset],
            ).fetchall()
        return [self._entry(row) for row in rows], int(total)

    def distinct(self, column: str) -> list[str]:
        if column not in {"actor", "action", "result"}:
            raise ValueError("COLUMN_NOT_FILTERABLE")
        with self._lock, self._connect() as conn:
            rows = conn.execute(
                f"SELECT DISTINCT {column} AS v FROM audit_log ORDER BY v"
            ).fetchall()
        return [row["v"] for row in rows]

    def summary(self, since: datetime) -> dict[str, int]:
        with self._lock, self._connect() as conn:
            rows = conn.execute(
                "SELECT actor_class, result, COUNT(*) AS n FROM audit_log WHERE at_utc >= ?"
                " GROUP BY actor_class, result",
                (since.isoformat(),),
            ).fetchall()
        total = sum(row["n"] for row in rows)
        operator = sum(row["n"] for row in rows if row["actor_class"] == "operator")
        failed = sum(row["n"] for row in rows if row["result"] == "FAILED")
        return {
            "entries": total,
            "operator": operator,
            "system": total - operator,
            "failed": failed,
        }

    def verify_chain(self) -> tuple[bool, int, int | None]:
        """(intact, entries checked, first broken seq). Reads every row in order."""
        with self._lock, self._connect() as conn:
            rows = conn.execute("SELECT * FROM audit_log ORDER BY seq").fetchall()
        prev = GENESIS
        for row in rows:
            fields = {
                "at": row["at_utc"],
                "actor": row["actor"],
                "actor_class": row["actor_class"],
                "action": row["action"],
                "resource": row["resource"],
                "reason": row["reason"],
                "result": row["result"],
                "correlation_id": row["correlation_id"],
                "source": row["source"],
                "details": row["details_json"],
            }
            if row["prev_hash"] != prev or row["entry_hash"] != _digest(prev, fields):
                return False, len(rows), int(row["seq"])
            prev = row["entry_hash"]
        return True, len(rows), None

    def last_event(self) -> AuditEntry | None:
        items, _ = self.entries(limit=1)
        return items[0] if items else None

    def window(self, hours: int) -> datetime:
        return datetime.now(UTC) - timedelta(hours=hours)


def audit_log_reader(store: AuditLogStore):
    """`audit_reader` for the read service: the newest entry, under the owner's source name."""
    from indodax_lab.api.contracts.production import AuditView, ResourceEvidence

    def read() -> AuditView:
        now = datetime.now(UTC)
        last = store.last_event()
        if last is None:
            return AuditView(
                evidence=ResourceEvidence(
                    status="UNAVAILABLE", source="production.audit", reason="NO_AUDIT_ENTRIES_YET"
                )
            )
        return AuditView(
            evidence=ResourceEvidence(
                status="AVAILABLE",
                source="production.audit",
                source_revision=str(last.seq),
                as_of=now,
                source_updated_at=now,
                freshness="FRESH",
            ),
            last_event={
                "event_id": f"audit-{last.seq:06d}",
                "kind": last.action,
                "actor": last.actor,
                "result": last.result,
                "at": last.at.isoformat(),
            },
        )

    return read
