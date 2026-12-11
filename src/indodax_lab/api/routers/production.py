"""Capability-protected, read-only Production routes."""

from __future__ import annotations

from collections.abc import Callable
from datetime import UTC, datetime
from typing import Annotated, Any

from fastapi import APIRouter, Depends, Query, Request

from indodax_lab.api.auth import ActorClass, PolicyContext, Principal, ensure_request_id
from indodax_lab.api.capabilities import Capability
from indodax_lab.api.contracts.common import ApiEnvelope, Provenance
from indodax_lab.api.contracts.production import (
    AdoptionAssetView,
    AdoptionProposalView,
    AdoptionView,
    AgentsView,
    ApprovalsView,
    CommandStateView,
    ResourceEvidence,
    SessionView,
    UnadoptedAssetView,
    VenueHealthView,
)
from indodax_lab.api.dependencies import get_production_service, require_production_read
from indodax_lab.api.routers.production_commands import get_command_store
from indodax_lab.api.services.agents_approvals import (
    build_agents_view,
    build_approvals_view,
    current_mode,
)
from indodax_lab.api.services.production_read import ProductionReadService
from indodax_lab.portfolio.adoption import (
    AdoptedAsset,
    AdoptionProposal,
    AdoptionStore,
    proposal_binding_hash,
)

router = APIRouter(prefix="/api/v1/production", tags=["production"])
Service = Annotated[ProductionReadService, Depends(get_production_service)]
Policy = Annotated[PolicyContext, Depends(require_production_read)]


def _response(
    request: Request,
    service: ProductionReadService,
    field: str,
    *,
    orders_offset: int = 0,
    orders_limit: int | None = None,
) -> dict[str, Any]:
    snapshot = service.snapshot(
        request_id=ensure_request_id(request),
        orders_offset=orders_offset,
        orders_limit=orders_limit,
    )
    data = getattr(snapshot, field)
    status = snapshot.status if field == "overview" else data.evidence.status
    envelope = ApiEnvelope(
        request_id=snapshot.request_id,
        as_of=snapshot.as_of,
        source_revision=snapshot.source_revision,
        status=status,
        data=data,
        provenance=Provenance(
            source=snapshot.provenance.source,
            revision=snapshot.source_revision,
        ),
    )
    return envelope.model_dump(mode="json")


@router.get("/snapshot")
def read_snapshot(request: Request, service: Service, _policy: Policy) -> dict[str, Any]:
    snapshot = service.snapshot(request_id=ensure_request_id(request))
    return {
        "request_id": snapshot.request_id,
        "as_of": snapshot.as_of.isoformat(),
        "source_revision": snapshot.source_revision,
        "status": snapshot.status,
        "data": snapshot.model_dump(mode="json"),
        "provenance": {
            "source": snapshot.provenance.source,
            "revision": snapshot.source_revision,
        },
    }


def _endpoint(field: str) -> Callable[..., dict[str, Any]]:
    def endpoint(request: Request, service: Service, _policy: Policy) -> dict[str, Any]:
        return _response(request, service, field)

    endpoint.__name__ = f"read_{field}"
    return endpoint


for _field in (
    "overview",
    "mode",
    "portfolio",
    "positions",
    "orders",
    "fills",
    "reconciliation",
    "risk",
    "release",
    "audit",
):
    router.add_api_route(
        f"/{_field.replace('_', '-')}",
        _endpoint(_field),
        methods=["GET"],
        name=_field,
    )


def _page(request: Request, service: ProductionReadService, field: str, offset: int, limit: int):
    response = _response(
        request,
        service,
        field,
        orders_offset=offset if field == "orders" else 0,
        orders_limit=limit if field == "orders" else None,
    )
    data = response["data"]
    if field != "orders":
        rows = data["data"]
        data["data"] = rows[offset : offset + limit]
        data["total"] = len(rows)
    data["offset"] = offset
    data["limit"] = limit
    return response


@router.get("/orders/page")
def read_orders_page(
    request: Request,
    service: Service,
    _policy: Policy,
    offset: Annotated[int, Query(ge=0)] = 0,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
) -> dict[str, Any]:
    return _page(request, service, "orders", offset, limit)


@router.get("/fills/page")
def read_fills_page(
    request: Request,
    service: Service,
    _policy: Policy,
    offset: Annotated[int, Query(ge=0)] = 0,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
) -> dict[str, Any]:
    return _page(request, service, "fills", offset, limit)


