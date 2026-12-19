"""Read-only valuation, equity-history and risk-limit routes."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Annotated, Any

from fastapi import APIRouter, Depends, HTTPException, Query, Request

from indodax_lab.api.auth import ensure_request_id
from indodax_lab.api.contracts.common import ApiEnvelope, Provenance
from indodax_lab.api.contracts.production import (
    AuditEntryView,
    AuditLogView,
    IncidentsView,
    LedgerView,
    ReadinessView,
    ReconCheckView,
    ReconDetailView,
    ReleaseDetailView,
    ResourceEvidence,
)
from indodax_lab.api.dependencies import require_production_read
from indodax_lab.api.services.audit_log import SOURCE as AUDIT_SOURCE
from indodax_lab.api.services.incidents import SOURCE as INCIDENT_SOURCE
from indodax_lab.api.services.incidents import build_incidents_view
from indodax_lab.api.services.ledger_view import SOURCE as LEDGER_SOURCE
from indodax_lab.api.services.observed_reconciliation import build_detail
from indodax_lab.api.services.production_insight import RANGES, ProductionInsightService
from indodax_lab.api.services.readiness import SOURCE as READINESS_SOURCE
from indodax_lab.api.services.readiness import build_readiness
from indodax_lab.api.services.release_registry import SOURCE as RELEASE_SOURCE
from indodax_lab.api.services.release_registry import build_release_detail

router = APIRouter(prefix="/api/v1/production", tags=["production"])
Policy = Annotated[Any, Depends(require_production_read)]


def _insight(request: Request) -> ProductionInsightService:
    service = getattr(request.app.state, "insight_service", None)
    if not isinstance(service, ProductionInsightService):
        raise HTTPException(status_code=503, detail={"code": "INSIGHT_SERVICE_UNAVAILABLE"})
    return service


def _envelope(request: Request, data: Any, source: str) -> dict[str, Any]:
    # PARTIAL stays PARTIAL: one unpriced coin must not hide every mark and limit that is known.
    status = data.evidence.status if data.evidence.status != "UNKNOWN" else "UNAVAILABLE"
    revision = data.evidence.source_revision or "unversioned"
    return ApiEnvelope(
        request_id=ensure_request_id(request),
        as_of=datetime.now(UTC),
        source_revision=revision,
        status=status,
        data=data,
        provenance=Provenance(source=source, revision=revision),
    ).model_dump(mode="json")


@router.get("/reconciliation/detail")
def read_reconciliation_detail(request: Request, _policy: Policy) -> dict[str, Any]:
    reconciler = getattr(request.app.state, "reconciler", None)
    service = request.app.state.resolve_production_service()
    owner = getattr(service, "reconciliation_reader", None)
    if reconciler is None and owner is not None:
        # The live trader owns reconciliation: show its report rather than "not configured".
        view = owner()
        healthy = view.healthy if view.evidence.status == "AVAILABLE" else None
        result = None if healthy is None else ("MATCH" if healthy else "MISMATCH")
        data = ReconDetailView(
            evidence=view.evidence,
            result=result,
            last_run_at=view.evidence.source_updated_at,
            action_taken=None if healthy is not False else "ENTRIES_HALTED_BY_TRADER",
            checks=() if result is None else (ReconCheckView(
                key="trader_report",
                label="Cash, quantities, open orders and fills (trader report)",
                result=result,
            ),),
        )
        return _envelope(request, data, view.evidence.source)
    if reconciler is None:
        data = ReconDetailView(
            evidence=ResourceEvidence(
                status="UNAVAILABLE",
                source="console.observed_reconciliation",
                reason="RECONCILIATION_OBSERVER_NOT_CONFIGURED",
            )
        )
    else:
        data = build_detail(reconciler)
    return _envelope(request, data, "console.observed_reconciliation")


@router.get("/release/detail")
def read_release_detail(request: Request, _policy: Policy) -> dict[str, Any]:
    root = getattr(request.app.state, "release_root", None)
    now = datetime.now(UTC)
    if root is None:
        data = ReleaseDetailView(
            evidence=ResourceEvidence(
                status="UNAVAILABLE",
                source=RELEASE_SOURCE,
                as_of=now,
                reason="RELEASE_DIRECTORY_NOT_CONFIGURED",
            )
        )
        return _envelope(request, data, RELEASE_SOURCE)
    detail = build_release_detail(root, now)
    if detail["status"] != "AVAILABLE":
        data = ReleaseDetailView(
            evidence=ResourceEvidence(
                status="UNAVAILABLE", source=RELEASE_SOURCE, as_of=now, reason=detail["reason"]
            )
        )
        return _envelope(request, data, RELEASE_SOURCE)
    payload = {
        key: value for key, value in detail.items() if key not in {"status", "reason", "as_of"}
    }
    data = ReleaseDetailView(
        evidence=ResourceEvidence(
            status="AVAILABLE",
            source=RELEASE_SOURCE,
            source_revision=detail["bundle_digest"][:16],
            as_of=now,
            source_updated_at=now,
            freshness="FRESH",
            reason="CONTENT_INTEGRITY_HASHES_NOT_SIGNATURES",
        ),
        **payload,
    )
    return _envelope(request, data, RELEASE_SOURCE)


@router.get("/audit/log")
def read_audit_log(
    request: Request,
    _policy: Policy,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
    offset: Annotated[int, Query(ge=0)] = 0,
    hours: Annotated[int, Query(ge=1, le=24 * 365)] = 24,
    actor: str | None = None,
    action: str | None = None,
    result: str | None = None,
) -> dict[str, Any]:
    store = getattr(request.app.state, "audit_log", None)
    now = datetime.now(UTC)
    if store is None:
        data = AuditLogView(
            evidence=ResourceEvidence(
                status="UNAVAILABLE",
                source=AUDIT_SOURCE,
                as_of=now,
                reason="AUDIT_LOG_NOT_CONFIGURED",
            )
        )
        return _envelope(request, data, AUDIT_SOURCE)
    since = now - timedelta(hours=hours)
    entries, total = store.entries(
        limit=limit, offset=offset, since=since, actor=actor, action=action, result=result
    )
    intact, checked, broken_at = store.verify_chain()
    summary = store.summary(since)
    data = AuditLogView(
        evidence=ResourceEvidence(
            status="AVAILABLE",
            source=AUDIT_SOURCE,
            as_of=now,
            source_updated_at=now,
            freshness="FRESH",
            reason="HASH_CHAINED_APPEND_ONLY_LOG",
        ),
        entries=tuple(
            AuditEntryView(
                seq=e.seq,
                at=e.at,
                actor=e.actor,
                actor_class=e.actor_class,
                action=e.action,
                resource=e.resource,
                reason=e.reason,
                result=e.result,
                correlation_id=e.correlation_id,
                source=e.source,
                details=dict(e.details),
                entry_hash=e.entry_hash,
            )
            for e in entries
        ),
        total=total,
        offset=offset,
        limit=limit,
        hours=hours,
        summary_entries=summary["entries"],
        summary_operator=summary["operator"],
        summary_system=summary["system"],
        summary_failed=summary["failed"],
        chain_integrity="VERIFIED" if intact else "BROKEN",
        chain_checked=checked,
        chain_broken_at=broken_at,
        actors=tuple(store.distinct("actor")),
        actions=tuple(store.distinct("action")),
        results=tuple(store.distinct("result")),
    )
    return _envelope(request, data, AUDIT_SOURCE)


@router.get("/readiness")
def read_readiness(request: Request, _policy: Policy) -> dict[str, Any]:
    now = datetime.now(UTC)
    registry_reader = getattr(request.app.state, "readiness_reader", None)
    registry = registry_reader() if callable(registry_reader) else None
    mode = None
    service = getattr(request.app.state, "resolve_production_service", None)
    if callable(service):
        try:
            mode = service().snapshot(request_id=ensure_request_id(request)).overview.mode
        except Exception:
            mode = None
    observed: dict[str, float] = {}
    store = getattr(request.app.state, "incident_store", None)
    if store is not None:
        open_now = store.open_by_key()
        observed = {
            "G3.incidents": float(len(open_now)),
            "G3.ledger_breaches": float("reconciliation_mismatch" in open_now),
            "G3.risk_breaches": float("risk_limit" in open_now),
        }
    view = build_readiness(registry, mode=mode, observed=observed, now=now)
    data = ReadinessView(
        evidence=ResourceEvidence(
            status="AVAILABLE" if view["registry_present"] else "PARTIAL",
            source=READINESS_SOURCE,
            as_of=now,
            source_updated_at=now,
            freshness="FRESH",
            reason=None if view["registry_present"] else "NO_SIGNOFF_REGISTRY_FOUND",
        ),
        **{key: value for key, value in view.items() if key != "as_of"},
    )
    return _envelope(request, data, READINESS_SOURCE)


@router.get("/incidents")
def read_incidents(
    request: Request,
    _policy: Policy,
    days: Annotated[int, Query(ge=1, le=365)] = 30,
) -> dict[str, Any]:
    store = getattr(request.app.state, "incident_store", None)
    now = datetime.now(UTC)
    if store is None:
        data = IncidentsView(
            evidence=ResourceEvidence(
                status="UNAVAILABLE",
                source=INCIDENT_SOURCE,
                as_of=now,
                reason="INCIDENT_STORE_NOT_CONFIGURED",
            ),
            days=days,
        )
    else:
        view = build_incidents_view(store, days, now)
        data = IncidentsView(
            evidence=ResourceEvidence(
                status="AVAILABLE",
                source=INCIDENT_SOURCE,
                as_of=now,
                source_updated_at=now,
                freshness="FRESH",
                reason="OBSERVED_BY_CONSOLE_SINCE_FIRST_SAMPLE",
            ),
            days=days,
            **view,
        )
    return _envelope(request, data, INCIDENT_SOURCE)


@router.get("/ledger")
def read_ledger(request: Request, _policy: Policy) -> dict[str, Any]:
    reader = getattr(request.app.state, "ledger_reader", None)
    if reader is None:
        data = LedgerView(
            evidence=ResourceEvidence(
                status="UNAVAILABLE",
                source=LEDGER_SOURCE,
                as_of=datetime.now(UTC),
                reason="BOT_LEDGER_NOT_IN_THIS_PROCESS",
            )
        )
    else:
        data = reader()
    return _envelope(request, data, LEDGER_SOURCE)


@router.get("/valuation")
def read_valuation(request: Request, _policy: Policy) -> dict[str, Any]:
    return _envelope(request, _insight(request).valuation(), "production.valuation")


@router.get("/equity-history")
def read_equity_history(
    request: Request,
    _policy: Policy,
    range: Annotated[str, Query(pattern="^(" + "|".join(RANGES) + ")$")] = "24h",  # noqa: A002
) -> dict[str, Any]:
    return _envelope(request, _insight(request).history(range), "production.equity_history")


@router.get("/risk-limits")
def read_risk_limits(request: Request, _policy: Policy) -> dict[str, Any]:
    return _envelope(request, _insight(request).risk_limits(), "production.risk_policy")
