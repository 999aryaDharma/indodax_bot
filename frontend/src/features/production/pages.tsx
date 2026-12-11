import { useState, type ReactNode } from "react";
import { Notice } from "../../components/Notice";
import { Collapsible, Input, Table as KumoTable } from "@cloudflare/kumo";
import { ArrowClockwise, MagnifyingGlass } from "@phosphor-icons/react";
import { FilterSelect, OrderStateBadge, ORDER_STATES, Segmented, StateChip } from "../../components/primitives";
import { Button } from "../../components/Button";
import type {
  ApiEnvelope,
  AuditView,
  CommandStateView,
  FillsView,
  OrdersView,
  PortfolioView,
  PositionsView,
  ProductionOverview,
  ReconciliationView,
  ReleaseView,
  ResourceEvidence,
  RiskView,
} from "../../api/types";
import { formatAge, formatWitaTimestamp } from "../../app/time";
import { GuardedCommandPanel, type OperatorRole, type ResumeCheck } from "./commands";
import type { ControlState } from "./controlState";
import { OrderDetailDrawer } from "./OrderDetailDrawer";
import { nonZeroBalances } from "../../lib/format";

export type ReadState =
  | "loading"
  | "ready"
  | "unavailable"
  | "error"
  | "empty"
  | "denied";
type PageProps<T> = {
  response: ApiEnvelope<T> | null;
  state: ReadState;
  message: string | null;
  now: Date;
  reload: () => void;
};
type OrdersPageProps = PageProps<OrdersView> & {
  loadMore: () => void;
  loadingMore: boolean;
};
type FillsPageProps = PageProps<FillsView> & {
  loadMore: () => void;
  loadingMore: boolean;
};

function StatusValue({
  label,
  value,
}: {
  label: string;
  value: string | number | null;
}) {
  const text = value === null ? "UNAVAILABLE" : String(value);
  const tone = ["HALTED", "CRITICAL", "MISMATCH", "UNVERIFIED"].includes(text)
    ? "critical"
    : ["WARNING", "STALE", "PARTIAL"].includes(text)
      ? "warning"
      : text === "RECOVERY"
        ? "recovery"
        : text === "HEALTHY" || text === "VERIFIED"
          ? "good"
          : "unknown";
  return (
    <div className="status-cell">
      <span className="status-label">{label}</span>
      <span className={`status-value ${tone}`}>
        <i aria-hidden="true" />
        {text}
      </span>
    </div>
  );
}

export function PageLayout({
  title,
  summary,
  state,
  message,
  reload,
  lead,
  children,
}: {
  title: string;
  summary: string;
  state: ReadState;
  message: string | null;
  reload: () => void;
  /** Rendered whatever the read state: controls that must survive a failed read (Halt). */
  lead?: ReactNode;
  children: ReactNode;
}) {
  return (
    <main className="workspace">
      <header className="page-heading">
        <div>
          <h1>{title}</h1>
          <p>{summary}</p>
        </div>
        {state !== "denied" && (
          <Button
            variant="secondary"
            size="sm"
            onClick={reload}
            disabled={state === "loading"}
          >
            <ArrowClockwise size={15} /> Refresh
          </Button>
        )}
      </header>
      {lead}
      {state === "loading" && (
        <Notice tone="info" role="status">
          Loading authoritative Production data…
        </Notice>
      )}
      {state === "unavailable" && (
        <Notice tone="info" role="status">
          <strong>Production source unavailable</strong>
          <p>
            Values remain hidden until the owning Production service provides
            current evidence.
          </p>
        </Notice>
      )}
      {state === "empty" && (
        <Notice tone="info" role="status">
          <strong>No Production snapshot</strong>
          <p>
            The API reported an empty result. No account values were inferred.
          </p>
        </Notice>
      )}
      {state === "denied" && (
        <Notice tone="critical" role="alert">
          <strong>Production read access denied</strong>
          <p>
            The backend denied this identity. No account values or controls are
            available.
          </p>
        </Notice>
      )}
      {state === "error" && (
        <Notice tone="critical" role="alert">
          <strong>Could not load Production data</strong>
          <p>{message}</p>
          <Button variant="secondary" onClick={reload}>
            Try again
          </Button>
        </Notice>
      )}
      {state === "ready" && children}
      <footer className="workspace-foot">
        Production Main is live. Data pages are display-only; order authority stays
        with backend safeguards, and guarded commands are revision-fenced and audited.
      </footer>
    </main>
  );
}

