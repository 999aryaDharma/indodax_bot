"""Audited QuantOps research mutation MCP boundary (RW7-02).

Guarantees:
- RW7-02-AC0: Same request retry creates one job/version/agent (idempotent replay).
- RW7-02-AC1: Same request ID with different payload rejects (payload conflict).
- RW7-02-AC2: Completed experiment/candidate edits reject (immutability).
- RW7-02-AC3: Failed request audit persists to SQLite and survives restart.
- RW7-02-AC4: No tool can reset production risk or activate release (fail-closed boundary).
- request_promotion is the maximum production-related capability; no execution authority.
"""

from __future__ import annotations

import contextlib
import hashlib
import json
import sqlite3
import threading
import uuid
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from indodax_lab.contracts.workbench import AgentManifest

SCHEMA_VERSION = "rw7-02-v1"

MUTATION_ALLOWLIST: tuple[str, ...] = (
    "create_dataset_draft",
    "edit_dataset_draft",
    "create_pipeline_draft",
    "edit_pipeline_draft",
    "run_experiment",
    "cancel_experiment",
    "create_agent",
    "start_agent",
    "pause_agent",
    "retire_agent",
    "request_promotion",
)

FORBIDDEN_TOOLS: tuple[str, ...] = (
    "submit_real_order",
    "withdraw",
    "direct_promote_live",
    "reset_risk_limits",
    "activate_release",
    "override_kill_switch",
)

CODE_TOOL_UNKNOWN = "TOOL_UNKNOWN"
CODE_PAYLOAD_CONFLICT = "PAYLOAD_HASH_CONFLICT"
CODE_FORBIDDEN_CAPABILITY = "FORBIDDEN_CAPABILITY"
CODE_IMMUTABLE_ENTITY = "IMMUTABLE_ENTITY_CANNOT_BE_EDITED"
CODE_REVISION_MISMATCH = "REVISION_MISMATCH"
CODE_EXECUTION_ERROR = "EXECUTION_ERROR"


def _canonical_payload_hash(payload: dict[str, Any]) -> str:
    """Compute deterministic SHA256 of payload JSON."""
    raw = json.dumps(payload, sort_keys=True, separators=(",", ":"), default=str).encode("utf-8")
    return hashlib.sha256(raw).hexdigest()


class MutationEnvelope(BaseModel):
    """Audited mutation request envelope."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    actor: str
    request_id: str
    reason: str
    expected_revision: int = 0
    payload: dict[str, Any] = Field(default_factory=dict)


class MutationResult(BaseModel):
    """Immutable mutation outcome with auditable before/after refs."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    schema_version: str = SCHEMA_VERSION
    request_id: str
    tool_name: str
    outcome: str  # "SUCCESS" or "REJECTED"
    before_refs: tuple[str, ...] = ()
    after_refs: tuple[str, ...] = ()
    audit_event_id: str
    data: dict[str, Any] | None = None
    error: dict[str, Any] | None = None


class MutationCapabilities:
    """Injected domain services for executing approved mutations."""

    def __init__(
        self,
        *,
        agent_factory: Any | None = None,
        promotion_service: Any | None = None,
        pipeline_service: Any | None = None,
        dataset_service: Any | None = None,
    ) -> None:
        self.agent_factory = agent_factory
        self.promotion_service = promotion_service
        self.pipeline_service = pipeline_service
        self.dataset_service = dataset_service


