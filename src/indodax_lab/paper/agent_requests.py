"""Agent registry writes from the console, applied by the shadow feed (one writer per store).

On ASUS the shadow feed is the only writer of `<root>/agents`. The Research console can still
register, start, pause and retire agents: `QueuedAgentWrites` checks each request with reads only,
then leaves it as a file in `<root>/agents/requests/`. The feed process runs `apply_agent_requests`
at the start of every cycle. A file moves to `done/` or `failed/` (with the error), so every
request leaves a trace, and none is applied twice.
"""

from __future__ import annotations

import json
import logging
import os
import time
import uuid
from pathlib import Path
from typing import Any

from indodax_lab.contracts.identity import manifest_digest
from indodax_lab.contracts.workbench import AgentManifest
from indodax_lab.paper.agents import AgentError, AgentRecord

logger = logging.getLogger(__name__)

REQUESTS_DIR = "requests"
_OPS = ("register", "start", "pause", "retire")


def _write(inbox: Path, body: dict[str, Any]) -> str:
    inbox.mkdir(parents=True, exist_ok=True)
    # Arrival order is the name order (a register always applies before its start).
    name = f"{time.time_ns():020d}-{body['op']}-{uuid.uuid4().hex[:8]}.json"
    tmp = inbox / f".{name}"
    tmp.write_text(json.dumps(body), encoding="utf-8")
    os.replace(tmp, inbox / name)  # the feed never sees a half-written request
    return name


class QueuedAgentWrites:
    """An `AgentFactory` for the console: reads go through, writes become requests."""

    def __init__(self, factory: Any, inbox: Path) -> None:
        self._factory = factory
        self._inbox = Path(inbox)

    def __getattr__(self, name: str) -> Any:
        if name in ("recover",):  # rebuilds a halted store: only on the host, never queued
            raise AgentError("AGENT_RECOVER_ON_HOST_ONLY")
        return getattr(self._factory, name)

    def register(self, manifest: AgentManifest) -> AgentRecord:
        if any(r.namespace == manifest.namespace_id and r.agent_id != manifest.agent_id
               for r in self._factory.list_agents()):
            raise AgentError(f"AGENT_NAMESPACE_COLLISION:{manifest.namespace_id}")
        _write(self._inbox, {"op": "register", "manifest": manifest.model_dump(mode="json")})
        return AgentRecord(
            agent_id=manifest.agent_id, version=manifest.version,
            manifest_digest=manifest_digest(manifest), candidate_ref=manifest.candidate_ref,
            cohort_id=manifest.cohort_id, namespace=manifest.namespace_id,
            lifecycle="QUEUED", initial_cash=str(manifest.initial_virtual_cash),
        )

    def _pending_registration(self, agent_id: str, version: str) -> AgentRecord | None:
        for path in self._inbox.glob("*-register-*.json") if self._inbox.is_dir() else ():
            manifest = AgentManifest.model_validate(
                json.loads(path.read_text(encoding="utf-8"))["manifest"]
            )
            if (manifest.agent_id, manifest.version) == (agent_id, version):
                return AgentRecord(
                    agent_id=agent_id, version=version, manifest_digest=manifest_digest(manifest),
                    candidate_ref=manifest.candidate_ref, cohort_id=manifest.cohort_id,
                    namespace=manifest.namespace_id, lifecycle="QUEUED",
                )
        return None

    def _queue(self, op: str, agent_id: str, version: str) -> AgentRecord:
        # Register-then-start from the console: the start may follow a registration still queued
        # (requests apply in arrival order). Otherwise AGENT_NOT_FOUND stays a 404.
        record = self._pending_registration(agent_id, version) or self._factory.get(
            agent_id, version
        )
        _write(self._inbox, {"op": op, "agent_id": agent_id, "version": version})
        return record.model_copy(update={"lifecycle": f"{op.upper()}_QUEUED"})

    def start(self, agent_id: str, version: str = "v1") -> AgentRecord:
        return self._queue("start", agent_id, version)

    def pause(self, agent_id: str, version: str = "v1") -> AgentRecord:
        return self._queue("pause", agent_id, version)

    def retire(self, agent_id: str, version: str = "v1") -> AgentRecord:
        return self._queue("retire", agent_id, version)


def apply_agent_requests(factory: Any, inbox: Path) -> list[str]:
    """Apply queued requests in arrival order; returns `<file>:ok|<error>` per request."""
    inbox = Path(inbox)
    if not inbox.is_dir():
        return []
    results = []
    for path in sorted(inbox.glob("*.json")):
        try:
            body = json.loads(path.read_text(encoding="utf-8"))
            if body.get("op") not in _OPS:
                raise ValueError(f"AGENT_REQUEST_OP_UNKNOWN:{body.get('op')}")
            if body["op"] == "register":
                factory.register(AgentManifest.model_validate(body["manifest"]))
            else:
                getattr(factory, body["op"])(body["agent_id"], body["version"])
            outcome, folder = "ok", "done"
        except Exception as exc:  # noqa: BLE001 - one bad request never stops the feed
            outcome, folder = f"{type(exc).__name__}:{exc}", "failed"
            logger.warning("agent request %s failed: %s", path.name, outcome)
        (inbox / folder).mkdir(exist_ok=True)
        target = inbox / folder / path.name
        if folder == "failed":
            target.with_suffix(".error").write_text(outcome, encoding="utf-8")
        os.replace(path, target)
        results.append(f"{path.name}:{outcome}")
    return results


class RequestApplyingFactory:
    """The feed's factory: pending console requests are applied before each pair's agents run."""

    def __init__(self, factory: Any, inbox: Path) -> None:
        self._factory = factory
        self._inbox = Path(inbox)

    def __getattr__(self, name: str) -> Any:
        return getattr(self._factory, name)

    def agents_for_feed(self, identity: str) -> list[Any]:
        for line in apply_agent_requests(self._factory, self._inbox):
            logger.info("agent request %s", line)
        return self._factory.agents_for_feed(identity)