def _local_envelope(
    request: Request,
    data: AdoptionView
    | CommandStateView
    | SessionView
    | AgentsView
    | ApprovalsView
    | VenueHealthView,
    *,
    source: str,
    revision: str,
) -> dict[str, Any]:
    status = "AVAILABLE" if data.evidence.status == "AVAILABLE" else "UNAVAILABLE"
    return ApiEnvelope(
        request_id=ensure_request_id(request),
        as_of=datetime.now(UTC),
        source_revision=revision,
        status=status,
        data=data,
        provenance=Provenance(source=source, revision=revision),
    ).model_dump(mode="json")


def _unavailable(source: str, reason: str) -> ResourceEvidence:
    return ResourceEvidence(status="UNAVAILABLE", source=source, reason=reason)


def _available(source: str, revision: str, updated_at: datetime | None) -> ResourceEvidence:
    return ResourceEvidence(
        status="AVAILABLE",
        source=source,
        source_revision=revision,
        as_of=datetime.now(UTC),
        source_updated_at=updated_at,
        freshness="FRESH",
    )


def _adoption_store(request: Request) -> AdoptionStore | None:
    store = getattr(request.app.state, "adoption_store", None)
    return store if isinstance(store, AdoptionStore) else None


def _caller_may_control(request: Request) -> bool:
    """Mirror require_production_control for the caller itself; reveals nothing about others."""
    principal = getattr(request.state, "principal", None)
    return (
        isinstance(principal, Principal)
        and principal.actor_class in (ActorClass.OPERATOR, ActorClass.SERVICE)
        and Capability.PRODUCTION_CONTROL in principal.capabilities
    )


@router.get("/session")
def read_session(request: Request, _policy: Policy) -> dict[str, Any]:
    """Identity as resolved by the backend for this request (read policy already passed)."""
    source = "production.identity"
    principal = getattr(request.state, "principal", None)
    if not isinstance(principal, Principal):
        view = SessionView(evidence=_unavailable(source, "IDENTITY_UNAVAILABLE"))
        return _local_envelope(request, view, source=source, revision="unavailable")
    view = SessionView(
        evidence=_available(source, principal.subject, None),
        subject=principal.subject,
        actor_class=principal.actor_class.value,
        capabilities=tuple(sorted(capability.value for capability in principal.capabilities)),
    )
    return _local_envelope(request, view, source=source, revision=principal.subject)


@router.get("/command-state")
def read_command_state(request: Request, _policy: Policy) -> dict[str, Any]:
    source = "production.command_store"
    adoption = _adoption_store(request)
    adoption_revision = adoption.current_revision if adoption is not None else None
    if not getattr(request.app.state, "commands_enabled", False):
        view = CommandStateView(
            evidence=_unavailable(source, "COMMANDS_NOT_ENABLED"),
            adoption_revision=adoption_revision,
        )
        return _local_envelope(request, view, source=source, revision="unavailable")
    command_store = get_command_store(request)
    revision = f"command:{command_store.get_revision()}/adoption:{adoption_revision}"
    view = CommandStateView(
        evidence=_available(source, revision, None),
        command_revision=command_store.get_revision(),
        entries_paused=command_store.is_entries_paused(),
        adoption_revision=adoption_revision,
        command_store_durable=command_store.is_durable,
        can_control=_caller_may_control(request),
        command_scope=getattr(request.app.state, "command_scope", None),
        kill_switch_active=_kill_switch_active(request),
        effective_mode=current_mode(request.app.state),
    )
    return _local_envelope(request, view, source=source, revision=revision)


def _kill_switch_active(request: Request) -> bool | None:
    engine = getattr(request.app.state, "risk_engine", None)
    try:
        return None if engine is None else bool(engine.is_kill_switch_active)
    except Exception:  # noqa: BLE001 - unreadable is unknown, never "disarmed"
        return None


def _asset_view(asset: AdoptedAsset) -> AdoptionAssetView:
    return AdoptionAssetView(
        pair=asset.pair,
        asset=asset.asset,
        strategy_id=asset.strategy_id,
        quantity=asset.quantity,
        cost_basis=asset.cost_basis,
        cost_basis_validity=asset.cost_basis_validity.value,
        baseline_price=asset.adoption_baseline_price,
    )


