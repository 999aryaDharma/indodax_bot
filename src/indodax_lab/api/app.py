"""Composition root for the read-only live Production control-plane API."""

from __future__ import annotations

from collections.abc import Callable
from decimal import Decimal
from pathlib import Path
from typing import Any

from fastapi import FastAPI, Request

from indodax_lab.api.auth import Principal, RequestContextMiddleware
from indodax_lab.api.contracts.production import (
    AgentsView,
    AuditView,
    FillsView,
    LedgerView,
    ReconciliationView,
    ReleaseView,
)
from indodax_lab.api.routers.production import router as production_router
from indodax_lab.api.routers.production_commands import router as production_commands_router
from indodax_lab.api.routers.production_insight import router as production_insight_router
from indodax_lab.api.services.audit_log import audit_log_reader
from indodax_lab.api.services.health_words import (
    market_health_word,
    risk_state_word,
    venue_health_word,
)
from indodax_lab.api.services.incidents import IncidentDetector
from indodax_lab.api.services.production_insight import ProductionInsightService
from indodax_lab.api.services.production_read import ProductionReadService, VenueAccountProvider
from indodax_lab.api.services.release_registry import release_view_reader


def create_app(
    *,
    production_namespace: str | None,
    production_state_root: str | Path | None,
    venue_account_source: VenueAccountProvider | None,
    mode_store: Any = None,
    execution_store: Any = None,
    risk_engine: Any = None,
    reconciliation_reader: Callable[[], ReconciliationView] | None = None,
    release_reader: Callable[[], ReleaseView] | None = None,
    fills_reader: Callable[[], FillsView] | None = None,
    audit_reader: Callable[[], AuditView] | None = None,
    enable_commands: bool = False,
    allocation_store: Any = None,
    adoption_store: Any = None,
    lifecycle_manager: Any = None,
    release_manager: Any = None,
    reconciliation_service: Any = None,
    command_audit_sink: Any = None,
    command_store: Any = None,
    command_store_path: str | Path | None = None,
    principal_resolver: Callable[[Request], Principal | None] | None = None,
    command_scope: str | None = None,
    approval_store: Any = None,
    agent_reader: Callable[[], AgentsView] | None = None,
    ledger_reader: Callable[[], LedgerView] | None = None,
    venue_health: Any = None,
    mark_source: Any = None,
    equity_store: Any = None,
    risk_policy_reader: Callable[[], Any] | None = None,
    reconciler: Any = None,
    incident_store: Any = None,
    readiness_reader: Callable[[], Any] | None = None,
    audit_log: Any = None,
    release_root: str | Path | None = None,
    estimated_fee_rate: Decimal | None = None,
    policy_pool_idr: Decimal | None = None,
) -> FastAPI:
    """Build Production reads from explicit Production-owned configuration.

    Credential acquisition and authentication-provider setup belong to the existing
    Production runtime. This app never reads environment credentials or creates venue clients.
    `command_scope="LOCAL_SANDBOX"` declares that guarded commands change local state only; it is
    reported to the console so sandbox controls are never mistaken for live ones.
    `estimated_fee_rate`/`policy_pool_idr` are the trader's own reservation fee rate and policy
    pool; approval cards show fee and pool figures only when they are given (never invented).
    """
    if command_scope not in (None, "LOCAL_SANDBOX"):
        raise ValueError("COMMAND_SCOPE_UNKNOWN")
    namespace = production_namespace.strip() if production_namespace else ""
    normalized = namespace.lower().replace("_", "-")
    if (
        not namespace
        or normalized in {"research", "shadow", "tournament", "portfolio-shadow", "prod-paper"}
        or normalized.startswith(("research-", "shadow-", "tournament-", "portfolio-shadow-"))
    ):
        raise ValueError("PRODUCTION_NAMESPACE_REQUIRED")
    if production_state_root is None or not str(production_state_root).strip():
        raise ValueError("PRODUCTION_STATE_ROOT_REQUIRED")
    configured_root = Path(production_state_root)
    if not configured_root.is_absolute():
        raise ValueError("PRODUCTION_STATE_ROOT_MUST_BE_ABSOLUTE")
    root = configured_root.resolve()
    if venue_account_source is not None and getattr(venue_account_source, "authority", None) != (
        "production.indodax.account"
    ):
        raise ValueError("PRODUCTION_ACCOUNT_PROVIDER_REQUIRED")

    if release_root is not None and release_reader is None:
        release_reader = release_view_reader(Path(release_root))
    if audit_log is not None:
        if command_audit_sink is None:
            command_audit_sink = audit_log
        if audit_reader is None:
            audit_reader = audit_log_reader(audit_log)
    if reconciler is not None and reconciliation_reader is None:
        reconciliation_reader = reconciler.as_reader()
    service = ProductionReadService(
        mode_store=mode_store,
        execution_store=execution_store,
        risk_engine=risk_engine,
        reconciliation_reader=reconciliation_reader,
        release_reader=release_reader,
        fills_reader=fills_reader,
        audit_reader=audit_reader,
        venue_account_source=venue_account_source,
        production_namespace=namespace,
        production_state_root=root,
    )
    app = FastAPI(title="Indodax Systematic Production API", version="1.0.0")
    app.add_middleware(RequestContextMiddleware)
    app.include_router(production_router)
    app.include_router(production_insight_router)
    if enable_commands:
        app.include_router(production_commands_router)
    app.state.resolve_production_service = lambda: service
    app.state.principal_resolver = principal_resolver
    app.state.mode_store = mode_store
    app.state.risk_engine = risk_engine
    app.state.allocation_store = allocation_store
    app.state.adoption_store = adoption_store
    app.state.lifecycle_manager = lifecycle_manager
    app.state.release_manager = release_manager
    app.state.reconciliation_service = reconciliation_service
    app.state.command_audit_sink = command_audit_sink
    if command_store is None and command_store_path is not None:
        # File-backed durable command store; without a path the store stays
        # in-memory (ephemeral) and command-state honestly reports is_durable.
        from indodax_lab.api.routers.production_commands import ProductionCommandStore

        command_store = ProductionCommandStore(path=command_store_path)
    app.state.command_store = command_store
    app.state.commands_enabled = enable_commands
    app.state.command_scope = command_scope
    app.state.approval_store = approval_store
    app.state.agent_reader = agent_reader
    app.state.ledger_reader = ledger_reader
    app.state.venue_health = venue_health
    app.state.reconciler = reconciler
    app.state.incident_store = incident_store
    app.state.readiness_reader = readiness_reader
    app.state.audit_log = audit_log
    app.state.release_root = Path(release_root) if release_root is not None else None
    app.state.estimated_fee_rate = estimated_fee_rate
    app.state.policy_pool_idr = policy_pool_idr
    app.state.incident_detector = (
        IncidentDetector(incident_store, audit=audit_log) if incident_store is not None else None
    )
    app.state.insight_service = ProductionInsightService(
        service,
        mark_source=mark_source,
        equity_store=equity_store,
        policy_reader=risk_policy_reader,
    )
    insight = app.state.insight_service
    if venue_health is not None:
        service.venue_health_reader = lambda: venue_health_word(venue_health)
    if mark_source is not None:
        service.market_health_reader = lambda: market_health_word(mark_source)
    if risk_policy_reader is not None:
        service.risk_state_reader = lambda: risk_state_word(insight)

    @app.middleware("http")
    async def install_trusted_principal(request: Request, call_next):
        resolver = request.app.state.principal_resolver
        if callable(resolver):
            request.state.principal = resolver(request)
        return await call_next(request)

    return app