export function Evidence({
  evidence,
  now,
  children,
  title,
  meta,
  actions,
}: {
  evidence: ResourceEvidence;
  now: Date;
  children: ReactNode;
  title?: ReactNode;
  meta?: ReactNode;
  actions?: ReactNode;
}) {
  const available =
    evidence.status === "AVAILABLE" || evidence.status === "PARTIAL";
  return (
    <section className={`panel panel--flush evidence-${evidence.status.toLowerCase()}`}>
      {(title || meta || actions) && (
        <header className="panel__head">
          {title && <h2>{title}</h2>}
          {meta && <span className="panel__meta">{meta}</span>}
          {actions && <div className="panel__actions">{actions}</div>}
        </header>
      )}
      {evidence.freshness === "STALE" && (
        <Notice tone="warn" role="alert">
          <strong>STALE PRODUCTION SNAPSHOT</strong>
          <p>
            Values below are the last reported snapshot and may not reflect
            current live account or service state.
          </p>
        </Notice>
      )}
      {!available && (
        <p className="resource-reason">
          {evidence.reason?.replaceAll("_", " ") ??
            "The source did not provide authoritative values."}
        </p>
      )}
      {available && children}
      <footer className="provenance">
        <StatusValue label="Source state" value={evidence.status} />
        <StatusValue label="Freshness" value={evidence.freshness} />
        <code>{evidence.source}</code>
        <span>
          {evidence.as_of ? `observed ${formatWitaTimestamp(evidence.as_of)} WITA` : "observed UNAVAILABLE"}
        </span>
        <Collapsible title="Source details">
          <dl>
            <dt>Source</dt>
            <dd>{evidence.source}</dd>
            <dt>Freshness</dt>
            <dd>{evidence.freshness}</dd>
            <dt>Source updated</dt>
            <dd>
              {evidence.source_updated_at
                ? `${formatWitaTimestamp(evidence.source_updated_at)} WITA · age ${formatAge(evidence.source_updated_at, now)}`
                : "UNAVAILABLE"}
            </dd>
            <dt>Observed</dt>
            <dd>
              {evidence.as_of
                ? `${formatWitaTimestamp(evidence.as_of)} WITA`
                : "UNAVAILABLE"}
            </dd>
            <dt>Source revision</dt>
            <dd>{evidence.source_revision ?? "UNAVAILABLE"}</dd>
            {evidence.reason && available && (
              <>
                <dt>Note</dt>
                <dd>{evidence.reason.replaceAll("_", " ")}</dd>
              </>
            )}
          </dl>
        </Collapsible>
      </footer>
    </section>
  );
}

export function Table<T>({
  columns,
  rows,
  rowKey,
  emptyLabel,
}: {
  columns: { label: string; value: (row: T) => ReactNode; numeric?: boolean }[];
  rows: T[];
  rowKey: (row: T) => string;
  emptyLabel: string;
}) {
  return (
    <div className="table-scroll">
      <KumoTable className="read-table">
        <KumoTable.Header>
          <KumoTable.Row>
            {columns.map((column) => (
              <KumoTable.Head
               
                className={column.numeric ? "numeric" : undefined}
                key={column.label}
              >
                {column.label}
              </KumoTable.Head>
            ))}
          </KumoTable.Row>
        </KumoTable.Header>
        <KumoTable.Body>
          {rows.length ? (
            rows.map((row) => (
              <KumoTable.Row key={rowKey(row)}>
                {columns.map((column) => (
                  <KumoTable.Cell
                    data-label={column.label}
                    className={column.numeric ? "numeric" : undefined}
                    key={column.label}
                  >
                    {column.value(row)}
                  </KumoTable.Cell>
                ))}
              </KumoTable.Row>
            ))
          ) : (
            <KumoTable.Row className="empty-row">
              <KumoTable.Cell colSpan={columns.length}>{emptyLabel}</KumoTable.Cell>
            </KumoTable.Row>
          )}
        </KumoTable.Body>
      </KumoTable>
    </div>
  );
}

