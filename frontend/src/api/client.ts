import type {
  AdoptionAssetView,
  AdoptionDecideRequest,
  AdoptionProposalView,
  AdoptionProposeRequest,
  AdoptionView,
  AgentsView,
  AgentView,
  ApprovalDecideRequest,
  ApprovalItemView,
  ApprovalsView,
  AllocationDecideRequest,
  AllocationProposeRequest,
  ApiEnvelope,
  ApiError,
  AuditView,
  CommandReceipt,
  CommandStateView,
  NightPermissionRequest,
  NightPermissionView,
  DrainCommandRequest,
  FillsView,
  KillSwitchRequest,
  OrdersView,
  PauseEntryRequest,
  PortfolioView,
  PositionsView,
  ProductionOverview,
  ProductionSnapshot,
  ReconciliationView,
  ReleaseView,
  ResourceEvidence,
  ResumeRequest,
  RiskView,
  SessionView,
  VenueHealthView,
  UnadoptedAssetView,
  ValuationView,
  LedgerView,
  EquityHistoryView,
  RiskLimitsView,
  ReconDetailView,
  IncidentsView,
  ReadinessView,
  AuditLogView,
  ReleaseDetailView,
} from "./types";

const baseUrl = "/api/v1";

export class ControlPlaneError extends Error {
  constructor(
    readonly code: string,
    message: string,
    readonly retryable: boolean,
    readonly requestId: string | null,
  ) {
    super(message);
    this.name = "ControlPlaneError";
  }
}

const serviceStates = new Set(["HEALTHY", "WARNING", "CRITICAL", "UNKNOWN"]);
const resourceStatuses = new Set([
  "AVAILABLE",
  "PARTIAL",
  "UNAVAILABLE",
  "UNKNOWN",
]);
const envelopeStatuses = new Set([
  "AVAILABLE",
  "PARTIAL",
  "UNAVAILABLE",
  "EMPTY",
]);

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === "object" && value !== null && !Array.isArray(value);
}

function nonEmptyString(value: unknown): value is string {
  return typeof value === "string" && value.trim().length > 0;
}

function isNullableString(value: unknown): value is string | null {
  return value === null || typeof value === "string";
}

function isDecimal(value: unknown): value is string {
  return typeof value === "string" && /^-?\d+(?:\.\d+)?$/.test(value);
}

function isNullableDecimal(value: unknown): value is string | null {
  return value === null || isDecimal(value);
}

function isTimestamp(value: unknown): value is string {
  return (
    typeof value === "string" &&
    /(?:Z|[+-]\d{2}:\d{2})$/i.test(value) &&
    Number.isFinite(Date.parse(value))
  );
}

function isEvidence(value: unknown): value is ResourceEvidence {
  return (
    isRecord(value) &&
    typeof value.status === "string" &&
    resourceStatuses.has(value.status) &&
    nonEmptyString(value.source) &&
    isNullableString(value.source_revision) &&
    (value.as_of === null || isTimestamp(value.as_of)) &&
    (value.source_updated_at === null ||
      isTimestamp(value.source_updated_at)) &&
    ["FRESH", "STALE", "UNKNOWN"].includes(String(value.freshness)) &&
    isNullableString(value.reason)
  );
}

function isOverview(value: unknown): value is ProductionOverview {
  return (
    isRecord(value) &&
    (value.mode === null || typeof value.mode === "string") &&
    (value.release_id === null || typeof value.release_id === "string") &&
    [value.market_health, value.venue_health].every(
      (state) => typeof state === "string" && serviceStates.has(state),
    ) &&
    typeof value.reconciliation_status === "string" &&
    resourceStatuses.has(value.reconciliation_status) &&
    (value.unknown_orders_count === null ||
      (Number.isSafeInteger(value.unknown_orders_count) &&
        Number(value.unknown_orders_count) >= 0)) &&
    ["HALTED", "UNKNOWN", "HEALTHY", "WARNING", "CRITICAL"].includes(String(value.risk_status))
  );
}

function isPortfolio(value: unknown): value is PortfolioView {
  return (
    isRecord(value) &&
    isEvidence(value.evidence) &&
    Array.isArray(value.balances) &&
    value.balances.every(
      (balance) =>
        isRecord(balance) &&
        nonEmptyString(balance.currency) &&
        isDecimal(balance.available) &&
        isDecimal(balance.hold) &&
        isDecimal(balance.total),
    ) &&
    isNullableDecimal(value.quote_available) &&
    isNullableDecimal(value.quote_hold) &&
    isNullableString(value.quote_currency) &&
    isNullableDecimal(value.equity) &&
    ["AVAILABLE", "UNAVAILABLE"].includes(String(value.balance_authority))
  );
}

function isPositions(value: unknown): value is PositionsView {
  return (
    isRecord(value) &&
    isEvidence(value.evidence) &&
    Array.isArray(value.data) &&
    value.data.every(
      (position) =>
        isRecord(position) &&
        nonEmptyString(position.pair) &&
        isDecimal(position.base_qty) &&
        isDecimal(position.cost_basis),
    ) &&
    ["AVAILABLE", "UNAVAILABLE"].includes(String(value.financial_authority))
  );
}

