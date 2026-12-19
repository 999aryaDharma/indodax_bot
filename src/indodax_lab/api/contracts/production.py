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
    # The trader's exit plan for the position (exits.json); None when unknown.
    stop_loss: Decimal | None = None
    take_profit: Decimal | None = None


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
    limit_price: Decimal | None = None
    average_fill_price: Decimal | None = None
    created_at: datetime | None = None
    updated_at: datetime | None = None


class OrdersView(ReadModel):
    evidence: ResourceEvidence
    data: tuple[OrderView, ...] = ()
    total: int | None = None
    state_counts: dict[str, int] = Field(default_factory=dict)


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
    risk_status: Literal["HALTED", "UNKNOWN", "HEALTHY", "WARNING", "CRITICAL"] = "UNKNOWN"
    release_id: str | None = None
    release_verified: bool | None = None
    reconciliation_updated_at: datetime | None = None
    # True only for a clean match; None when the evidence is unavailable.
    reconciliation_healthy: bool | None = None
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
    last_bar_at: datetime | None = None  # the agent's newest processed closed bar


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
    # What happened after APPROVED (None while not approved; UNAVAILABLE when unknown).
    execution_state: str | None = None
    execution_reason: str | None = None
    # Submit rule: the trader refuses when the best ask is above max_entry_price.
    max_entry_price: Decimal | None = None
    entry_tolerance_pct: Decimal | None = None
    # Estimates from the trader's reservation fee rate; None when the backend has none.
    estimated_fee_rate: Decimal | None = None
    estimated_fees: Decimal | None = None
    risk_with_fees: Decimal | None = None
    pool_idr: Decimal | None = None
    notional_pool_pct: Decimal | None = None
    exposure_idr: Decimal | None = None
    current_mode: str | None = None


class NightPermissionView(ReadModel):
    """Tonight's one-night entry permission (CR-20261219)."""

    night: str
    status: Literal["ACTIVE", "OFF", "LAPSED", "FINISHED"]
    starts_at: datetime
    ends_at: datetime
    max_entries: int
    max_risk_idr: Decimal
    used_entries: int
    used_risk_idr: Decimal
    activated_by: str | None = None
    end_reason: str | None = None
    blocked_reason: str | None = None  # why it cannot be switched on right now


class ApprovalsView(ReadModel):
    evidence: ResourceEvidence
    pending: tuple[ApprovalItemView, ...] = ()
    recent: tuple[ApprovalItemView, ...] = ()
    # None: this backend has no live trader to hold the permission, or it cannot be read.
    night_permission: NightPermissionView | None = None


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
    # True only in the live trader process: a separate trade-key client places/cancels orders.
    trade_client_in_use: bool = False


class CommandStateView(ReadModel):
    """Revision fences a command must echo; never a constant the client assumes."""

    evidence: ResourceEvidence
    command_revision: int | None = None
    entries_paused: bool | None = None
    adoption_revision: int | None = None
    command_store_durable: bool = False
    can_control: bool = False
    command_scope: str | None = None
    # So the Halt/Resume card works without the overview read; None when unreadable.
    kill_switch_active: bool | None = None
    effective_mode: str | None = None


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


class NightPermissionRequest(CommandRequest):
    active: bool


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



class AssetValuationView(ReadModel):
    currency: str
    total: Decimal
    mark_price: Decimal | None = None
    value: Decimal | None = None
    weight: Decimal | None = None  # share of equity, 0..1


class ValuationView(ReadModel):
    evidence: ResourceEvidence
    quote_currency: str | None = None
    equity: Decimal | None = None
    cash: Decimal | None = None
    exposure: Decimal | None = None
    exposure_fraction: Decimal | None = None
    assets: tuple[AssetValuationView, ...] = ()
    unpriced: tuple[str, ...] = ()
    marks_source: str | None = None
    marks_as_of: datetime | None = None


class EquityPointView(ReadModel):
    at: datetime
    equity: Decimal
    cash: Decimal
    exposure: Decimal


