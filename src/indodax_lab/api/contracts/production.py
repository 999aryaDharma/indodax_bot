"""Immutable Production read models; unavailable authority stays explicit."""

from __future__ import annotations

from datetime import datetime
from decimal import Decimal
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

from indodax_lab.api.contracts.common import Provenance

ResourceStatus = Literal["AVAILABLE", "PARTIAL", "UNAVAILABLE", "UNKNOWN"]
Freshness = Literal["FRESH", "STALE", "UNKNOWN"]


class ReadModel(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")


class ResourceEvidence(ReadModel):
    status: ResourceStatus
    source: str
    source_revision: str | None = None
    as_of: datetime | None = None
    source_updated_at: datetime | None = None
    freshness: Freshness = "UNKNOWN"
    reason: str | None = None


class ProductionModeView(ReadModel):
    evidence: ResourceEvidence
    effective_mode: str | None = None
    requested_mode: str | None = None


class PositionView(ReadModel):
    pair: str
    base_qty: Decimal
    cost_basis: Decimal


class BalanceView(ReadModel):
    currency: str
    available: Decimal = Field(ge=0, allow_inf_nan=False)
    hold: Decimal = Field(ge=0, allow_inf_nan=False)
    total: Decimal = Field(ge=0, allow_inf_nan=False)


class PositionsView(ReadModel):
    evidence: ResourceEvidence
    data: tuple[PositionView, ...] = ()
    financial_authority: Literal["AVAILABLE", "UNAVAILABLE"] = "UNAVAILABLE"


class PortfolioView(ReadModel):
    evidence: ResourceEvidence
    balances: tuple[BalanceView, ...] = ()
    quote_available: Decimal | None = None
    quote_hold: Decimal | None = None
    quote_currency: str | None = None
    equity: Decimal | None = None
    balance_authority: Literal["AVAILABLE", "UNAVAILABLE"] = "UNAVAILABLE"


class OrderView(ReadModel):
    internal_order_id: str
    client_order_id: str | None = None
    venue_order_id: str | None = None
    pair: str
    side: str
    desired_qty: Decimal
    filled_qty: Decimal
    state: str


class OrdersView(ReadModel):
    evidence: ResourceEvidence
    data: tuple[OrderView, ...] = ()
    total: int | None = None


class FillsView(ReadModel):
    evidence: ResourceEvidence
    data: tuple[dict[str, object], ...] = ()


class ReconciliationView(ReadModel):
    evidence: ResourceEvidence
    healthy: bool | None = None
    mismatch_count: int | None = None


class RiskView(ReadModel):
    evidence: ResourceEvidence
    status: Literal["HALTED", "UNKNOWN"] = "UNKNOWN"
    kill_switch_active: bool | None = None
    utilization: Decimal | None = None
    drawdown: Decimal | None = None


class ReleaseView(ReadModel):
    evidence: ResourceEvidence
    status: Literal["AVAILABLE", "UNAVAILABLE"] = "UNAVAILABLE"
    release_id: str | None = None
    verified: bool | None = None


class AuditView(ReadModel):
    evidence: ResourceEvidence
    last_event: dict[str, object] | None = None


class ProductionOverview(ReadModel):
    mode: str | None = None
    venue_health: Literal["HEALTHY", "WARNING", "CRITICAL", "UNKNOWN"] = "UNKNOWN"
    market_health: Literal["HEALTHY", "WARNING", "CRITICAL", "UNKNOWN"] = "UNKNOWN"
    reconciliation_status: ResourceStatus = "UNAVAILABLE"
    unknown_orders_count: int | None = None
    risk_status: Literal["HALTED", "UNKNOWN"] = "UNKNOWN"
    release_id: str | None = None
    last_audit_event: dict[str, object] | None = None


class AdoptionAssetView(ReadModel):
    pair: str
    asset: str
    strategy_id: str
    quantity: Decimal
    cost_basis: Decimal | None = None
    cost_basis_validity: str
    baseline_price: Decimal | None = None


class UnadoptedAssetView(ReadModel):
    asset: str
    pair: str
    total_qty: Decimal
    mark_price: Decimal | None = None
    exposure_notional: Decimal


class AdoptionProposalView(ReadModel):
    proposal_id: str
    proposal_hash: str
    snapshot_revision: int
    snapshot_server_time: datetime
    created_at_utc: datetime
    status: str
    adopted_assets: tuple[AdoptionAssetView, ...] = ()
    unadopted_assets: tuple[UnadoptedAssetView, ...] = ()
    total_account_exposure: Decimal


class AdoptionView(ReadModel):
    evidence: ResourceEvidence
    revision: int | None = None
    owned_assets: tuple[AdoptionAssetView, ...] = ()
    pending_proposals: tuple[AdoptionProposalView, ...] = ()
    latest_adoption_id: str | None = None
    latest_approved_at: datetime | None = None
    latest_release_ref: str | None = None


class AgentView(ReadModel):
    """One running strategy agent and the pair it trades."""

    strategy_id: str
    pair: str
    status: str
    kind: str = "UNKNOWN"
    owned_qty: Decimal | None = None
    pending_approvals: int = 0
    last_signal_at: datetime | None = None


class AgentsView(ReadModel):
    evidence: ResourceEvidence
    data: tuple[AgentView, ...] = ()


class ApprovalItemView(ReadModel):
    proposal_id: str
    proposal_hash: str
    status: str
    pair: str
    side: str
    quantity: Decimal
    limit_price: Decimal | None = None
    notional: Decimal | None = None
    strategy_id: str | None = None
    agent_kind: str | None = None
    plan_available: bool = False
    stop_loss: Decimal | None = None
    take_profit: Decimal | None = None
    stop_distance_pct: Decimal | None = None
    target_distance_pct: Decimal | None = None
    risk_amount: Decimal | None = None
    reward_risk: Decimal | None = None
    rationale: tuple[str, ...] = ()
    signal_at: datetime | None = None
    created_at: datetime
    expires_at: datetime
    decided_at: datetime | None = None
    decided_by: str | None = None
    decision_reason: str | None = None


class ApprovalsView(ReadModel):
    evidence: ResourceEvidence
    pending: tuple[ApprovalItemView, ...] = ()
    recent: tuple[ApprovalItemView, ...] = ()


class VenueMethodStat(ReadModel):
    method: str
    count: int
    errors: int
    last_at: datetime


class VenueHealthView(ReadModel):
    """Request health this process observed from Indodax; empty windows are not "healthy"."""

    evidence: ResourceEvidence
    window_seconds: int | None = None
    requests_total: int = 0
    errors_total: int = 0
    error_rate: Decimal | None = None
    latency_p50_ms: float | None = None
    latency_p95_ms: float | None = None
    last_success_at: datetime | None = None
    last_error_at: datetime | None = None
    last_error_kind: str | None = None
    by_method: tuple[VenueMethodStat, ...] = ()
    permission_scope: str = "UNAVAILABLE"
    permission_scope_reason: str | None = None


class CommandStateView(ReadModel):
    """Revision fences a command must echo; never a constant the client assumes."""

    evidence: ResourceEvidence
    command_revision: int | None = None
    entries_paused: bool | None = None
    adoption_revision: int | None = None
    command_store_durable: bool = False
    can_control: bool = False
    command_scope: str | None = None


class SessionView(ReadModel):
    """The identity the backend resolved for this caller; nothing beyond it is invented."""

    evidence: ResourceEvidence
    subject: str | None = None
    actor_class: str | None = None
    capabilities: tuple[str, ...] = ()


class ProductionReadSnapshot(ReadModel):
    request_id: str
    as_of: datetime
    source_revision: str
    provenance: Provenance
    status: Literal["PARTIAL", "UNAVAILABLE"]
    overview: ProductionOverview
    mode: ProductionModeView
    portfolio: PortfolioView
    positions: PositionsView
    orders: OrdersView
    fills: FillsView
    reconciliation: ReconciliationView
    risk: RiskView
    release: ReleaseView
    audit: AuditView


CommandStatus = Literal["ACCEPTED", "APPLIED", "REJECTED", "BLOCKED"]


class CommandReceipt(ReadModel):
    schema_version: str = "v1"
    request_id: str
    command_type: str
    status: CommandStatus
    actor: str
    reason: str
    expected_revision: int | str
    effective_revision: int | str | None = None
    created_at_utc: datetime
    data: dict[str, Any] | None = None
    validation_issues: tuple[str, ...] = ()
    audit_event_id: str | None = None


class CommandRequest(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    request_id: str = Field(min_length=1)
    reason: str = Field(min_length=1)
    expected_revision: int = Field(ge=0)


class AdoptionProposeRequest(CommandRequest):
    assignments: tuple[dict[str, Any], ...] = ()
    mark_prices: dict[str, Decimal] = Field(default_factory=dict)


class AdoptionDecideRequest(CommandRequest):
    proposal_id: str = Field(min_length=1)
    decision: Literal["APPROVE", "REJECT"]
    proposal_hash: str | None = None
    release_ref: str | None = None


class AllocationProposeRequest(CommandRequest):
    purpose: Literal["ALLOCATION_UPDATE", "NEW_RISK_PERIOD"] = "ALLOCATION_UPDATE"
    policy_draft: dict[str, Any] = Field(default_factory=dict)
    incident_review_ref: str | None = None
    release_ref: str | None = None
    new_initial_equity: Decimal | None = None


class AllocationDecideRequest(CommandRequest):
    proposal_id: str = Field(min_length=1)
    decision: Literal["APPROVE", "REJECT"]
    proposal_hash: str | None = None


class PauseEntryRequest(CommandRequest):
    pass


class ResumeRequest(CommandRequest):
    target_mode: str = "MANUAL_APPROVAL"


class KillSwitchRequest(CommandRequest):
    pass


class ApprovalDecideRequest(CommandRequest):
    proposal_id: str = Field(min_length=1)
    decision: Literal["APPROVE", "REJECT"]
    proposal_hash: str | None = None


class DrainCommandRequest(CommandRequest):
    strategy_id: str = Field(min_length=1)


__all__ = [
    "VenueHealthView",
    "VenueMethodStat",
    "AgentView",
    "AgentsView",
    "ApprovalDecideRequest",
    "ApprovalItemView",
    "ApprovalsView",
    "AdoptionAssetView",
    "AdoptionDecideRequest",
    "AdoptionProposalView",
    "AdoptionProposeRequest",
    "AdoptionView",
    "CommandStateView",
    "UnadoptedAssetView",
    "AllocationDecideRequest",
    "AllocationProposeRequest",
    "AuditView",
    "CommandReceipt",
    "CommandRequest",
    "CommandStatus",
    "DrainCommandRequest",
    "FillsView",
    "KillSwitchRequest",
    "OrderView",
    "OrdersView",
    "PauseEntryRequest",
    "PortfolioView",
    "PositionView",
    "PositionsView",
    "ProductionModeView",
    "ProductionOverview",
    "ProductionReadSnapshot",
    "ReconciliationView",
    "ReleaseView",
    "ResourceEvidence",
    "ResumeRequest",
    "RiskView",
    "SessionView",
]

