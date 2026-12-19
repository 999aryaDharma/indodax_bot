export type Provenance = { source: string; revision: string };

export type ApiEnvelope<T> = {
  request_id: string;
  as_of: string;
  source_revision: string;
  status: "AVAILABLE" | "PARTIAL" | "UNAVAILABLE" | "EMPTY";
  data: T;
  provenance: Provenance;
};

export type ApiError = {
  code: string;
  message: string;
  retryable: boolean;
  details?: Record<string, unknown> | null;
};

export type ServiceState = "HEALTHY" | "WARNING" | "CRITICAL" | "UNKNOWN";
export type ResourceStatus =
  | "AVAILABLE"
  | "PARTIAL"
  | "UNAVAILABLE"
  | "UNKNOWN";
export type Freshness = "FRESH" | "STALE" | "UNKNOWN";

export type ResourceEvidence = {
  status: ResourceStatus;
  source: string;
  source_revision: string | null;
  as_of: string | null;
  source_updated_at: string | null;
  freshness: Freshness;
  reason: string | null;
};

export type ProductionOverview = {
  mode: string | null;
  release_id: string | null;
  market_health: ServiceState;
  venue_health: ServiceState;
  reconciliation_status: ResourceStatus;
  unknown_orders_count: number | null;
  risk_status: "HALTED" | "UNKNOWN" | "HEALTHY" | "WARNING" | "CRITICAL";
  release_verified?: boolean | null;
  reconciliation_updated_at?: string | null;
  reconciliation_healthy?: boolean | null;
};

export type BalanceView = {
  currency: string;
  available: string;
  hold: string;
  total: string;
};

export type PortfolioView = {
  evidence: ResourceEvidence;
  balances: BalanceView[];
  quote_available: string | null;
  quote_hold: string | null;
  quote_currency: string | null;
  equity: string | null;
  balance_authority: "AVAILABLE" | "UNAVAILABLE";
};

export type PositionView = {
  pair: string;
  base_qty: string;
  cost_basis: string;
  /** The trader's exit plan for the position; absent/null when unknown. */
  stop_loss?: string | null;
  take_profit?: string | null;
};
export type PositionsView = {
  evidence: ResourceEvidence;
  data: PositionView[];
  financial_authority: "AVAILABLE" | "UNAVAILABLE";
};

export type OrderView = {
  internal_order_id: string;
  client_order_id?: string | null;
  venue_order_id: string | null;
  pair: string;
  side: string;
  desired_qty: string;
  filled_qty: string;
  state: string;
  limit_price?: string | null;
  average_fill_price?: string | null;
  created_at?: string | null;
  updated_at?: string | null;
};
export type OrdersView = {
  evidence: ResourceEvidence;
  data: OrderView[];
  total: number | null;
  state_counts?: Record<string, number>;
  offset?: number;
  limit?: number;
};

export type ReconciliationView = {
  evidence: ResourceEvidence;
  healthy: boolean | null;
  mismatch_count: number | null;
};
export type RiskView = {
  evidence: ResourceEvidence;
  status: "HALTED" | "UNKNOWN";
  kill_switch_active: boolean | null;
  utilization: string | null;
  drawdown: string | null;
};
export type ReleaseView = {
  evidence: ResourceEvidence;
  status: "AVAILABLE" | "UNAVAILABLE";
  release_id: string | null;
  verified: boolean | null;
};
export type AuditView = {
  evidence: ResourceEvidence;
  last_event: Record<string, unknown> | null;
};

export type ProductionSnapshot = {
  overview: ProductionOverview;
  portfolio: PortfolioView;
  positions: PositionsView;
  orders: OrdersView;
  risk: RiskView;
  reconciliation: ReconciliationView;
  audit: AuditView;
};

export type FillView = {
  fill_id?: string;
  order_id?: string;
  pair?: string;
  side?: string;
  price?: string;
  qty?: string;
  fee?: string;
  fee_currency?: string;
  filled_at?: string;
};
export type FillsView = {
  evidence: ResourceEvidence;
  data: FillView[];
  total?: number;
  offset?: number;
  limit?: number;
};

export type SessionView = {
  evidence: ResourceEvidence;
  subject: string | null;
  actor_class: string | null;
  capabilities: string[];
};

export type CommandStateView = {
  evidence: ResourceEvidence;
  command_revision: number | null;
  entries_paused: boolean | null;
  adoption_revision: number | null;
  command_store_durable: boolean;
  can_control: boolean;
  command_scope: string | null;
  kill_switch_active?: boolean | null;
  effective_mode?: string | null;
};