class EquityHistoryView(ReadModel):
    evidence: ResourceEvidence
    range: str
    points: tuple[EquityPointView, ...] = ()
    observed_since: datetime | None = None
    peak: Decimal | None = None
    peak_at: datetime | None = None
    drawdown: Decimal | None = None
    day_open: Decimal | None = None
    day_open_basis: str | None = None
    week_open: Decimal | None = None
    week_open_basis: str | None = None
    daily_pnl: Decimal | None = None
    daily_pnl_fraction: Decimal | None = None
    total_points: int = 0


class RiskLimitItemView(ReadModel):
    key: str
    label: str
    used: Decimal | None = None
    limit: Decimal | None = None
    unit: Literal["FRACTION", "COUNT"] = "FRACTION"
    utilization: Decimal | None = None
    status: Literal["WITHIN_LIMIT", "WARN", "BREACH", "UNAVAILABLE"] = "UNAVAILABLE"
    basis: str | None = None


class RiskLimitsView(ReadModel):
    evidence: ResourceEvidence
    policy_id: str | None = None
    policy_version: str | None = None
    warn_at: Decimal = Decimal("0.7")
    items: tuple[RiskLimitItemView, ...] = ()


class LedgerTradeView(ReadModel):
    """One closed round trip: net_pnl = gross_pnl - fees, buy and sell side fees once each."""

    trade_id: str
    pair: str
    strategy_id: str | None = None  # None when no order links the fill to an agent
    opened_at: datetime
    closed_at: datetime
    quantity: Decimal
    avg_buy_price: Decimal
    avg_sell_price: Decimal
    gross_pnl: Decimal
    fees: Decimal
    net_pnl: Decimal
    return_fraction: Decimal  # net_pnl / money paid for the coins


class LedgerEntryView(ReadModel):
    entry_id: str
    at: datetime
    kind: Literal["CAPITAL", "DEPOSIT", "BUY", "SELL"]
    pair: str | None = None
    quantity: Decimal | None = None
    price: Decimal | None = None
    fee: Decimal | None = None
    cash_delta: Decimal
    cash_after: Decimal


class LedgerView(ReadModel):
    """The bot's own ledger; the owner's coins in the same account are never part of it."""

    evidence: ResourceEvidence
    currency: str | None = None
    initial_cash: Decimal | None = None
    deposits: Decimal | None = None
    cash: Decimal | None = None
    bot_equity: Decimal | None = None
    gross_pnl: Decimal | None = None
    fees: Decimal | None = None
    net_pnl: Decimal | None = None
    closed_trades: int = 0
    winning_trades: int = 0
    entries_total: int = 0
    trades: tuple[LedgerTradeView, ...] = ()
    entries: tuple[LedgerEntryView, ...] = ()


class ReconCheckView(ReadModel):
    key: str
    label: str
    internal: str | None = None
    venue: str | None = None
    delta: str | None = None
    result: Literal["MATCH", "MISMATCH", "UNAVAILABLE"]


class ReconRunView(ReadModel):
    revision: int
    at: datetime
    duration_ms: int
    result: Literal["MATCH", "MISMATCH", "UNAVAILABLE"]
    deltas: tuple[str, ...] = ()
    reason: str | None = None


class ReconDetailView(ReadModel):
    evidence: ResourceEvidence
    cadence_seconds: int | None = None
    result: Literal["MATCH", "MISMATCH", "UNAVAILABLE"] | None = None
    action_taken: str | None = None
    last_run_at: datetime | None = None
    revision: int | None = None
    duration_ms: int | None = None
    consecutive_ok: int | None = None
    last_healthy_at: datetime | None = None
    checks: tuple[ReconCheckView, ...] = ()
    runs: tuple[ReconRunView, ...] = ()
    duration_p95_ms: int | None = None
    duration_max_ms: int | None = None


class IncidentEventView(ReadModel):
    at: datetime
    severity: Literal["INFO", "CONTROL", "WARN", "CRITICAL", "HALT"]
    subsystem: str
    message: str
    payload: dict[str, Any] = Field(default_factory=dict)