function isOrders(value: unknown): value is OrdersView {
  return (
    isRecord(value) &&
    isEvidence(value.evidence) &&
    Array.isArray(value.data) &&
    value.data.every(
      (order) =>
        isRecord(order) &&
        nonEmptyString(order.internal_order_id) &&
        (order.client_order_id === undefined || isNullableString(order.client_order_id)) &&
        isNullableString(order.venue_order_id) &&
        nonEmptyString(order.pair) &&
        nonEmptyString(order.side) &&
        isDecimal(order.desired_qty) &&
        isDecimal(order.filled_qty) &&
        nonEmptyString(order.state),
    ) &&
    (value.total === null ||
      (Number.isSafeInteger(value.total) && Number(value.total) >= 0)) &&
    (value.offset === undefined ||
      (Number.isSafeInteger(value.offset) && Number(value.offset) >= 0)) &&
    (value.limit === undefined ||
      (Number.isSafeInteger(value.limit) && Number(value.limit) > 0))
  );
}

function isReconciliation(value: unknown): value is ReconciliationView {
  return (
    isRecord(value) &&
    isEvidence(value.evidence) &&
    (typeof value.healthy === "boolean" || value.healthy === null) &&
    (value.mismatch_count === null ||
      (Number.isSafeInteger(value.mismatch_count) &&
        Number(value.mismatch_count) >= 0))
  );
}

function isRisk(value: unknown): value is RiskView {
  return (
    isRecord(value) &&
    isEvidence(value.evidence) &&
    (value.status === "HALTED" || value.status === "UNKNOWN") &&
    (typeof value.kill_switch_active === "boolean" ||
      value.kill_switch_active === null) &&
    isNullableDecimal(value.utilization) &&
    isNullableDecimal(value.drawdown)
  );
}

function isRelease(value: unknown): value is ReleaseView {
  return (
    isRecord(value) &&
    isEvidence(value.evidence) &&
    ["AVAILABLE", "UNAVAILABLE"].includes(String(value.status)) &&
    isNullableString(value.release_id) &&
    (typeof value.verified === "boolean" || value.verified === null)
  );
}

function isAudit(value: unknown): value is AuditView {
  return (
    isRecord(value) &&
    isEvidence(value.evidence) &&
    (value.last_event === null || isRecord(value.last_event))
  );
}

function isOptionalDecimal(value: unknown): boolean {
  return value === undefined || isDecimal(value);
}

function isOptionalString(value: unknown): boolean {
  return value === undefined || typeof value === "string";
}

function isOptionalCount(value: unknown): boolean {
  return (
    value === undefined ||
    (Number.isSafeInteger(value) && Number(value) >= 0)
  );
}

function isFills(value: unknown): value is FillsView {
  return (
    isRecord(value) &&
    isEvidence(value.evidence) &&
    Array.isArray(value.data) &&
    value.data.every(
      (fill) =>
        isRecord(fill) &&
        ["fill_id", "order_id", "pair", "side", "fee_currency"].every((key) =>
          isOptionalString(fill[key]),
        ) &&
        ["price", "qty", "fee"].every((key) => isOptionalDecimal(fill[key])) &&
        (fill.filled_at === undefined || isTimestamp(fill.filled_at)),
    ) &&
    isOptionalCount(value.total) &&
    isOptionalCount(value.offset) &&
    isOptionalCount(value.limit)
  );
}

function isNullableCount(value: unknown): value is number | null {
  return (
    value === null || (Number.isSafeInteger(value) && Number(value) >= 0)
  );
}

function isSession(value: unknown): value is SessionView {
  return (
    isRecord(value) &&
    isEvidence(value.evidence) &&
    isNullableString(value.subject) &&
    isNullableString(value.actor_class) &&
    Array.isArray(value.capabilities) &&
    value.capabilities.every((capability) => typeof capability === "string")
  );
}

function isCommandState(value: unknown): value is CommandStateView {
  return (
    isRecord(value) &&
    isEvidence(value.evidence) &&
    isNullableCount(value.command_revision) &&
    (typeof value.entries_paused === "boolean" ||
      value.entries_paused === null) &&
    isNullableCount(value.adoption_revision) &&
    typeof value.command_store_durable === "boolean" &&
    typeof value.can_control === "boolean" &&
    isNullableString(value.command_scope)
  );
}

function isAdoptionAsset(value: unknown): value is AdoptionAssetView {
  return (
    isRecord(value) &&
    nonEmptyString(value.pair) &&
    nonEmptyString(value.asset) &&
    nonEmptyString(value.strategy_id) &&
    isDecimal(value.quantity) &&
    isNullableDecimal(value.cost_basis) &&
    nonEmptyString(value.cost_basis_validity) &&
    isNullableDecimal(value.baseline_price)
  );
}