export type AdoptionAssetView = {
  pair: string;
  asset: string;
  strategy_id: string;
  quantity: string;
  cost_basis: string | null;
  cost_basis_validity: string;
  baseline_price: string | null;
};
export type UnadoptedAssetView = {
  asset: string;
  pair: string;
  total_qty: string;
  mark_price: string | null;
  exposure_notional: string;
};
export type AdoptionProposalView = {
  proposal_id: string;
  proposal_hash: string;
  snapshot_revision: number;
  snapshot_server_time: string;
  created_at_utc: string;
  status: string;
  adopted_assets: AdoptionAssetView[];
  unadopted_assets: UnadoptedAssetView[];
  total_account_exposure: string;
};
export type AdoptionView = {
  evidence: ResourceEvidence;
  revision: number | null;
  owned_assets: AdoptionAssetView[];
  pending_proposals: AdoptionProposalView[];
  latest_adoption_id: string | null;
  latest_approved_at: string | null;
  latest_release_ref: string | null;
};

export type AgentKind = "TA" | "TA+ML" | "TA+DL" | "TA+ML+DL" | "UNKNOWN";
export type AgentView = {
  strategy_id: string;
  pair: string;
  status: string;
  kind: AgentKind;
  owned_qty: string | null;
  pending_approvals: number;
  last_signal_at: string | null;
  last_bar_at?: string | null;
};
export type AgentsView = { evidence: ResourceEvidence; data: AgentView[] };

export type ApprovalItemView = {
  proposal_id: string;
  proposal_hash: string;
  status: string;
  pair: string;
  side: string;
  quantity: string;
  limit_price: string | null;
  notional: string | null;
  strategy_id: string | null;
  agent_kind: string | null;
  plan_available: boolean;
  stop_loss: string | null;
  take_profit: string | null;
  stop_distance_pct: string | null;
  target_distance_pct: string | null;
  risk_amount: string | null;
  reward_risk: string | null;
  rationale: string[];
  signal_at: string | null;
  created_at: string;
  expires_at: string;
  decided_at: string | null;
  decided_by: string | null;
  decision_reason: string | null;
  /** After APPROVED: SUBMITTED/FILLED/BLOCKED/EXPIRED/AWAITING_EXECUTION/UNAVAILABLE; null otherwise. */
  execution_state: string | null;
  execution_reason: string | null;
  max_entry_price: string | null;
  entry_tolerance_pct: string | null;
  estimated_fee_rate: string | null;
  estimated_fees: string | null;
  risk_with_fees: string | null;
  pool_idr: string | null;
  notional_pool_pct: string | null;
  exposure_idr: string | null;
  current_mode: string | null;
};
/** Tonight's one-night entry permission (CR-20261219). */
export type NightPermissionView = {
  night: string;
  status: "ACTIVE" | "OFF" | "LAPSED" | "FINISHED";
  starts_at: string;
  ends_at: string;
  max_entries: number;
  max_risk_idr: string;
  used_entries: number;
  used_risk_idr: string;
  activated_by: string | null;
  end_reason: string | null;
  blocked_reason: string | null;
};
export type ApprovalsView = {
  evidence: ResourceEvidence;
  pending: ApprovalItemView[];
  recent: ApprovalItemView[];
  night_permission: NightPermissionView | null;
};
export type NightPermissionRequest = {
  request_id: string;
  reason: string;
  expected_revision: number;
  active: boolean;
};
export type ApprovalDecideRequest = {
  request_id: string;
  reason: string;
  expected_revision: number;
  proposal_id: string;
  decision: "APPROVE" | "REJECT";
  proposal_hash: string;
};

export type VenueMethodStat = { method: string; count: number; errors: number; last_at: string };
export type VenueHealthView = {
  evidence: ResourceEvidence;
  window_seconds: number | null;
  requests_total: number;
  errors_total: number;
  error_rate: string | null;
  latency_p50_ms: number | null;
  latency_p95_ms: number | null;
  last_success_at: string | null;
  last_error_at: string | null;
  last_error_kind: string | null;
  by_method: VenueMethodStat[];
  permission_scope: string;
  permission_scope_reason: string | null;
  trade_client_in_use?: boolean;
};

export type CommandStatus = "ACCEPTED" | "APPLIED" | "REJECTED" | "BLOCKED";