function Facts({ items }: { items: { label: string; value: ReactNode }[] }) {
  return (
    <dl className="resource-facts">
      {items.map((item) => (
        <div key={item.label}>
          <dt>{item.label}</dt>
          <dd>{item.value}</dd>
        </div>
      ))}
    </dl>
  );
}

export function OverviewPage({
  response,
  state,
  message,
  now,
  reload,
}: PageProps<ProductionOverview>) {
  const data = state === "ready" ? response?.data : undefined;
  const critical =
    data !== undefined &&
    (data.mode === "HALTED" ||
      data.risk_status === "HALTED" ||
      data.market_health === "CRITICAL" ||
      data.venue_health === "CRITICAL" ||
      (data.unknown_orders_count !== null && data.unknown_orders_count > 0));
  return (
    <PageLayout
      title="System Overview"
      summary="Live Production health and safety state · read-only"
      state={state}
      message={message}
      reload={reload}
    >
      {data && (
        <>
          <section
            className={`safety-line ${critical ? "is-critical" : ""}`}
            aria-live="polite"
          >
            <span className="safety-symbol" aria-hidden="true">
              {critical ? "!" : "i"}
            </span>
            <div>
              <strong>
                {critical
                  ? "Critical Production state detected"
                  : "Production Main · live account"}
              </strong>
              <p>
                {critical
                  ? "Inspect the affected service. Existing live order authority remains with backend safeguards."
                  : "Status values come from Production-owned services; this surface cannot submit or modify orders."}
              </p>
            </div>
          </section>
          <section
            className="status-strip"
            aria-label="Production service status"
          >
            <StatusValue label="Execution mode" value={data.mode} />
            <StatusValue label="Venue" value={data.venue_health} />
            <StatusValue label="Market data" value={data.market_health} />
            <StatusValue
              label="Reconciliation"
              value={data.reconciliation_status}
            />
            <StatusValue
              label="Unknown orders"
              value={data.unknown_orders_count}
            />
            <StatusValue label="Risk" value={data.risk_status} />
            <StatusValue label="Release" value={data.release_id} />
          </section>
          <section className="data-panel">
            <div className="panel-heading">
              <h2>Snapshot provenance</h2>
            </div>
            <Facts
              items={[
                {
                  label: "Observed · WITA",
                  value: `${formatWitaTimestamp(response!.as_of)} · age ${formatAge(response!.as_of, now)}`,
                },
                { label: "Source", value: response!.provenance.source },
                { label: "Source revision", value: response!.source_revision },
                { label: "Request ID", value: response!.request_id },
              ]}
            />
          </section>
        </>
      )}
    </PageLayout>
  );
}

/** Resume preconditions from the overview and command state; unknown stays unknown. */
export function resumeChecks(data: ProductionOverview | undefined, command: CommandStateView | undefined, now: Date): ResumeCheck[] {
  const healthy = data?.reconciliation_healthy ?? null;
  const reconAt = data?.reconciliation_updated_at ?? null;
  const unknown = data?.unknown_orders_count ?? null;
  const kill = command?.kill_switch_active ?? null;
  const release = data?.release_verified ?? null;
  return [
    {
      label: "Reconciliation",
      value: `${healthy === null ? "UNAVAILABLE" : healthy ? "MATCH" : "MISMATCH"}${reconAt ? ` · ${formatAge(reconAt, now)}` : ""}`,
      ok: healthy,
    },
    { label: "UNKNOWN orders", value: unknown === null ? "UNAVAILABLE" : String(unknown), ok: unknown === null ? null : unknown === 0 },
    { label: "Kill switch", value: kill === null ? "UNAVAILABLE" : kill ? "ARMED" : "DISARMED", ok: kill === null ? null : !kill },
    { label: "Release verified", value: release === null ? "UNAVAILABLE" : release ? "YES" : "NO", ok: release },
  ];
}