function isUnadoptedAsset(value: unknown): value is UnadoptedAssetView {
  return (
    isRecord(value) &&
    nonEmptyString(value.asset) &&
    nonEmptyString(value.pair) &&
    isDecimal(value.total_qty) &&
    isNullableDecimal(value.mark_price) &&
    isDecimal(value.exposure_notional)
  );
}

function isAdoptionProposal(value: unknown): value is AdoptionProposalView {
  return (
    isRecord(value) &&
    nonEmptyString(value.proposal_id) &&
    typeof value.proposal_hash === "string" &&
    /^[0-9a-f]{64}$/.test(value.proposal_hash) &&
    Number.isSafeInteger(value.snapshot_revision) &&
    isTimestamp(value.snapshot_server_time) &&
    isTimestamp(value.created_at_utc) &&
    nonEmptyString(value.status) &&
    Array.isArray(value.adopted_assets) &&
    value.adopted_assets.every(isAdoptionAsset) &&
    Array.isArray(value.unadopted_assets) &&
    value.unadopted_assets.every(isUnadoptedAsset) &&
    isDecimal(value.total_account_exposure)
  );
}

const AGENT_KINDS = ["TA", "TA+ML", "TA+DL", "TA+ML+DL", "UNKNOWN"];

function isAgent(value: unknown): value is AgentView {
  return (
    isRecord(value) &&
    nonEmptyString(value.strategy_id) &&
    nonEmptyString(value.pair) &&
    nonEmptyString(value.status) &&
    typeof value.kind === "string" &&
    AGENT_KINDS.includes(value.kind) &&
    isNullableDecimal(value.owned_qty) &&
    Number.isSafeInteger(value.pending_approvals) &&
    (value.pending_approvals as number) >= 0 &&
    (value.last_signal_at === null || isTimestamp(value.last_signal_at)) &&
    (value.last_bar_at == null || isTimestamp(value.last_bar_at))
  );
}

function isAgents(value: unknown): value is AgentsView {
  return (
    isRecord(value) &&
    isEvidence(value.evidence) &&
    Array.isArray(value.data) &&
    value.data.every(isAgent)
  );
}

function isApprovalItem(value: unknown): value is ApprovalItemView {
  return (
    isRecord(value) &&
    nonEmptyString(value.proposal_id) &&
    typeof value.proposal_hash === "string" &&
    /^[0-9a-f]{64}$/.test(value.proposal_hash) &&
    nonEmptyString(value.status) &&
    nonEmptyString(value.pair) &&
    nonEmptyString(value.side) &&
    isDecimal(value.quantity) &&
    isNullableDecimal(value.limit_price) &&
    isNullableDecimal(value.notional) &&
    isNullableString(value.strategy_id) &&
    isNullableString(value.agent_kind) &&
    typeof value.plan_available === "boolean" &&
    isNullableDecimal(value.stop_loss) &&
    isNullableDecimal(value.take_profit) &&
    isNullableDecimal(value.stop_distance_pct) &&
    isNullableDecimal(value.target_distance_pct) &&
    isNullableDecimal(value.risk_amount) &&
    isNullableDecimal(value.reward_risk) &&
    Array.isArray(value.rationale) &&
    value.rationale.every((line) => typeof line === "string") &&
    (value.signal_at === null || isTimestamp(value.signal_at)) &&
    isTimestamp(value.created_at) &&
    isTimestamp(value.expires_at) &&
    (value.decided_at === null || isTimestamp(value.decided_at)) &&
    isNullableString(value.decided_by) &&
    isNullableString(value.decision_reason)
  );
}

function isNightPermission(value: unknown): value is NightPermissionView {
  return (
    isRecord(value) &&
    ["ACTIVE", "OFF", "LAPSED", "FINISHED"].includes(String(value.status)) &&
    isTimestamp(value.starts_at) &&
    isTimestamp(value.ends_at) &&
    typeof value.max_entries === "number" &&
    typeof value.used_entries === "number" &&
    isDecimal(value.max_risk_idr) &&
    isDecimal(value.used_risk_idr) &&
    isNullableString(value.end_reason) &&
    isNullableString(value.blocked_reason)
  );
}

function isApprovals(value: unknown): value is ApprovalsView {
  return (
    isRecord(value) &&
    (value.night_permission == null || isNightPermission(value.night_permission)) &&
    isEvidence(value.evidence) &&
    Array.isArray(value.pending) &&
    value.pending.every(isApprovalItem) &&
    Array.isArray(value.recent) &&
    value.recent.every(isApprovalItem)
  );
}

function isNullableNumber(value: unknown): value is number | null {
  return value === null || (typeof value === "number" && Number.isFinite(value) && value >= 0);
}