export type CommandReceipt = {
  schema_version: string;
  request_id: string;
  command_type: string;
  status: CommandStatus;
  actor: string;
  reason: string;
  expected_revision: number | string;
  effective_revision: number | string | null;
  created_at_utc: string;
  data: Record<string, unknown> | null;
  validation_issues: string[];
  audit_event_id: string | null;
};

export type PauseEntryRequest = {
  request_id: string;
  reason: string;
  expected_revision: number;
};

export type ResumeRequest = {
  request_id: string;
  reason: string;
  expected_revision: number;
  target_mode?: string;
};

export type KillSwitchRequest = {
  request_id: string;
  reason: string;
  expected_revision: number;
};

export type AllocationProposeRequest = {
  request_id: string;
  reason: string;
  expected_revision: number;
  purpose?: "ALLOCATION_UPDATE" | "NEW_RISK_PERIOD";
  policy_draft?: Record<string, unknown>;
  incident_review_ref?: string | null;
  release_ref?: string | null;
  new_initial_equity?: string | null;
};

export type AllocationDecideRequest = {
  request_id: string;
  reason: string;
  expected_revision: number;
  proposal_id: string;
  decision: "APPROVE" | "REJECT";
  proposal_hash?: string | null;
};

export type DrainCommandRequest = {
  request_id: string;
  reason: string;
  expected_revision: number;
  strategy_id: string;
};

export type AdoptionProposeRequest = {
  request_id: string;
  reason: string;
  expected_revision: number;
  assignments?: Array<Record<string, unknown>>;
  mark_prices?: Record<string, string>;
};

export type AdoptionDecideRequest = {
  request_id: string;
  reason: string;
  expected_revision: number;
  proposal_id: string;
  decision: "APPROVE" | "REJECT";
  proposal_hash?: string | null;
  release_ref?: string | null;
};

export type AssetValuationView = {
  currency: string;
  total: string;
  mark_price: string | null;
  value: string | null;
  weight: string | null;
};
export type ValuationView = {
  evidence: ResourceEvidence;
  quote_currency: string | null;
  equity: string | null;
  cash: string | null;
  exposure: string | null;
  exposure_fraction: string | null;
  assets: AssetValuationView[];
  unpriced: string[];
  marks_source: string | null;
  marks_as_of: string | null;
};
export type LedgerTradeView = {
  trade_id: string;
  pair: string;
  strategy_id: string | null;
  opened_at: string;
  closed_at: string;
  quantity: string;
  avg_buy_price: string;
  avg_sell_price: string;
  gross_pnl: string;
  fees: string;
  net_pnl: string;
  return_fraction: string;
};
export type LedgerEntryView = {
  entry_id: string;
  at: string;
  kind: "CAPITAL" | "DEPOSIT" | "BUY" | "SELL";
  pair: string | null;
  quantity: string | null;
  price: string | null;
  fee: string | null;
  cash_delta: string;
  cash_after: string;
};
export type LedgerView = {
  evidence: ResourceEvidence;
  currency: string | null;
  initial_cash: string | null;
  deposits: string | null;
  cash: string | null;
  bot_equity: string | null;
  gross_pnl: string | null;
  fees: string | null;
  net_pnl: string | null;
  closed_trades: number;
  winning_trades: number;
  entries_total: number;
  trades: LedgerTradeView[];
  entries: LedgerEntryView[];
};
export type EquityPointView = { at: string; equity: string; cash: string; exposure: string };
export type EquityHistoryView = {
  evidence: ResourceEvidence;
  range: string;
  points: EquityPointView[];
  observed_since: string | null;
  peak: string | null;
  peak_at: string | null;
  drawdown: string | null;
  day_open: string | null;
  day_open_basis: string | null;
  week_open: string | null;
  week_open_basis: string | null;
  daily_pnl: string | null;
  daily_pnl_fraction: string | null;
  total_points: number;
};
export type RiskLimitItemView = {
  key: string;
  label: string;
  used: string | null;
  limit: string | null;
  unit: "FRACTION" | "COUNT";
  utilization: string | null;
  status: "WITHIN_LIMIT" | "WARN" | "BREACH" | "UNAVAILABLE";
  basis: string | null;
};
export type RiskLimitsView = {
  evidence: ResourceEvidence;
  policy_id: string | null;
  policy_version: string | null;
  warn_at: string;
  items: RiskLimitItemView[];
};