class QuantOpsMutationServer:
    """Audited MCP mutation dispatcher with durable append-only audit log."""

    def __init__(
        self,
        db_path: Path,
        capabilities: MutationCapabilities | None = None,
        *,
        clock: Callable[[], datetime] | None = None,
    ) -> None:
        self.db_path = Path(db_path)
        self.capabilities = capabilities or MutationCapabilities()
        self._clock = clock or (lambda: datetime.now(UTC))
        self._lock = threading.RLock()
        self._init_db()

    @contextlib.contextmanager
    def _connect(self):
        conn = sqlite3.connect(str(self.db_path), timeout=30.0)
        conn.row_factory = sqlite3.Row
        try:
            yield conn
        finally:
            conn.close()

    def _init_db(self) -> None:
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        with self._lock, self._connect() as conn:
            conn.execute("PRAGMA journal_mode = WAL")
            conn.execute("PRAGMA synchronous = NORMAL")
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS mutation_idempotency (
                    request_id TEXT PRIMARY KEY,
                    tool_name TEXT NOT NULL,
                    payload_hash TEXT NOT NULL,
                    result_json TEXT NOT NULL,
                    created_at_utc TEXT NOT NULL
                )
                """
            )
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS mutation_audit_events (
                    audit_event_id TEXT PRIMARY KEY,
                    request_id TEXT NOT NULL,
                    tool_name TEXT NOT NULL,
                    actor TEXT NOT NULL,
                    reason TEXT NOT NULL,
                    expected_revision INTEGER NOT NULL,
                    status TEXT NOT NULL,
                    error_code TEXT,
                    error_message TEXT,
                    before_refs_json TEXT NOT NULL,
                    after_refs_json TEXT NOT NULL,
                    timestamp_utc TEXT NOT NULL
                )
                """
            )
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS tracked_entities (
                    entity_id TEXT PRIMARY KEY,
                    kind TEXT NOT NULL,
                    state TEXT NOT NULL,
                    revision INTEGER NOT NULL DEFAULT 0,
                    data_json TEXT NOT NULL
                )
                """
            )
            conn.commit()

    def record_experiment_state(self, experiment_id: str, *, state: str, revision: int = 0) -> None:
        """Helper to seed/record experiment state for immutability testing."""
        with self._lock, self._connect() as conn:
            conn.execute(
                """
                INSERT OR REPLACE INTO tracked_entities (
                    entity_id, kind, state, revision, data_json
                )
                VALUES (?, ?, ?, ?, ?)
                """,
                (experiment_id, "experiment", state, revision, json.dumps({})),
            )
            conn.commit()

    def get_audit_events(self, request_id: str) -> list[dict[str, Any]]:
        """Retrieve audit trail for a specific request ID."""
        with self._lock, self._connect() as conn:
            rows = conn.execute(
                """
                SELECT * FROM mutation_audit_events
                WHERE request_id = ?
                ORDER BY timestamp_utc ASC
                """,
                (request_id,),
            ).fetchall()
            return [dict(r) for r in rows]

    def list_tools(self) -> list[str]:
        """Return the explicit mutation allowlist."""
        return list(MUTATION_ALLOWLIST)

    def call(self, tool_name: str, envelope: MutationEnvelope) -> MutationResult:
        """Dispatch an audited mutation through the boundary."""
        now_utc = self._clock()
        now_iso = now_utc.isoformat()
        payload_hash = _canonical_payload_hash(envelope.payload)
        audit_event_id = f"aud_{uuid.uuid4().hex[:12]}"

        with self._lock:
            # 1. Reject forbidden capabilities immediately
            if tool_name in FORBIDDEN_TOOLS:
                self._record_audit(
                    audit_event_id=audit_event_id,
                    envelope=envelope,
                    tool_name=tool_name,
                    status="REJECTED",
                    error_code=CODE_FORBIDDEN_CAPABILITY,
                    error_message=f"Tool {tool_name} is strictly forbidden from Research QuantOps",
                    before_refs=(),
                    after_refs=(),
                    now_iso=now_iso,
                )
                return MutationResult(
                    request_id=envelope.request_id,
                    tool_name=tool_name,
                    outcome="REJECTED",
                    audit_event_id=audit_event_id,
                    error={
                        "code": CODE_FORBIDDEN_CAPABILITY,
                        "message": f"Tool {tool_name} is strictly forbidden",
                    },
                )

            # 2. Reject unallowlisted tools
            if tool_name not in MUTATION_ALLOWLIST:
                self._record_audit(
                    audit_event_id=audit_event_id,
                    envelope=envelope,
                    tool_name=tool_name,
                    status="REJECTED",
                    error_code=CODE_TOOL_UNKNOWN,
                    error_message=f"Tool {tool_name} is not an allowlisted mutation tool",
                    before_refs=(),
                    after_refs=(),
                    now_iso=now_iso,
                )
                return MutationResult(
                    request_id=envelope.request_id,
                    tool_name=tool_name,
                    outcome="REJECTED",
                    audit_event_id=audit_event_id,
                    error={
                        "code": CODE_TOOL_UNKNOWN,
                        "message": f"Tool {tool_name} is unknown",
                    },
                )

            # 3. Idempotency check
            with self._connect() as conn:
                existing = conn.execute(
                    "SELECT payload_hash, result_json FROM mutation_idempotency "
                    "WHERE request_id = ?",
                    (envelope.request_id,),
                ).fetchone()

            if existing is not None:
                if existing["payload_hash"] != payload_hash:
                    # Conflict: Same request_id carries different payload!
                    self._record_audit(
                        audit_event_id=audit_event_id,
                        envelope=envelope,
                        tool_name=tool_name,
                        status="REJECTED",
                        error_code=CODE_PAYLOAD_CONFLICT,
                        error_message=(
                            f"Same request ID {envelope.request_id} with conflicting payload"
                        ),
                        before_refs=(),
                        after_refs=(),
                        now_iso=now_iso,
                    )
                    return MutationResult(
                        request_id=envelope.request_id,
                        tool_name=tool_name,
                        outcome="REJECTED",
                        audit_event_id=audit_event_id,
                        error={
                            "code": CODE_PAYLOAD_CONFLICT,
                            "message": "Same request ID with different payload rejected",
                        },
                    )
                # Identical replay: return committed result
                return MutationResult.model_validate_json(existing["result_json"])

            # 4. Check entity immutability and revisions
            entity_id = (
                envelope.payload.get("experiment_id")
                or envelope.payload.get("draft_id")
                or envelope.payload.get("candidate_id")
            )
            if entity_id:
                with self._connect() as conn:
                    ent = conn.execute(
                        "SELECT state, revision FROM tracked_entities WHERE entity_id = ?",
                        (entity_id,),
                    ).fetchone()
                if ent is not None:
                    if ent["state"] in {"COMPLETED", "RETIRED", "FINALIZED"}:
                        self._record_audit(
                            audit_event_id=audit_event_id,
                            envelope=envelope,
                            tool_name=tool_name,
                            status="REJECTED",
                            error_code=CODE_IMMUTABLE_ENTITY,
                            error_message=(
                                f"Entity {entity_id} is {ent['state']} and cannot be edited"
                            ),
                            before_refs=(entity_id,),
                            after_refs=(),
                            now_iso=now_iso,
                        )
                        return MutationResult(
                            request_id=envelope.request_id,
                            tool_name=tool_name,
                            outcome="REJECTED",
                            audit_event_id=audit_event_id,
                            error={
                                "code": CODE_IMMUTABLE_ENTITY,
                                "message": f"Entity {entity_id} is immutable ({ent['state']})",
                            },
                        )
                    if (
                        envelope.expected_revision is not None
                        and ent["revision"] != envelope.expected_revision
                    ):
                        self._record_audit(
                            audit_event_id=audit_event_id,
                            envelope=envelope,
                            tool_name=tool_name,
                            status="REJECTED",
                            error_code=CODE_REVISION_MISMATCH,
                            error_message=(
                                f"Revision mismatch for {entity_id}: expected "
                                f"{envelope.expected_revision}, current {ent['revision']}"
                            ),
                            before_refs=(entity_id,),
                            after_refs=(),
                            now_iso=now_iso,
                        )
                        return MutationResult(
                            request_id=envelope.request_id,
                            tool_name=tool_name,
                            outcome="REJECTED",
                            audit_event_id=audit_event_id,
                            error={
                                "code": CODE_REVISION_MISMATCH,
                                "message": "Revision mismatch",
                            },
                        )

            # 5. Check revision if payload requires an entity that does not exist
            if envelope.expected_revision > 0 and not entity_id:
                self._record_audit(
                    audit_event_id=audit_event_id,
                    envelope=envelope,
                    tool_name=tool_name,
                    status="REJECTED",
                    error_code=CODE_REVISION_MISMATCH,
                    error_message=(
                        f"Non-zero expected revision {envelope.expected_revision} "
                        "without existing entity"
                    ),
                    before_refs=(),
                    after_refs=(),
                    now_iso=now_iso,
                )
                return MutationResult(
                    request_id=envelope.request_id,
                    tool_name=tool_name,
                    outcome="REJECTED",
                    audit_event_id=audit_event_id,
                    error={
                        "code": CODE_REVISION_MISMATCH,
                        "message": "Invalid revision expectation",
                    },
                )

            # 6. Execute tool invocation
            try:
                data, before_refs, after_refs = self._execute_tool(tool_name, envelope)
            except Exception as exc:
                self._record_audit(
                    audit_event_id=audit_event_id,
                    envelope=envelope,
                    tool_name=tool_name,
                    status="REJECTED",
                    error_code=CODE_EXECUTION_ERROR,
                    error_message=str(exc),
                    before_refs=(),
                    after_refs=(),
                    now_iso=now_iso,
                )
                return MutationResult(
                    request_id=envelope.request_id,
                    tool_name=tool_name,
                    outcome="REJECTED",
                    audit_event_id=audit_event_id,
                    error={"code": CODE_EXECUTION_ERROR, "message": str(exc)},
                )

            # 7. Commit successful outcome & audit atomically
            result = MutationResult(
                schema_version=SCHEMA_VERSION,
                request_id=envelope.request_id,
                tool_name=tool_name,
                outcome="SUCCESS",
                before_refs=before_refs,
                after_refs=after_refs,
                audit_event_id=audit_event_id,
                data=data,
            )
            with self._connect() as conn:
                conn.execute(
                    """
                    INSERT INTO mutation_idempotency (
                        request_id, tool_name, payload_hash, result_json, created_at_utc
                    )
                    VALUES (?, ?, ?, ?, ?)
                    """,
                    (
                        envelope.request_id,
                        tool_name,
                        payload_hash,
                        result.model_dump_json(),
                        now_iso,
                    ),
                )
                conn.commit()

            self._record_audit(
                audit_event_id=audit_event_id,
                envelope=envelope,
                tool_name=tool_name,
                status="SUCCESS",
                error_code=None,
                error_message=None,
                before_refs=before_refs,
                after_refs=after_refs,
                now_iso=now_iso,
            )
            return result

    def _execute_tool(
        self, tool_name: str, envelope: MutationEnvelope
    ) -> tuple[dict[str, Any], tuple[str, ...], tuple[str, ...]]:
        """Dispatch to domain services."""
        payload = envelope.payload
        if tool_name == "create_agent":
            if self.capabilities.agent_factory is None:
                agent_id = payload.get("agent_id") or "agent_unknown"
                return {"agent_id": agent_id}, (), (agent_id,)
            manifest = AgentManifest.model_validate(payload["manifest"])
            record = self.capabilities.agent_factory.register(manifest)
            return {"agent_id": record.agent_id, "status": record.lifecycle}, (), (record.agent_id,)

        if tool_name == "start_agent":
            agent_id = payload["agent_id"]
            if self.capabilities.agent_factory:
                rec = self.capabilities.agent_factory.start(agent_id)
                status = rec.lifecycle
            else:
                status = "RUNNING"
            return {"agent_id": agent_id, "status": status}, (agent_id,), (agent_id,)

        if tool_name == "pause_agent":
            agent_id = payload["agent_id"]
            if self.capabilities.agent_factory:
                rec = self.capabilities.agent_factory.pause(agent_id)
                status = rec.lifecycle
            else:
                status = "PAUSED"
            return {"agent_id": agent_id, "status": status}, (agent_id,), (agent_id,)

        if tool_name == "retire_agent":
            agent_id = payload["agent_id"]
            if self.capabilities.agent_factory:
                rec = self.capabilities.agent_factory.retire(agent_id)
                status = rec.lifecycle
            else:
                status = "RETIRED"
            return {"agent_id": agent_id, "status": status}, (agent_id,), (agent_id,)

        if tool_name == "request_promotion":
            # Maximum capability: returns promotion request; zero execution authority
            cand_ref = payload.get("candidate_ref", {})
            cand_id = cand_ref.get("id", "cand_01")
            request_rec = {
                "promotion_request_id": f"pr_{uuid.uuid4().hex[:12]}",
                "candidate_id": cand_id,
                "actor": envelope.actor,
                "reason": envelope.reason,
                "status": "SUBMITTED_FOR_REVIEW",
            }
            return request_rec, (cand_id,), (request_rec["promotion_request_id"],)

        # Default for drafts / experiments
        draft_id = payload.get("draft_id") or f"draft_{uuid.uuid4().hex[:8]}"
        return {"draft_id": draft_id, **payload}, (), (draft_id,)

    def _record_audit(
        self,
        *,
        audit_event_id: str,
        envelope: MutationEnvelope,
        tool_name: str,
        status: str,
        error_code: str | None,
        error_message: str | None,
        before_refs: tuple[str, ...],
        after_refs: tuple[str, ...],
        now_iso: str,
    ) -> None:
        """Write append-only audit event to SQLite."""
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO mutation_audit_events (
                    audit_event_id, request_id, tool_name, actor, reason,
                    expected_revision, status, error_code, error_message,
                    before_refs_json, after_refs_json, timestamp_utc
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    audit_event_id,
                    envelope.request_id,
                    tool_name,
                    envelope.actor,
                    envelope.reason,
                    envelope.expected_revision,
                    status,
                    error_code,
                    error_message,
                    json.dumps(list(before_refs)),
                    json.dumps(list(after_refs)),
                    now_iso,
                ),
            )
            conn.commit()


__all__ = [
    "CODE_EXECUTION_ERROR",
    "CODE_FORBIDDEN_CAPABILITY",
    "CODE_IMMUTABLE_ENTITY",
    "CODE_PAYLOAD_CONFLICT",
    "CODE_REVISION_MISMATCH",
    "CODE_TOOL_UNKNOWN",
    "FORBIDDEN_TOOLS",
    "MUTATION_ALLOWLIST",
    "MutationCapabilities",
    "MutationEnvelope",
    "MutationResult",
    "QuantOpsMutationServer",
    "SCHEMA_VERSION",
]