function isVenueHealth(value: unknown): value is VenueHealthView {
  return (
    isRecord(value) &&
    isEvidence(value.evidence) &&
    isNullableCount(value.window_seconds) &&
    Number.isSafeInteger(value.requests_total) &&
    Number.isSafeInteger(value.errors_total) &&
    (value.error_rate === null || isDecimal(value.error_rate)) &&
    isNullableNumber(value.latency_p50_ms) &&
    isNullableNumber(value.latency_p95_ms) &&
    (value.last_success_at === null || isTimestamp(value.last_success_at)) &&
    (value.last_error_at === null || isTimestamp(value.last_error_at)) &&
    isNullableString(value.last_error_kind) &&
    Array.isArray(value.by_method) &&
    value.by_method.every(
      (row) =>
        isRecord(row) &&
        nonEmptyString(row.method) &&
        Number.isSafeInteger(row.count) &&
        Number.isSafeInteger(row.errors) &&
        isTimestamp(row.last_at),
    ) &&
    nonEmptyString(value.permission_scope) &&
    isNullableString(value.permission_scope_reason) &&
    (value.trade_client_in_use === undefined || typeof value.trade_client_in_use === "boolean")
  );
}

function isAdoption(value: unknown): value is AdoptionView {
  return (
    isRecord(value) &&
    isEvidence(value.evidence) &&
    isNullableCount(value.revision) &&
    Array.isArray(value.owned_assets) &&
    value.owned_assets.every(isAdoptionAsset) &&
    Array.isArray(value.pending_proposals) &&
    value.pending_proposals.every(isAdoptionProposal) &&
    isNullableString(value.latest_adoption_id) &&
    (value.latest_approved_at === null || isTimestamp(value.latest_approved_at)) &&
    isNullableString(value.latest_release_ref)
  );
}

function parseEnvelope<T>(
  body: unknown,
  isData: (value: unknown) => value is T,
): ApiEnvelope<T> {
  if (
    !isRecord(body) ||
    !isRecord(body.provenance) ||
    !isData(body.data) ||
    !nonEmptyString(body.request_id) ||
    !isTimestamp(body.as_of) ||
    !nonEmptyString(body.source_revision) ||
    typeof body.status !== "string" ||
    !envelopeStatuses.has(body.status) ||
    !nonEmptyString(body.provenance.source) ||
    !nonEmptyString(body.provenance.revision)
  ) {
    throw new ControlPlaneError(
      "INVALID_RESPONSE",
      "Production API returned a malformed read model.",
      false,
      null,
    );
  }
  return body as ApiEnvelope<T>;
}

async function getEnvelope<T>(
  path: string,
  isData: (value: unknown) => value is T,
  signal?: AbortSignal,
): Promise<ApiEnvelope<T>> {
  const id =
    globalThis.crypto?.randomUUID?.() ??
    `req-${Date.now()}-${Math.random().toString(16).slice(2)}`;
  let response: Response;
  try {
    response = await fetch(`${baseUrl}${path}`, {
      method: "GET",
      headers: { Accept: "application/json", "X-Request-ID": id },
      credentials: "omit",
      cache: "no-store",
      signal,
    });
  } catch {
    throw new ControlPlaneError(
      "API_UNAVAILABLE",
      "Control-plane API is unreachable.",
      true,
      id,
    );
  }

  const body: unknown = await response.json().catch(() => null);
  if (response.status === 404 && isRecord(body) && body.detail === "Not Found") {
    // FastAPI's own 404: the route does not exist in the running backend (a record that is missing says so by code).
    throw new ControlPlaneError("ENDPOINT_NOT_SERVED", `The running backend does not serve ${path.split("?")[0]}. It was started before this build; restart the local stack to load the current API.`, false, id);
  }
  if (!response.ok) {
    const error = isRecord(body)
      ? ((isRecord(body.error)
          ? body.error
          : isRecord(body.detail)
            ? body.detail
            : null) as ApiError | null)
      : null;
    throw new ControlPlaneError(
      typeof error?.code === "string" ? error.code : "REQUEST_FAILED",
      typeof error?.message === "string"
        ? error.message
        : `Request failed (${response.status}).`,
      typeof error?.retryable === "boolean"
        ? error.retryable
        : response.status >= 500,
      id,
    );
  }
  try {
    return parseEnvelope(body, isData);
  } catch (error) {
    if (error instanceof ControlPlaneError) {
      throw new ControlPlaneError(
        error.code,
        error.message,
        error.retryable,
        id,
      );
    }
    throw new ControlPlaneError(
      "INVALID_RESPONSE",
      "Production API returned a malformed read model.",
      false,
      id,
    );
  }
}

export function overviewDataForDisplay(
  snapshot: ApiEnvelope<ProductionOverview>,
): ProductionOverview | undefined {
  return snapshot.status === "AVAILABLE" || snapshot.status === "PARTIAL"
    ? snapshot.data
    : undefined;
}

export const getProductionOverview = (signal?: AbortSignal) =>
  getEnvelope("/production/overview", isOverview, signal);
export const getProductionSnapshot = (signal?: AbortSignal) =>
  getEnvelope("/production/snapshot", isSnapshot, signal);

function isSnapshot(value: unknown): value is ProductionSnapshot {
  return (
    isRecord(value) &&
    isOverview(value.overview) &&
    isPortfolio(value.portfolio) &&
    isPositions(value.positions) &&
    isOrders(value.orders) &&
    isRisk(value.risk) &&
    isReconciliation(value.reconciliation) &&
    isAudit(value.audit)
  );
}