export type IncidentSeverity = "INFO" | "CONTROL" | "WARN" | "CRITICAL" | "HALT";
export type IncidentEventView = {
  at: string;
  severity: IncidentSeverity;
  subsystem: string;
  message: string;
  payload: Record<string, unknown>;
};
export type IncidentTelegramView = {
  state: "NOT_SENT" | "SENT" | "ESCALATED" | "ACKED";
  sent: number;
  escalations: number;
  acked_by: string | null;
  last_sent_at: string | null;
};
export type IncidentView = {
  id: string;
  key: string;
  title: string;
  severity: IncidentSeverity;
  subsystem: string;
  started_at: string;
  resolved_at: string | null;
  duration_seconds: number | null;
  telegram: IncidentTelegramView;
  events: IncidentEventView[];
};
export type IncidentsView = {
  evidence: ResourceEvidence;
  days: number;
  incidents: IncidentView[];
  open: number;
  last_24h: number;
  window_count: number;
  median_resolve_seconds: number | null;
  last_halt_at: string | null;
  observed_since: string | null;
};

export type GateRequirementView = {
  key: string;
  label: string;
  current: number | null;
  target: number | null;
  unit: string;
  status: "MET" | "IN_PROGRESS" | "NOT_EVALUATED";
  source: "OBSERVED" | "RECORDED" | "NONE";
  evidence: string | null;
};
export type GateStatus = "PASS" | "IN_REVIEW" | "IN_PROGRESS" | "BLOCKED" | "NOT_STARTED" | "LOCKED";
export type GateView = {
  id: string;
  name: string;
  summary: string;
  status: GateStatus;
  signed_off_by: string | null;
  signed_off_at: string | null;
  note: string | null;
  requirements: GateRequirementView[];
};
export type ReadinessView = {
  evidence: ResourceEvidence;
  gates: GateView[];
  current_mode: string | null;
  next_mode: string | null;
  unmet_gates: string[];
  next_review: string | null;
  registry_present: boolean;
};

export type ReconCheckView = {
  key: string;
  label: string;
  internal: string | null;
  venue: string | null;
  delta: string | null;
  result: "MATCH" | "MISMATCH" | "UNAVAILABLE";
};
export type ReconRunView = {
  revision: number;
  at: string;
  duration_ms: number;
  result: "MATCH" | "MISMATCH" | "UNAVAILABLE";
  deltas: string[];
  reason: string | null;
};
export type ReconDetailView = {
  evidence: ResourceEvidence;
  cadence_seconds: number | null;
  result: "MATCH" | "MISMATCH" | "UNAVAILABLE" | null;
  action_taken: string | null;
  last_run_at: string | null;
  revision: number | null;
  duration_ms: number | null;
  consecutive_ok: number | null;
  last_healthy_at: string | null;
  checks: ReconCheckView[];
  runs: ReconRunView[];
  duration_p95_ms: number | null;
  duration_max_ms: number | null;
};

export type AuditEntryView = {
  seq: number;
  at: string;
  actor: string;
  actor_class: string;
  action: string;
  resource: string;
  reason: string;
  result: string;
  correlation_id: string | null;
  source: string;
  details: Record<string, unknown>;
  entry_hash: string;
};
export type AuditLogView = {
  evidence: ResourceEvidence;
  entries: AuditEntryView[];
  total: number;
  offset: number;
  limit: number;
  hours: number;
  summary_entries: number;
  summary_operator: number;
  summary_system: number;
  summary_failed: number;
  chain_integrity: "VERIFIED" | "BROKEN" | "UNKNOWN";
  chain_checked: number;
  chain_broken_at: number | null;
  actors: string[];
  actions: string[];
  results: string[];
};

export type ReleaseCheckView = {
  key: string;
  label: string;
  status: "PASS" | "FAIL" | "NOT_VERIFIED";
  detail: string;
};
export type ReleaseLineageView = {
  release: string;
  git: string | null;
  candidate: string | null;
  deployed_at: string | null;
  mode: string | null;
  note: string | null;
};
export type ReleaseDetailView = {
  evidence: ResourceEvidence;
  release_id: string | null;
  git_sha: string | null;
  candidate_id: string | null;
  strategy: string | null;
  model: string | null;
  config_hash: string | null;
  risk_policy: string | null;
  feature_schema: string | null;
  bundle_digest: string | null;
  host: string | null;
  started_at: string | null;
  mode: string | null;
  packaged_at: string | null;
  author: string | null;
  checks: ReleaseCheckView[];
  verified: boolean | null;
  lineage: ReleaseLineageView[];
};