class IncidentTelegramView(ReadModel):
    """Telegram escalation evidence for one incident (delivery, never a claim it was read)."""

    state: Literal["NOT_SENT", "SENT", "ESCALATED", "ACKED"] = "NOT_SENT"
    sent: int = 0
    escalations: int = 0
    acked_by: str | None = None
    last_sent_at: datetime | None = None


class IncidentView(ReadModel):
    id: str
    key: str
    title: str
    severity: Literal["INFO", "CONTROL", "WARN", "CRITICAL", "HALT"]
    subsystem: str
    started_at: datetime
    resolved_at: datetime | None = None
    duration_seconds: int | None = None
    telegram: IncidentTelegramView = Field(default_factory=IncidentTelegramView)
    events: tuple[IncidentEventView, ...] = ()


class IncidentsView(ReadModel):
    evidence: ResourceEvidence
    days: int
    incidents: tuple[IncidentView, ...] = ()
    open: int = 0
    last_24h: int = 0
    window_count: int = 0
    median_resolve_seconds: int | None = None
    last_halt_at: datetime | None = None
    observed_since: datetime | None = None


class GateRequirementView(ReadModel):
    key: str
    label: str
    current: float | None = None
    target: float | None = None
    unit: str = ""
    status: Literal["MET", "IN_PROGRESS", "NOT_EVALUATED"]
    source: Literal["OBSERVED", "RECORDED", "NONE"] = "NONE"
    evidence: str | None = None


class GateView(ReadModel):
    id: str
    name: str
    summary: str
    status: Literal["PASS", "IN_REVIEW", "IN_PROGRESS", "BLOCKED", "NOT_STARTED", "LOCKED"]
    signed_off_by: str | None = None
    signed_off_at: str | None = None
    note: str | None = None
    requirements: tuple[GateRequirementView, ...] = ()


class ReadinessView(ReadModel):
    evidence: ResourceEvidence
    gates: tuple[GateView, ...] = ()
    current_mode: str | None = None
    next_mode: str | None = None
    unmet_gates: tuple[str, ...] = ()
    next_review: str | None = None
    registry_present: bool = False


class AuditEntryView(ReadModel):
    seq: int
    at: datetime
    actor: str
    actor_class: str
    action: str
    resource: str
    reason: str
    result: str
    correlation_id: str | None = None
    source: str
    details: dict[str, Any] = Field(default_factory=dict)
    entry_hash: str


class AuditLogView(ReadModel):
    evidence: ResourceEvidence
    entries: tuple[AuditEntryView, ...] = ()
    total: int = 0
    offset: int = 0
    limit: int = 50
    hours: int = 24
    summary_entries: int = 0
    summary_operator: int = 0
    summary_system: int = 0
    summary_failed: int = 0
    chain_integrity: Literal["VERIFIED", "BROKEN", "UNKNOWN"] = "UNKNOWN"
    chain_checked: int = 0
    chain_broken_at: int | None = None
    actors: tuple[str, ...] = ()
    actions: tuple[str, ...] = ()
    results: tuple[str, ...] = ()


class ReleaseCheckView(ReadModel):
    key: str
    label: str
    status: Literal["PASS", "FAIL", "NOT_VERIFIED"]
    detail: str


class ReleaseLineageView(ReadModel):
    release: str
    git: str | None = None
    candidate: str | None = None
    deployed_at: str | None = None
    mode: str | None = None
    note: str | None = None


class ReleaseDetailView(ReadModel):
    evidence: ResourceEvidence
    release_id: str | None = None
    git_sha: str | None = None
    candidate_id: str | None = None
    strategy: str | None = None
    model: str | None = None
    config_hash: str | None = None
    risk_policy: str | None = None
    feature_schema: str | None = None
    bundle_digest: str | None = None
    host: str | None = None
    started_at: str | None = None
    mode: str | None = None
    packaged_at: datetime | None = None
    author: str | None = None
    checks: tuple[ReleaseCheckView, ...] = ()
    verified: bool | None = None
    lineage: tuple[ReleaseLineageView, ...] = ()