export function OperationsPage({
  response,
  state,
  message,
  now,
  reload,
  role = "operator",
  control,
  reloadControl,
}: PageProps<ProductionOverview> & {
  role?: OperatorRole;
  control?: ControlState;
  reloadControl?: () => void;
}) {
  const data = state === "ready" ? response?.data : undefined;
  const critical =
    data !== undefined &&
    (data.mode === "HALTED" ||
      data.risk_status === "HALTED" ||
      data.market_health === "CRITICAL" ||
      data.venue_health === "CRITICAL" ||
      (data.unknown_orders_count !== null && data.unknown_orders_count > 0));
  // The guarded controls need only the command state: a failed overview read must not hide Halt.
  const controls = (
    <>
      {control?.status === "loading" && (
        <Notice tone="info" role="status">
          Loading operator control state…
        </Notice>
      )}
      {control?.status === "error" && (
        <Notice tone="critical" role="alert">
          <strong>Could not load operator control state</strong>
          <p>{control.message}</p>
          <Button variant="secondary" onClick={reloadControl}>
            Try again
          </Button>
        </Notice>
      )}
      {control?.status === "ready" && (
        <>
          {control.adoptionError && (
            <Notice tone="critical" role="alert">
              <strong>Adoption data could not be loaded</strong>
              <p>{control.adoptionError} Adoption workflows stay hidden until it loads.</p>
            </Notice>
          )}
          <GuardedCommandPanel
            context="Production Main"
            role={role}
            currentRevision={control.commandState.command_revision ?? 0}
            commandState={control.commandState}
            killSwitchActive={data?.risk_status === "HALTED"}
            adoption={control.adoption}
            accountBalances={control.balances}
            resumeChecks={resumeChecks(data, control.commandState, now)}
            onStateChanged={() => {
              reloadControl?.();
              reload();
            }}
          />
        </>
      )}
    </>
  );
  return (
    <PageLayout
      title="Operations"
      summary="Guarded portfolio and strategy operator workflows · receipts verified"
      state={state}
      message={message}
      reload={reload}
      lead={controls}
    >
      {data && (
        <>
          <section
            className={`safety-line ${critical ? "is-critical" : ""}`}
            aria-live="polite"
          >
            <span className="safety-symbol" aria-hidden="true">
              {critical ? "!" : "i"}
            </span>
            <div>
              <strong>
                {critical
                  ? "Critical Production state detected"
                  : "Production Main · operator control plane"}
              </strong>
              <p>
                {critical
                  ? "Inspect the affected service before initiating any resume or allocation change."
                  : "Operator workflows are guarded by backend revision fences and idempotency checks."}
              </p>
            </div>
          </section>
          <section
            className="status-strip"
            aria-label="Production service status"
          >
            <StatusValue label="Execution mode" value={data.mode} />
            <StatusValue label="Venue" value={data.venue_health} />
            <StatusValue label="Market data" value={data.market_health} />
            <StatusValue
              label="Reconciliation"
              value={data.reconciliation_status}
            />
            <StatusValue
              label="Unknown orders"
              value={data.unknown_orders_count}
            />
            <StatusValue label="Risk" value={data.risk_status} />
            <StatusValue label="Release" value={data.release_id} />
          </section>
        </>
      )}
    </PageLayout>
  );
}

export function PortfolioPage({
  response,
  state,
  message,
  now,
  reload,
}: PageProps<PortfolioView>) {
  const view = state === "ready" ? response?.data : undefined;
  return (
    <PageLayout
      title="Portfolio"
      summary="Authoritative Indodax balances · no cross-asset mark inferred"
      state={state}
      message={message}
      reload={reload}
    >
      {view && (
        <Evidence evidence={view.evidence} now={now}>
          {view.balance_authority === "AVAILABLE" && (
            <>
              <Facts
                items={[
                  {
                    label: `${view.quote_currency?.toUpperCase() ?? "Quote"} available`,
                    value: view.quote_available ?? "UNAVAILABLE",
                  },
                  {
                    label: `${view.quote_currency?.toUpperCase() ?? "Quote"} on hold`,
                    value: view.quote_hold ?? "UNAVAILABLE",
                  },
                  {
                    label: "Equity mark",
                    value: view.equity ?? "UNAVAILABLE · no authoritative mark",
                  },
                ]}
              />
              <h3 className="subsection-heading">Balances by currency</h3>
              <Table
                columns={[
                  {
                    label: "Currency",
                    value: (row) => row.currency.toUpperCase(),
                  },
                  {
                    label: "Available",
                    value: (row) => row.available,
                    numeric: true,
                  },
                  { label: "On hold", value: (row) => row.hold, numeric: true },
                  { label: "Total", value: (row) => row.total, numeric: true },
                ]}
                rows={nonZeroBalances(view.balances)}
                rowKey={(row) => row.currency}
                emptyLabel="No balance rows were returned."
              />
            </>
          )}
          {view.balance_authority !== "AVAILABLE" && (
            <p className="resource-reason">Balance authority is unavailable.</p>
          )}
        </Evidence>
      )}
    </PageLayout>
  );
}