export function snapshotResource<T extends { evidence: ResourceEvidence }>(
  snapshot: ApiEnvelope<ProductionSnapshot>,
  data: T,
): ApiEnvelope<T> {
  return {
    ...snapshot,
    data,
    status:
      data.evidence.status === "UNKNOWN" ? "UNAVAILABLE" : data.evidence.status,
  };
}
export const getProductionPortfolio = (signal?: AbortSignal) =>
  getEnvelope("/production/portfolio", isPortfolio, signal);
export const getProductionPositions = (signal?: AbortSignal) =>
  getEnvelope("/production/positions", isPositions, signal);
export const getProductionReconciliation = (signal?: AbortSignal) =>
  getEnvelope("/production/reconciliation", isReconciliation, signal);
export const getProductionRisk = (signal?: AbortSignal) =>
  getEnvelope("/production/risk", isRisk, signal);
export const getProductionRelease = (signal?: AbortSignal) =>
  getEnvelope("/production/release", isRelease, signal);
export const getProductionAudit = (signal?: AbortSignal) =>
  getEnvelope("/production/audit", isAudit, signal);
export const getProductionOrdersPage = (
  offset = 0,
  limit = 50,
  signal?: AbortSignal,
) =>
  getEnvelope(
    `/production/orders/page?offset=${offset}&limit=${limit}`,
    isOrders,
    signal,
  );

export const getProductionFillsPage = (
  offset = 0,
  limit = 50,
  signal?: AbortSignal,
) =>
  getEnvelope(
    `/production/fills/page?offset=${offset}&limit=${limit}`,
    isFills,
    signal,
  );
export const getProductionSession = (signal?: AbortSignal) =>
  getEnvelope("/production/session", isSession, signal);
export const getProductionCommandState = (signal?: AbortSignal) =>
  getEnvelope("/production/command-state", isCommandState, signal);
export const getProductionAgents = (signal?: AbortSignal) =>
  getEnvelope("/production/agents", isAgents, signal);
export const getProductionApprovals = (signal?: AbortSignal) =>
  getEnvelope("/production/approvals", isApprovals, signal);
export const getProductionVenueHealth = (signal?: AbortSignal) =>
  getEnvelope("/production/venue-health", isVenueHealth, signal);
export const getProductionAdoption = (signal?: AbortSignal) =>
  getEnvelope("/production/adoption", isAdoption, signal);

function isCommandReceipt(value: unknown): value is CommandReceipt {
  return (
    isRecord(value) &&
    nonEmptyString(value.schema_version) &&
    nonEmptyString(value.request_id) &&
    nonEmptyString(value.command_type) &&
    typeof value.status === "string" &&
    ["ACCEPTED", "APPLIED", "REJECTED", "BLOCKED"].includes(value.status) &&
    nonEmptyString(value.actor) &&
    typeof value.reason === "string" &&
    (typeof value.expected_revision === "number" ||
      typeof value.expected_revision === "string") &&
    isTimestamp(value.created_at_utc) &&
    Array.isArray(value.validation_issues)
  );
}

export async function postProductionCommand<T>(
  path: string,
  payload: T,
  signal?: AbortSignal,
): Promise<CommandReceipt> {
  const reqId =
    isRecord(payload) &&
    typeof payload.request_id === "string" &&
    payload.request_id.length > 0
      ? payload.request_id
      : (globalThis.crypto?.randomUUID?.() ??
        `cmd-${Date.now()}-${Math.random().toString(16).slice(2)}`);
  let response: Response;
  try {
    response = await fetch(`${baseUrl}/production/commands${path}`, {
      method: "POST",
      headers: {
        "Content-Type": "application/json",
        Accept: "application/json",
        "X-Request-ID": reqId,
      },
      credentials: "omit",
      cache: "no-store",
      body: JSON.stringify(payload),
      signal,
    });
  } catch {
    throw new ControlPlaneError(
      "API_UNAVAILABLE",
      "Control-plane command API is unreachable.",
      true,
      reqId,
    );
  }

  const body: unknown = await response.json().catch(() => null);
  if (response.status === 404 && isRecord(body) && body.detail === "Not Found") {
    // FastAPI's own 404: the route does not exist in the running backend (a record that is missing says so by code).
    throw new ControlPlaneError("ENDPOINT_NOT_SERVED", `The running backend does not serve ${path.split("?")[0]}. It was started before this build; restart the local stack to load the current API.`, false, reqId);
  }
  if (!response.ok) {
    const error = isRecord(body)
      ? ((isRecord(body.error)
          ? body.error
          : isRecord(body.detail)
            ? body.detail
            : null) as ApiError | null)
      : null;
    throw new ControlPlaneError(
      typeof error?.code === "string" ? error.code : "COMMAND_FAILED",
      typeof error?.message === "string"
        ? error.message
        : `Command failed (${response.status}).`,
      typeof error?.retryable === "boolean"
        ? error.retryable
        : response.status >= 500,
      reqId,
    );
  }
  if (!isCommandReceipt(body)) {
    throw new ControlPlaneError(
      "INVALID_RESPONSE",
      "Production command API returned a malformed receipt.",
      false,
      reqId,
    );
  }
  return body;
}

