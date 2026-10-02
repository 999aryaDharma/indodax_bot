"""Read-only valuation, equity-history and risk-limit routes."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Annotated, Any

from fastapi import APIRouter, Depends, HTTPException, Query, Request

from indodax_lab.api.auth import ensure_request_id
from indodax_lab.api.contracts.common import ApiEnvelope, Provenance
from indodax_lab.api.contracts.production import (
    IncidentsView,
    ReadinessView,
    ReconDetailView,
    ResourceEvidence,
)
from indodax_lab.api.dependencies import require_production_read
from indodax_lab.api.services.incidents import SOURCE as INCIDENT_SOURCE
from indodax_lab.api.services.incidents import build_incidents_view
from indodax_lab.api.services.observed_reconciliation import build_detail
from indodax_lab.api.services.production_insight import RANGES, ProductionInsightService
from indodax_lab.api.services.readiness import SOURCE as READINESS_SOURCE
from indodax_lab.api.services.readiness import build_readiness

router = APIRouter(prefix="/api/v1/production", tags=["production"])
Policy = Annotated[Any, Depends(require_production_read)]


def _insight(request: Request) -> ProductionInsightService:
    service = getattr(request.app.state, "insight_service", None)
    if not isinstance(service, ProductionInsightService):
        raise HTTPException(status_code=503, detail={"code": "INSIGHT_SERVICE_UNAVAILABLE"})
    return service


def _envelope(request: Request, data: Any, source: str) -> dict[str, Any]:
    status = "AVAILABLE" if data.evidence.status == "AVAILABLE" else "UNAVAILABLE"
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