export function PositionsPage({
  response,
  state,
  message,
  now,
  reload,
}: PageProps<PositionsView>) {
  const view = state === "ready" ? response?.data : undefined;
  return (
    <PageLayout
      title="Positions"
      summary="Production position state · source authority shown per snapshot"
      state={state}
      message={message}
      reload={reload}
    >
      {view && (
        <Evidence evidence={view.evidence} now={now}>
          {view.financial_authority === "AVAILABLE" ? (
            <Table
              columns={[
                { label: "Pair", value: (row) => row.pair.toUpperCase() },
                {
                  label: "Base quantity",
                  value: (row) => row.base_qty,
                  numeric: true,
                },
                {
                  label: "Cost basis",
                  value: (row) => row.cost_basis,
                  numeric: true,
                },
              ]}
              rows={view.data}
              rowKey={(row) => row.pair}
              emptyLabel="No open positions were returned."
            />
          ) : (
            <p className="resource-reason">
              Financial position authority is unavailable; position values are
              hidden.
            </p>
          )}
        </Evidence>
      )}
    </PageLayout>
  );
}

const WORKING_STATES = new Set(["NEW", "SUBMITTING", "ACKNOWLEDGED", "PARTIALLY_FILLED", "CANCEL_PENDING", "UNKNOWN"]);
const REFERENCE_STATES = ["ACKNOWLEDGED", "PARTIALLY_FILLED", "CANCEL_PENDING", "UNKNOWN", "FILLED", "CANCELLED", "REJECTED"];

function Dash({ label = "UNAVAILABLE" }: { label?: string }) {
  return (
    <span className="muted" title={label} aria-label={label}>
      —
    </span>
  );
}