export const postPauseEntry = (
  payload: PauseEntryRequest,
  signal?: AbortSignal,
) => postProductionCommand("/pause-entry", payload, signal);
export const postNightPermission = (payload: NightPermissionRequest, signal?: AbortSignal) =>
  postProductionCommand("/night-permission", payload, signal);
export const postResume = (payload: ResumeRequest, signal?: AbortSignal) =>
  postProductionCommand("/resume", payload, signal);
export const postKillSwitch = (
  payload: KillSwitchRequest,
  signal?: AbortSignal,
) => postProductionCommand("/kill-switch", payload, signal);
export const postKillSwitchReset = (
  payload: KillSwitchRequest,
  signal?: AbortSignal,
) => postProductionCommand("/kill-switch/reset", payload, signal);
export const postAllocationPropose = (
  payload: AllocationProposeRequest,
  signal?: AbortSignal,
) => postProductionCommand("/allocation/propose", payload, signal);
export const postAllocationDecide = (
  payload: AllocationDecideRequest,
  signal?: AbortSignal,
) => postProductionCommand("/allocation/decide", payload, signal);
export const postStrategyDrain = (
  strategyId: string,
  payload: DrainCommandRequest,
  signal?: AbortSignal,
) =>
  postProductionCommand(
    `/strategies/${encodeURIComponent(strategyId)}/drain`,
    payload,
    signal,
  );
export const postAdoptionPropose = (
  payload: AdoptionProposeRequest,
  signal?: AbortSignal,
) => postProductionCommand("/adoption/propose", payload, signal);
export const postAdoptionDecide = (
  payload: AdoptionDecideRequest,
  signal?: AbortSignal,
) => postProductionCommand("/adoption/decide", payload, signal);
export const postApprovalDecide = (
  payload: ApprovalDecideRequest,
  signal?: AbortSignal,
) => postProductionCommand("/approvals/decide", payload, signal);


const isNullableTimestamp = (value: unknown): value is string | null => value === null || isTimestamp(value);

function isValuation(value: unknown): value is ValuationView {
  return (
    isRecord(value) &&
    isEvidence(value.evidence) &&
    isNullableString(value.quote_currency) &&
    isNullableDecimal(value.equity) &&
    isNullableDecimal(value.cash) &&
    isNullableDecimal(value.exposure) &&
    isNullableDecimal(value.exposure_fraction) &&
    Array.isArray(value.assets) &&
    value.assets.every(
      (asset) =>
        isRecord(asset) &&
        typeof asset.currency === "string" &&
        isDecimal(asset.total) &&
        isNullableDecimal(asset.mark_price) &&
        isNullableDecimal(asset.value) &&
        isNullableDecimal(asset.weight),
    ) &&
    Array.isArray(value.unpriced) &&
    isNullableString(value.marks_source) &&
    isNullableTimestamp(value.marks_as_of)
  );
}

function isLedger(value: unknown): value is LedgerView {
  return (
    isRecord(value) &&
    isEvidence(value.evidence) &&
    isNullableString(value.currency) &&
    ["initial_cash", "deposits", "cash", "bot_equity", "gross_pnl", "fees", "net_pnl"].every((key) => isNullableDecimal(value[key])) &&
    ["closed_trades", "winning_trades", "entries_total"].every((key) => Number.isSafeInteger(value[key])) &&
    Array.isArray(value.trades) &&
    value.trades.every(
      (trade) =>
        isRecord(trade) &&
        typeof trade.trade_id === "string" &&
        typeof trade.pair === "string" &&
        isNullableString(trade.strategy_id) &&
        isTimestamp(trade.opened_at) &&
        isTimestamp(trade.closed_at) &&
        ["quantity", "avg_buy_price", "avg_sell_price", "gross_pnl", "fees", "net_pnl", "return_fraction"].every((key) => isDecimal(trade[key])),
    ) &&
    Array.isArray(value.entries) &&
    value.entries.every(
      (entry) =>
        isRecord(entry) &&
        typeof entry.entry_id === "string" &&
        isTimestamp(entry.at) &&
        ["CAPITAL", "DEPOSIT", "BUY", "SELL"].includes(String(entry.kind)) &&
        isNullableString(entry.pair) &&
        ["quantity", "price", "fee"].every((key) => isNullableDecimal(entry[key])) &&
        isDecimal(entry.cash_delta) &&
        isDecimal(entry.cash_after),
    )
  );
}

export const getProductionLedger = (signal?: AbortSignal) =>
  getEnvelope("/production/ledger", isLedger, signal);

