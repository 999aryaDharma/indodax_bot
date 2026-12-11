"""Isolated GET-only System application. No external owners are discovered."""

from __future__ import annotations

import os
import platform
import time
import uuid
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime

from fastapi import FastAPI, HTTPException, Request

from indodax_lab.api.contracts.common import ApiEnvelope, Provenance
from indodax_lab.api.contracts.production import ResourceEvidence
from indodax_lab.security.redaction import redact_text

PAGE_SOURCES = {
    "overview": (
        "local.host",
        "production.market-data",
        "research.market-data",
        "local.backup",
        "local.clock",
    ),
    "market-data": ("production.market-data", "research.market-data"),
    "infrastructure": ("local.infrastructure", "local.host", "local.backup", "local.clock"),
    "logs": ("local.logs",),
    "audit": ("local.audit",),
    "settings": ("local.settings",),
    "notifications": ("local.notifications",),
    "shadow": ("research.shadow-health",),
}
READABLE = {
    "local.host",
    "local.backup",
    "local.clock",
    "local.infrastructure",
    "local.logs",
    "local.audit",
    "local.settings",
    "local.notifications",
    "production.market-data",
    "research.market-data",
    "research.shadow-health",
}
SETTINGS = {"log_level", "timezone", "environment", "api_version"}


@dataclass(frozen=True)
class SourceSnapshot:
    source: str
    revision: str
    observed_at: datetime
    items: Sequence[Mapping[str, str]]


def create_system_app(
    readers: Mapping[str, Callable[[], SourceSnapshot]] | None = None,
    *,
    secrets: Sequence[str] = (),
) -> FastAPI:
    owners = dict(readers or {})
    secrets = tuple(secrets)
    if set(owners) - READABLE or any(not callable(reader) for reader in owners.values()):
        raise ValueError("Unsupported System read owner")
    app = FastAPI(openapi_url=None, docs_url=None, redoc_url=None)
    started = time.monotonic()
    revision = uuid.uuid4().hex

    def clean(value: str) -> str:
        return redact_text(value, secrets)[:2048]

    def source_view(source: str, limit: int, offset: int, text_filter: str):
        evidence = {
            "status": "UNAVAILABLE",
            "source": source,
            "source_revision": None,
            "as_of": None,
            "source_updated_at": None,
            "freshness": "UNKNOWN",
            "reason": "SOURCE_UNCONFIGURED",
        }
        view = {"evidence": evidence, "items": [], "next_cursor": None}
        if source not in owners:
            return view
        try:
            snapshot = owners[source]()
        except Exception:
            evidence["reason"] = "SOURCE_FAILED"
            return view
        try:
            now = datetime.now(UTC)
            if not isinstance(snapshot, SourceSnapshot):
                raise ValueError
            if snapshot.source != source:
                evidence["reason"] = "SOURCE_NAMESPACE_MISMATCH"
                return view
            observed = snapshot.observed_at
            if (
                not isinstance(observed, datetime)
                or observed.utcoffset() is None
                or not isinstance(snapshot.revision, str)
                or not snapshot.revision.strip()
                or len(snapshot.revision) > 128
                or not isinstance(snapshot.items, (list, tuple))
                or len(snapshot.items) > 1000
            ):
                raise ValueError
            age = (now - observed).total_seconds()
            if age < 0:
                raise ValueError
            observed = observed.astimezone(UTC)
            evidence.update(
                source_revision=clean(snapshot.revision),
                as_of=observed.isoformat(),
                source_updated_at=observed.isoformat(),
            )
            if age > 60:
                evidence.update(reason="SOURCE_STALE", freshness="STALE")
                return view
            items = []
            for item in snapshot.items:
                if (
                    not isinstance(item, Mapping)
                    or set(item) - {"id", "label", "text", "detail"}
                    or not all(isinstance(item.get(key), str) for key in ("id", "label", "text"))
                    or not item["id"]
                    or len(item["id"]) > 128
                    or ("detail" in item and not isinstance(item["detail"], str))
                    or any(len(value) > 65536 for value in item.values() if isinstance(value, str))
                ):
                    raise ValueError
                if source == "local.settings" and item["id"] not in SETTINGS:
                    continue
                safe = {key: clean(value) for key, value in item.items()}
                if not text_filter or text_filter.casefold() in " ".join(safe.values()).casefold():
                    items.append(safe)
            if len({item["id"] for item in items}) != len(items):
                raise ValueError
            evidence.update(status="AVAILABLE", freshness="FRESH", reason=None)
            view["items"] = items[offset : offset + limit]
            view["next_cursor"] = str(offset + limit) if offset + limit < len(items) else None
            return view
        except Exception:
            evidence.update(
                reason="SOURCE_INVALID",
                source_revision=None,
                as_of=None,
                source_updated_at=None,
                freshness="UNKNOWN",
            )
            return view

    def read(page: str, request: Request):
        params = request.query_params
        if set(params) - {"limit", "cursor", "filter"} or any(
            len(params.getlist(k)) > 1 for k in params
        ):
            raise HTTPException(422, "Unsupported System query")
        try:
            raw_limit = params.get("limit", "50")
            if not raw_limit.isascii() or not raw_limit.isdigit() or len(raw_limit) > 3:
                raise ValueError
            limit = int(raw_limit)
            cursor = params.get("cursor", "0")
            if not cursor.isascii() or not cursor.isdigit() or len(cursor) > 5:
                raise ValueError
            offset = int(cursor)
            text_filter = params.get("filter", "")
            if not 1 <= limit <= 100 or offset > 10000 or len(text_filter) > 128:
                raise ValueError
        except ValueError:
            raise HTTPException(422, "Invalid System query") from None
        sources = [source_view(source, limit, offset, text_filter) for source in PAGE_SOURCES[page]]
        now = datetime.now(UTC)
        for source in sources:
            evidence = source["evidence"]
            if (
                evidence["status"] == "AVAILABLE"
                and (now - datetime.fromisoformat(evidence["as_of"])).total_seconds() > 60
            ):
                evidence.update(status="UNAVAILABLE", freshness="STALE", reason="SOURCE_STALE")
                source.update(items=[], next_cursor=None)
            source["evidence"] = ResourceEvidence.model_validate(source["evidence"]).model_dump(
                mode="json"
            )
        process = (
            {
                "scope": "local-api-process",
                "pid": os.getpid(),
                "python_version": platform.python_version(),
                "uptime_seconds": time.monotonic() - started,
            }
            if page in {"overview", "infrastructure"}
            else None
        )
        available = sum(s["evidence"]["status"] == "AVAILABLE" for s in sources)
        status = (
            "PARTIAL"
            if process or 0 < available < len(sources)
            else "UNAVAILABLE"
            if not available
            else "AVAILABLE"
            if any(s["items"] for s in sources)
            else "EMPTY"
        )
        return ApiEnvelope(
            request_id=uuid.uuid4().hex,
            as_of=now,
            source_revision=revision,
            status=status,
            provenance=Provenance(source="local.system-api", revision=revision),
            data={"page": page, "process": process, "sources": sources},
        )

    def endpoint(page: str):
        def get(request: Request):
            return read(page, request)

        return get

    for page in PAGE_SOURCES:
        app.add_api_route(f"/api/v1/system/{page}", endpoint(page), methods=["GET"])
    return app