export function OrdersPage({
  response,
  state,
  message,
  now,
  reload,
  loadMore,
  loadingMore,
}: OrdersPageProps) {
  const [openId, setOpenId] = useState<string | null>(() =>
    typeof window === "undefined" ? null : new URLSearchParams(window.location.search).get("order"),
  );
  const [scope, setScope] = useState<"working" | "history" | "all">("all");
  const [pair, setPair] = useState("All");
  const [stateFilter, setStateFilter] = useState("All");
  const [query, setQuery] = useState("");
  const view = state === "ready" ? response?.data : undefined;
  const openOrder = view?.data.find((row) => row.internal_order_id === openId);
  const canLoadMore =
    view?.total !== null &&
    view?.total !== undefined &&
    view.data.length < view.total;
  const counts = view?.state_counts ?? {};
  const pairs = ["All", ...Array.from(new Set(view?.data.map((row) => row.pair.toUpperCase()) ?? [])).sort()];
  const states = ["All", ...Array.from(new Set([...REFERENCE_STATES, ...Object.keys(counts)]))];
  const needle = query.trim().toLowerCase();
  const rows = (view?.data ?? []).filter((row) => {
    if (scope === "working" && !WORKING_STATES.has(row.state)) return false;
    if (scope === "history" && WORKING_STATES.has(row.state)) return false;
    if (pair !== "All" && row.pair.toUpperCase() !== pair) return false;
    if (stateFilter !== "All" && row.state !== stateFilter) return false;
    if (!needle) return true;
    return [row.internal_order_id, row.client_order_id, row.venue_order_id].some((id) => id?.toLowerCase().includes(needle));
  });
  return (
    <PageLayout
      title="Orders"
      summary="Order lifecycle from the OMS. State shown here is authoritative backend state; this console does not modify it."
      state={state}
      message={message}
      reload={reload}
    >
      {view && (
        <>
          <div className="filter-bar" role="search" aria-label="Order filters">
            <FilterSelect label="Pair" value={pair} options={pairs} onChange={setPair} />
            <FilterSelect label="State" value={stateFilter} options={states} onChange={setStateFilter} />
            <label className="filter-search">
              <MagnifyingGlass size={14} aria-hidden="true" />
              <Input
                type="search"
                value={query}
                placeholder="Search order, client, venue ID"
                aria-label="Search order, client or venue ID"
                onChange={(event) => setQuery(event.target.value)}
              />
            </label>
          </div>
          <div className="state-row" aria-label="State reference">
            <span>State reference</span>
            {REFERENCE_STATES.map((name) => (
              <StateChip
                key={name}
                tone={ORDER_STATES[name].tone}
                icon={ORDER_STATES[name].icon}
                label={name}
                count={counts[name] ?? 0}
              />
            ))}
          </div>
          <Evidence
            evidence={view.evidence}
            now={now}
            title="Orders"
            actions={
              <Segmented
                label="Order scope"
                value={scope}
                onChange={setScope}
                options={[
                  { value: "working", label: "Working" },
                  { value: "history", label: "History" },
                  { value: "all", label: "All" },
                ]}
              />
            }
          >
            <div className="grid-table-scroll">
              <KumoTable className="grid-table">
                <KumoTable.Header>
                  <KumoTable.Row>
                    <KumoTable.Head>State</KumoTable.Head>
                    <KumoTable.Head>Order</KumoTable.Head>
                    <KumoTable.Head>Pair</KumoTable.Head>
                    <KumoTable.Head>Side</KumoTable.Head>
                    <KumoTable.Head className="num">Price</KumoTable.Head>
                    <KumoTable.Head className="num">Quantity</KumoTable.Head>
                    <KumoTable.Head className="num">Filled</KumoTable.Head>
                    <KumoTable.Head className="num">Avg fill</KumoTable.Head>
                    <KumoTable.Head className="num">Age</KumoTable.Head>
                    <KumoTable.Head>Venue order</KumoTable.Head>
                    <KumoTable.Head>Client ID</KumoTable.Head>
                  </KumoTable.Row>
                </KumoTable.Header>
                <KumoTable.Body>
                  {rows.length ? (
                    rows.map((row) => (
                      <KumoTable.Row
                        key={row.internal_order_id}
                        data-clickable="true"
                        aria-selected={row.internal_order_id === openId}
                        className={row.state === "UNKNOWN" ? "is-unknown" : undefined}
                        onClick={() => setOpenId(row.internal_order_id)}
                      >
                        <KumoTable.Cell>
                          <OrderStateBadge state={row.state} />
                          {row.state === "UNKNOWN" && (
                            <span className="order-unknown">UNKNOWN · venue truth unresolved</span>
                          )}
                        </KumoTable.Cell>
                        <KumoTable.Cell className="mono">
                          <Button variant="ghost"
                            type="button"
                            className="link-button"
                            aria-label={`Open order ${row.internal_order_id}`}
                            onClick={(event) => {
                              event.stopPropagation();
                              setOpenId(row.internal_order_id);
                            }}
                          >
                            {row.internal_order_id}
                          </Button>
                        </KumoTable.Cell>
                        <KumoTable.Cell>{row.pair.toUpperCase()}</KumoTable.Cell>
                        <KumoTable.Cell>{row.side.toUpperCase()}</KumoTable.Cell>
                        <KumoTable.Cell className="num">{row.limit_price ?? <Dash label="UNAVAILABLE (market order or not reported)" />}</KumoTable.Cell>
                        <KumoTable.Cell className="num">{row.desired_qty}</KumoTable.Cell>
                        <KumoTable.Cell className="num">{row.filled_qty}</KumoTable.Cell>
                        <KumoTable.Cell className="num">{row.average_fill_price ?? <Dash label="No fills" />}</KumoTable.Cell>
                        <KumoTable.Cell className="num">{row.created_at ? formatAge(row.created_at, now).replace(" ago", "") : <Dash />}</KumoTable.Cell>
                        <KumoTable.Cell className="mono">{row.venue_order_id ?? <Dash />}</KumoTable.Cell>
                        <KumoTable.Cell className="mono muted">{row.client_order_id ?? <Dash />}</KumoTable.Cell>
                      </KumoTable.Row>
                    ))
                  ) : (
                    <KumoTable.Row className="empty-row">
                      <KumoTable.Cell colSpan={11}>
                        {view.data.length
                          ? "No orders match these filters."
                          : "No order records were returned."}
                      </KumoTable.Cell>
                    </KumoTable.Row>
                  )}
                </KumoTable.Body>
              </KumoTable>
            </div>
            <div className="table-note">
              <span>
                {view.total === null
                  ? "Total count unavailable"
                  : `Showing ${rows.length} of ${view.total} orders`}
              </span>
              <span>Click a row to inspect the order lifecycle</span>
              {canLoadMore && (
                <Button
                  variant="secondary"
                  size="sm"
                  onClick={loadMore}
                  disabled={loadingMore}
                >
                  {loadingMore ? "Loading…" : "Load more orders"}
                </Button>
              )}
            </div>
            {message && (
              <Notice tone="critical" role="alert">
                {message}
              </Notice>
            )}
          </Evidence>
        </>
      )}
      {openOrder && <OrderDetailDrawer order={openOrder} onClose={() => setOpenId(null)} />}
    </PageLayout>
  );
}