function isEquityHistory(value: unknown): value is EquityHistoryView {
  return (
    isRecord(value) &&
    isEvidence(value.evidence) &&
    typeof value.range === "string" &&
    Array.isArray(value.points) &&
    value.points.every(
      (point) =>
        isRecord(point) &&
        isTimestamp(point.at) &&
        isDecimal(point.equity) &&
        isDecimal(point.cash) &&
        isDecimal(point.exposure),
    ) &&
    isNullableTimestamp(value.observed_since) &&
    isNullableDecimal(value.peak) &&
    isNullableTimestamp(value.peak_at) &&
    isNullableDecimal(value.drawdown) &&
    isNullableDecimal(value.day_open) &&
    isNullableString(value.day_open_basis) &&
    isNullableDecimal(value.week_open) &&
    isNullableString(value.week_open_basis) &&
    isNullableDecimal(value.daily_pnl) &&
    isNullableDecimal(value.daily_pnl_fraction) &&
    Number.isSafeInteger(value.total_points)
  );
}

function isRiskLimits(value: unknown): value is RiskLimitsView {
  return (
    isRecord(value) &&
    isEvidence(value.evidence) &&
    isNullableString(value.policy_id) &&
    isNullableString(value.policy_version) &&
    isDecimal(value.warn_at) &&
    Array.isArray(value.items) &&
    value.items.every(
      (item) =>
        isRecord(item) &&
        typeof item.key === "string" &&
        typeof item.label === "string" &&
        isNullableDecimal(item.used) &&
        isNullableDecimal(item.limit) &&
        (item.unit === "FRACTION" || item.unit === "COUNT") &&
        isNullableDecimal(item.utilization) &&
        ["WITHIN_LIMIT", "WARN", "BREACH", "UNAVAILABLE"].includes(String(item.status)) &&
        isNullableString(item.basis),
    )
  );
}

export const getProductionValuation = (signal?: AbortSignal) =>
  getEnvelope("/production/valuation", isValuation, signal);
export const getProductionEquityHistory = (range: string, signal?: AbortSignal) =>
  getEnvelope(`/production/equity-history?range=${encodeURIComponent(range)}`, isEquityHistory, signal);
export const getProductionRiskLimits = (signal?: AbortSignal) =>
  getEnvelope("/production/risk-limits", isRiskLimits, signal);

const RESULTS = ["MATCH", "MISMATCH", "UNAVAILABLE"];
function isReconDetail(value: unknown): value is ReconDetailView {
  return (
    isRecord(value) &&
    isEvidence(value.evidence) &&
    (value.cadence_seconds === null || Number.isSafeInteger(value.cadence_seconds)) &&
    (value.result === null || RESULTS.includes(String(value.result))) &&
    isNullableString(value.action_taken) &&
    isNullableTimestamp(value.last_run_at) &&
    (value.revision === null || Number.isSafeInteger(value.revision)) &&
    isNullableNumber(value.duration_ms) &&
    (value.consecutive_ok === null || Number.isSafeInteger(value.consecutive_ok)) &&
    isNullableTimestamp(value.last_healthy_at) &&
    Array.isArray(value.checks) &&
    value.checks.every(
      (check) =>
        isRecord(check) &&
        typeof check.key === "string" &&
        typeof check.label === "string" &&
        isNullableString(check.internal) &&
        isNullableString(check.venue) &&
        isNullableString(check.delta) &&
        RESULTS.includes(String(check.result)),
    ) &&
    Array.isArray(value.runs) &&
    value.runs.every(
      (run) =>
        isRecord(run) &&
        Number.isSafeInteger(run.revision) &&
        isTimestamp(run.at) &&
        Number.isFinite(run.duration_ms) &&
        RESULTS.includes(String(run.result)) &&
        Array.isArray(run.deltas) &&
        isNullableString(run.reason),
    ) &&
    isNullableNumber(value.duration_p95_ms) &&
    isNullableNumber(value.duration_max_ms)
  );
}

export const getProductionReconciliationDetail = (signal?: AbortSignal) =>
  getEnvelope("/production/reconciliation/detail", isReconDetail, signal);

const SEVERITIES = ["INFO", "CONTROL", "WARN", "CRITICAL", "HALT"];
function isIncidents(value: unknown): value is IncidentsView {
  return (
    isRecord(value) &&
    isEvidence(value.evidence) &&
    Number.isSafeInteger(value.days) &&
    Number.isSafeInteger(value.open) &&
    Number.isSafeInteger(value.last_24h) &&
    Number.isSafeInteger(value.window_count) &&
    (value.median_resolve_seconds === null || Number.isSafeInteger(value.median_resolve_seconds)) &&
    isNullableTimestamp(value.last_halt_at) &&
    isNullableTimestamp(value.observed_since) &&
    Array.isArray(value.incidents) &&
    value.incidents.every(
      (incident) =>
        isRecord(incident) &&
        typeof incident.id === "string" &&
        typeof incident.title === "string" &&
        SEVERITIES.includes(String(incident.severity)) &&
        typeof incident.subsystem === "string" &&
        isTimestamp(incident.started_at) &&
        isNullableTimestamp(incident.resolved_at) &&
        Array.isArray(incident.events) &&
        incident.events.every(
          (event) =>
            isRecord(event) &&
            isTimestamp(event.at) &&
            SEVERITIES.includes(String(event.severity)) &&
            typeof event.subsystem === "string" &&
            typeof event.message === "string" &&
            isRecord(event.payload),
        ),
    )
  );
}

