"""Secret-free audit records for Production API authorization decisions."""

from __future__ import annotations

import json
import logging
from datetime import UTC, datetime
from typing import Any

from indodax_lab.api.auth import ActorClass
from indodax_lab.api.capabilities import Capability

logger = logging.getLogger("indodax_lab.api.audit")
POLICY_REVISION = "api-03-policy-v1"


def record_access_decision(
    *,
    request_id: str,
    actor_class: ActorClass,
    capability: Capability,
    decision: str,
    reason: str,
) -> None:
    record = {
        "actor_class": actor_class.value,
        "capability": capability.value,
        "decision": decision,
        "reason": reason,
        "request_id": request_id,
        "resource": "production/*",
        "source_revision": POLICY_REVISION,
        "timestamp": datetime.now(UTC).isoformat().replace("+00:00", "Z"),
    }
    logger.info(json.dumps(record, sort_keys=True, separators=(",", ":")))


class CommandAuditError(RuntimeError):
    """Raised when command audit logging fails."""


def record_command_audit(
    *,
    request_id: str,
    actor: str,
    actor_class: str,
    command_type: str,
    status: str,
    reason: str,
    expected_revision: int | str,
    effective_revision: int | str | None = None,
    payload_hash: str | None = None,
    details: dict[str, Any] | None = None,
    audit_event_id: str | None = None,
    audit_sink: Any = None,
) -> str:
    """Durably record command audit; fail-closed if persistence fails."""
    rich_event_id: str | None = None
    if audit_sink is not None and callable(getattr(audit_sink, "record", None)):
        # A durable store takes the full event; failing to persist it must block the command.
        try:
            rich_event_id = audit_sink.record(
                {
                    "request_id": request_id,
                    "actor": actor,
                    "actor_class": actor_class,
                    "command_type": command_type,
                    "status": status,
                    "reason": reason,
                    "expected_revision": expected_revision,
                    "effective_revision": effective_revision,
                    "payload_hash": payload_hash,
                    "resource": f"production/commands/{command_type}",
                    "details": details or {},
                }
            )
        except Exception as e:
            raise CommandAuditError(f"AUDIT_SINK_FAILURE: {e}") from e
    elif audit_sink is not None:
        if callable(audit_sink):
            try:
                audit_sink(
                    request_id=request_id,
                    command_type=command_type,
                    status=status,
                    reason=reason,
                )
            except Exception as e:
                raise CommandAuditError(f"AUDIT_SINK_FAILURE: {e}") from e

    import uuid

    event_id = audit_event_id or rich_event_id or f"audit-cmd-{uuid.uuid4().hex[:12]}"
    record = {
        "event_id": event_id,
        "actor": actor,
        "actor_class": actor_class,
        "command_type": command_type,
        "status": status,
        "reason": reason,
        "expected_revision": expected_revision,
        "effective_revision": effective_revision,
        "payload_hash": payload_hash,
        "request_id": request_id,
        "resource": f"production/commands/{command_type}",
        "source_revision": POLICY_REVISION,
        "timestamp": datetime.now(UTC).isoformat().replace("+00:00", "Z"),
        "details": details or {},
    }
    logger.info(json.dumps(record, sort_keys=True, separators=(",", ":"), default=str))
    return event_id