const UNREPORTED = "UNAVAILABLE";

export function FillsPage({
  response,
  state,
  message,
  now,
  reload,
  loadMore,
  loadingMore,
}: FillsPageProps) {
  const view = state === "ready" ? response?.data : undefined;
  const total = view?.total;
  const canLoadMore =
    view !== undefined && total !== undefined && view.data.length < total;
  return (
    <PageLayout
      title="Fills"
      summary="Executed trades from the Production fill history · fields the source did not report stay unavailable"
      state={state}
      message={message}
      reload={reload}
    >
      {view && (
        <Evidence evidence={view.evidence} now={now}>
          <Table
            columns={[
              { label: "Fill", value: (row) => row.fill_id ?? UNREPORTED },
              { label: "OMS order", value: (row) => row.order_id ?? UNREPORTED },
              {
                label: "Pair",
                value: (row) => row.pair?.toUpperCase() ?? UNREPORTED,
              },
              {
                label: "Side",
                value: (row) => row.side?.toUpperCase() ?? UNREPORTED,
              },
              {
                label: "Price",
                value: (row) => row.price ?? UNREPORTED,
                numeric: true,
              },
              {
                label: "Quantity",
                value: (row) => row.qty ?? UNREPORTED,
                numeric: true,
              },
              {
                label: "Fee",
                value: (row) =>
                  row.fee === undefined
                    ? UNREPORTED
                    : `${row.fee}${row.fee_currency ? ` ${row.fee_currency.toUpperCase()}` : ""}`,
                numeric: true,
              },
              {
                label: "Filled · WITA",
                value: (row) =>
                  row.filled_at ? formatWitaTimestamp(row.filled_at) : UNREPORTED,
              },
            ]}
            rows={view.data}
            rowKey={(row) =>
              row.fill_id ??
              `${row.order_id ?? "fill"}-${row.filled_at ?? ""}-${row.qty ?? ""}-${row.price ?? ""}`
            }
            emptyLabel="No fill records were returned."
          />
          <div className="table-footer">
            <span>
              {total === undefined
                ? `${view.data.length} fills · total count unavailable`
                : `${view.data.length} of ${total} fills`}
            </span>
            {canLoadMore && (
              <Button
                variant="secondary"
                size="sm"
                onClick={loadMore}
                disabled={loadingMore}
              >
                {loadingMore ? "Loading…" : "Load more fills"}
              </Button>
            )}
          </div>
          {message && (
            <Notice tone="critical" role="alert">
              {message}
            </Notice>
          )}
        </Evidence>
      )}
    </PageLayout>
  );
}

export function ReconciliationPage({
  response,
  state,
  message,
  now,
  reload,
}: PageProps<ReconciliationView>) {
  const view = state === "ready" ? response?.data : undefined;
  const mismatch =
    view?.healthy === false ||
    (view?.mismatch_count !== null && (view?.mismatch_count ?? 0) > 0);
  return (
    <PageLayout
      title="Reconciliation"
      summary="Production reconciliation evidence · no repair controls"
      state={state}
      message={message}
      reload={reload}
    >
      {view && (
        <Evidence evidence={view.evidence} now={now}>
          <section
            className={`safety-line ${mismatch ? "is-critical" : ""}`}
            aria-live="polite"
          >
            <div>
              <strong>
                {mismatch
                  ? "RECONCILIATION MISMATCH"
                  : view.healthy === true
                    ? "HEALTHY"
                    : "UNKNOWN"}
              </strong>
              <p>
                {mismatch
                  ? "New order submission is governed by the live backend safety gate. Inspect evidence before any operator action."
                  : "The current read model does not provide a mismatch detail list."}
              </p>
            </div>
          </section>
          <Facts
            items={[
              {
                label: "Reconciliation",
                value:
                  view.healthy === null
                    ? "UNKNOWN"
                    : view.healthy
                      ? "HEALTHY"
                      : "MISMATCH",
              },
              {
                label: "Mismatch count",
                value: view.mismatch_count ?? "UNKNOWN",
              },
            ]}
          />
        </Evidence>
      )}
    </PageLayout>
  );
}