export const getProductionIncidents = (days: number, signal?: AbortSignal) =>
  getEnvelope(`/production/incidents?days=${days}`, isIncidents, signal);

const GATE_STATUSES = ["PASS", "IN_REVIEW", "IN_PROGRESS", "BLOCKED", "NOT_STARTED", "LOCKED"];
function isReadiness(value: unknown): value is ReadinessView {
  return (
    isRecord(value) &&
    isEvidence(value.evidence) &&
    isNullableString(value.current_mode) &&
    isNullableString(value.next_mode) &&
    Array.isArray(value.unmet_gates) &&
    isNullableString(value.next_review) &&
    typeof value.registry_present === "boolean" &&
    Array.isArray(value.gates) &&
    value.gates.every(
      (gate) =>
        isRecord(gate) &&
        typeof gate.id === "string" &&
        typeof gate.name === "string" &&
        typeof gate.summary === "string" &&
        GATE_STATUSES.includes(String(gate.status)) &&
        isNullableString(gate.signed_off_by) &&
        isNullableString(gate.signed_off_at) &&
        isNullableString(gate.note) &&
        Array.isArray(gate.requirements) &&
        gate.requirements.every(
          (row) =>
            isRecord(row) &&
            typeof row.key === "string" &&
            typeof row.label === "string" &&
            isNullableNumber(row.current) &&
            isNullableNumber(row.target) &&
            ["MET", "IN_PROGRESS", "NOT_EVALUATED"].includes(String(row.status)) &&
            ["OBSERVED", "RECORDED", "NONE"].includes(String(row.source)) &&
            isNullableString(row.evidence),
        ),
    )
  );
}

export const getProductionReadiness = (signal?: AbortSignal) =>
  getEnvelope("/production/readiness", isReadiness, signal);

function isAuditLog(value: unknown): value is AuditLogView {
  return (
    isRecord(value) &&
    isEvidence(value.evidence) &&
    Number.isSafeInteger(value.total) &&
    Number.isSafeInteger(value.offset) &&
    Number.isSafeInteger(value.limit) &&
    Number.isSafeInteger(value.hours) &&
    Number.isSafeInteger(value.summary_entries) &&
    Number.isSafeInteger(value.summary_operator) &&
    Number.isSafeInteger(value.summary_system) &&
    Number.isSafeInteger(value.summary_failed) &&
    ["VERIFIED", "BROKEN", "UNKNOWN"].includes(String(value.chain_integrity)) &&
    Array.isArray(value.actors) &&
    Array.isArray(value.actions) &&
    Array.isArray(value.results) &&
    Array.isArray(value.entries) &&
    value.entries.every(
      (entry) =>
        isRecord(entry) &&
        Number.isSafeInteger(entry.seq) &&
        isTimestamp(entry.at) &&
        typeof entry.actor === "string" &&
        typeof entry.action === "string" &&
        typeof entry.resource === "string" &&
        typeof entry.reason === "string" &&
        typeof entry.result === "string" &&
        isRecord(entry.details) &&
        typeof entry.entry_hash === "string",
    )
  );
}

export const getProductionAuditLog = (
  params: { limit: number; offset: number; hours: number; actor?: string; action?: string; result?: string },
  signal?: AbortSignal,
) => {
  const query = new URLSearchParams({ limit: String(params.limit), offset: String(params.offset), hours: String(params.hours) });
  for (const key of ["actor", "action", "result"] as const) {
    const value = params[key];
    if (value) query.set(key, value);
  }
  return getEnvelope(`/production/audit/log?${query.toString()}`, isAuditLog, signal);
};

function isReleaseDetail(value: unknown): value is ReleaseDetailView {
  return (
    isRecord(value) &&
    isEvidence(value.evidence) &&
    ["release_id", "git_sha", "candidate_id", "strategy", "model", "config_hash", "risk_policy", "feature_schema", "bundle_digest", "host", "started_at", "mode", "author"].every(
      (key) => isNullableString(value[key]),
    ) &&
    isNullableTimestamp(value.packaged_at) &&
    (value.verified === null || typeof value.verified === "boolean") &&
    Array.isArray(value.checks) &&
    value.checks.every(
      (check) =>
        isRecord(check) &&
        typeof check.key === "string" &&
        typeof check.label === "string" &&
        ["PASS", "FAIL", "NOT_VERIFIED"].includes(String(check.status)) &&
        typeof check.detail === "string",
    ) &&
    Array.isArray(value.lineage) &&
    value.lineage.every((row) => isRecord(row) && typeof row.release === "string")
  );
}

export const getProductionReleaseDetail = (signal?: AbortSignal) =>
  getEnvelope("/production/release/detail", isReleaseDetail, signal);