def _proposal_view(proposal: AdoptionProposal) -> AdoptionProposalView:
    return AdoptionProposalView(
        proposal_id=proposal.proposal_id,
        proposal_hash=proposal_binding_hash(proposal),
        snapshot_revision=proposal.snapshot_revision,
        snapshot_server_time=proposal.snapshot_server_time,
        created_at_utc=proposal.created_at_utc,
        status=proposal.status,
        adopted_assets=tuple(_asset_view(a) for a in proposal.adopted_assets),
        unadopted_assets=tuple(
            UnadoptedAssetView(
                asset=u.asset,
                pair=u.pair,
                total_qty=u.total_qty,
                mark_price=u.mark_price,
                exposure_notional=u.exposure_notional,
            )
            for u in proposal.unadopted_assets
        ),
        total_account_exposure=proposal.total_account_exposure,
    )


@router.get("/adoption")
def read_adoption(request: Request, _policy: Policy) -> dict[str, Any]:
    source = "production.adoption_store"
    store = _adoption_store(request)
    if store is None:
        view = AdoptionView(evidence=_unavailable(source, "ADOPTION_AUTHORITY_UNAVAILABLE"))
        return _local_envelope(request, view, source=source, revision="unavailable")
    revision = store.current_revision
    latest = store.latest_adoption_record()
    view = AdoptionView(
        evidence=_available(
            source, str(revision), latest.approved_at_utc if latest is not None else None
        ),
        revision=revision,
        owned_assets=tuple(_asset_view(a) for a in store.list_owned_assets()),
        pending_proposals=tuple(_proposal_view(p) for p in store.list_proposals("PROPOSED")),
        latest_adoption_id=latest.adoption_id if latest is not None else None,
        latest_approved_at=latest.approved_at_utc if latest is not None else None,
        latest_release_ref=latest.release_ref if latest is not None else None,
    )
    return _local_envelope(request, view, source=source, revision=str(revision))


@router.get("/agents")
def read_agents(request: Request, _policy: Policy) -> dict[str, Any]:
    state = request.app.state
    view = build_agents_view(
        lifecycle=getattr(state, "lifecycle_manager", None),
        adoption=getattr(state, "adoption_store", None),
        approvals=getattr(state, "approval_store", None),
        reader=getattr(state, "agent_reader", None),
    )
    revision = view.evidence.source_revision or "unavailable"
    return _local_envelope(request, view, source=view.evidence.source, revision=revision)


@router.get("/approvals")
def read_approvals(request: Request, _policy: Policy) -> dict[str, Any]:
    view = build_approvals_view(getattr(request.app.state, "approval_store", None), request.app)
    revision = view.evidence.source_revision or "unavailable"
    return _local_envelope(request, view, source=view.evidence.source, revision=revision)


VENUE_HEALTH_STALE_SECONDS = 300
PERMISSION_SCOPE_REASON = (
    "Indodax does not expose an API key's permission scope through its API; verify it in the "
    "Indodax account settings."
)


@router.get("/venue-health")
def read_venue_health(request: Request, _policy: Policy) -> dict[str, Any]:
    source = "production.venue_health"
    recorder = getattr(request.app.state, "venue_health", None)
    if recorder is None or not callable(getattr(recorder, "summary", None)):
        view = VenueHealthView(evidence=_unavailable(source, "VENUE_HEALTH_NOT_CONFIGURED"))
        return _local_envelope(request, view, source=source, revision="unavailable")
    summary = recorder.summary()
    total = summary["requests_total"]
    revision = f"{total}:{summary['errors_total']}"
    evidence = _available(source, revision, summary["last_success_at"] or summary["last_error_at"])
    if total == 0:
        evidence = evidence.model_copy(
            update={"status": "PARTIAL", "reason": "NO_REQUESTS_OBSERVED"}
        )
    last = summary["last_success_at"] or summary["last_error_at"]
    if last is not None and (datetime.now(UTC) - last).total_seconds() > VENUE_HEALTH_STALE_SECONDS:
        evidence = evidence.model_copy(update={"freshness": "STALE"})
    view = VenueHealthView(
        evidence=evidence,
        permission_scope_reason=PERMISSION_SCOPE_REASON,
        trade_client_in_use=getattr(request.app.state, "trade_client_in_use", False) is True,
        **summary,
    )
    envelope = _local_envelope(request, view, source=source, revision=revision)
    envelope["status"] = "PARTIAL" if total == 0 else envelope["status"]
    return envelope