export function RiskPage({
  response,
  state,
  message,
  now,
  reload,
}: PageProps<RiskView>) {
  const view = state === "ready" ? response?.data : undefined;
  return (
    <PageLayout
      title="Risk Monitor"
      summary="Risk state and active safeguards · values reported by Production"
      state={state}
      message={message}
      reload={reload}
    >
      {view && (
        <Evidence evidence={view.evidence} now={now}>
          <section
            className={`safety-line ${view.status === "HALTED" ? "is-critical" : ""}`}
          >
            <div>
              <strong>
                {view.status === "HALTED" ? "HALTED" : "Risk state UNKNOWN"}
              </strong>
              <p>
                {view.status === "HALTED"
                  ? "The Production risk authority reports a halt."
                  : "No risk-limit snapshot is available; UNKNOWN is not a healthy state."}
              </p>
            </div>
          </section>
          <Facts
            items={[
              {
                label: "Kill switch",
                value:
                  view.kill_switch_active === null
                    ? "UNKNOWN"
                    : view.kill_switch_active
                      ? "ACTIVE"
                      : "INACTIVE",
              },
              {
                label: "Utilization · as reported",
                value: view.utilization ?? "UNAVAILABLE",
              },
              {
                label: "Drawdown · as reported",
                value: view.drawdown ?? "UNAVAILABLE",
              },
            ]}
          />
        </Evidence>
      )}
    </PageLayout>
  );
}

export function ReleasesPage({
  response,
  state,
  message,
  now,
  reload,
}: PageProps<ReleaseView>) {
  const view = state === "ready" ? response?.data : undefined;
  return (
    <PageLayout
      title="Releases"
      summary="Immutable Production release identity and verification state"
      state={state}
      message={message}
      reload={reload}
    >
      {view && (
        <Evidence evidence={view.evidence} now={now}>
          <Facts
            items={[
              { label: "Release", value: view.release_id ?? "UNAVAILABLE" },
              { label: "Release source", value: view.status },
              {
                label: "Verification",
                value:
                  view.verified === null
                    ? "UNKNOWN"
                    : view.verified
                      ? "VERIFIED"
                      : "UNVERIFIED",
              },
            ]}
          />
        </Evidence>
      )}
    </PageLayout>
  );
}

const auditFields = [
  "timestamp",
  "actor",
  "action",
  "entity",
  "result",
  "correlation_id",
  "source",
] as const;

export function AuditPage({
  response,
  state,
  message,
  now,
  reload,
}: PageProps<AuditView>) {
  const view = state === "ready" ? response?.data : undefined;
  const event = view?.last_event;
  return (
    <PageLayout
      title="Audit Trail"
      summary="Latest Production audit evidence · immutable event source"
      state={state}
      message={message}
      reload={reload}
    >
      {view && (
        <Evidence evidence={view.evidence} now={now}>
          {event && (
            <Facts
              items={auditFields.flatMap((field) => {
                const value = event[field];
                if (
                  typeof value !== "string" &&
                  typeof value !== "number" &&
                  typeof value !== "boolean"
                )
                  return [];
                const display =
                  field === "timestamp" &&
                  typeof value === "string" &&
                  /(?:Z|[+-]\d{2}:\d{2})$/i.test(value)
                    ? `${formatWitaTimestamp(value)} WITA`
                    : String(value);
                return [{ label: field.replaceAll("_", " "), value: display }];
              })}
            />
          )}
          {!event && (
            <p className="resource-reason">
              The audit source did not provide a latest event.
            </p>
          )}
        </Evidence>
      )}
    </PageLayout>
  );
}
