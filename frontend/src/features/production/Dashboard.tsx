import type { ReactNode } from "react";
import { ArrowUpRight, ChartLine, Power, ShieldCheck, Eye } from "@phosphor-icons/react";
import type {
  ApiEnvelope,
  ResourceEvidence,
  PortfolioView,
  PositionsView,
  OrdersView,
  RiskView,
  ReconciliationView,
  AuditView,
  ValuationView,
  EquityHistoryView,
  RiskLimitsView,
} from "../../api/types";
import { getProductionIncidents } from "../../api/client";
import { useApi } from "../../api/useApi";
import { formatAge, formatWitaTimestamp } from "../../app/time";
import { EquityChart, LimitBar, Sparkline } from "../../components/charts";
import { GridTable, OrderStateBadge, Segmented, StatusBadge } from "../../components/primitives";
import { formatIdrRounded, formatNumber, groupDigits, nonZeroBalances } from "../../lib/format";

/** Recent service incidents as the console observed them (7 days); never a reconstruction of earlier history. */
function HealthTimeline({ now }: { now: Date }) {
  const incidents = useApi((signal) => getProductionIncidents(7, signal), []);
  const view = incidents.data?.data;
  const available = view !== undefined && view.evidence.status !== "UNAVAILABLE";
  const recent = available ? view.incidents.slice(0, 3) : [];
  return (
    <div className="health-summary">
      <ShieldCheck size={15} />
      <div>
        <strong>Health Timeline</strong>
        {!available ? (
          <span>Incident history is unavailable: {(view?.evidence.reason ?? incidents.error ?? "no reading").toString().replaceAll("_", " ")}.</span>
        ) : recent.length === 0 ? (
          <span>No incident observed in the last 7 days{view.observed_since ? ` (observing since ${formatWitaTimestamp(view.observed_since).slice(0, 10)})` : ""}.</span>
        ) : (
          <>
            <span>
              {view.open} open · {view.last_24h} in the last 24h · {view.window_count} in 7 days
            </span>
            <ul className="health-timeline">
              {recent.map((incident) => (
                <li key={incident.id}>
                  <span className="mono">{formatAge(incident.started_at, now)}</span> {incident.severity} · {incident.title}
                  {incident.resolved_at ? " · resolved" : " · ongoing"}
                </li>
              ))}
            </ul>
          </>
        )}
      </div>
    </div>
  );
}

export type DashboardResources = {
  portfolio?: ApiEnvelope<PortfolioView>;
  positions?: ApiEnvelope<PositionsView>;
  orders?: ApiEnvelope<OrdersView>;
  risk?: ApiEnvelope<RiskView>;
  reconciliation?: ApiEnvelope<ReconciliationView>;
  audit?: ApiEnvelope<AuditView>;
  valuation?: ApiEnvelope<ValuationView>;
  history?: ApiEnvelope<EquityHistoryView>;
  limits?: ApiEnvelope<RiskLimitsView>;
};

export const HISTORY_RANGES = ["1h", "6h", "24h", "7d", "30d", "90d"] as const;
export type HistoryRange = (typeof HISTORY_RANGES)[number];

export function dashboardData<T extends { evidence: ResourceEvidence }>(
  response?: ApiEnvelope<T>,
): T | undefined {
  return response &&
    ["AVAILABLE", "PARTIAL"].includes(response.status) &&
    ["AVAILABLE", "PARTIAL"].includes(response.data.evidence.status)
    ? response.data
    : undefined;
}

// Format decimal strings (id-ID grouping) without rounding account values through floating point.
export function accountValue(
  value: string | null | undefined,
  currency?: string | null,
): string {
  if (value == null) return "—";
  return `${currency?.toUpperCase() === "IDR" ? "Rp " : currency ? `${currency.toUpperCase()} ` : ""}${groupDigits(value)}`;
}

/** Derived money (marks x quantity) arrives rounded to cents; drop a meaningless ".00". */
const derived = (value: string | null | undefined) =>
  value == null ? value : value.includes(".") ? value.replace(/\.?0+$/, "") : value;

const pct = (fraction: string | null | undefined, digits = 1) =>
  fraction == null ? "—" : `${(Number(fraction) * 100).toFixed(digits).replace(".", ",")}%`;
const signedPct = (fraction: string | null | undefined) =>
  fraction == null ? "—" : `${Number(fraction) >= 0 ? "+" : "−"}${Math.abs(Number(fraction) * 100).toFixed(2).replace(".", ",")}%`;
const signedMoney = (value: string | null | undefined, currency: string | null | undefined) => {
  if (value == null) return "—";
  const negative = value.startsWith("-");
  return `${negative ? "−" : "+"}${accountValue(negative ? value.slice(1) : value, currency)}`;
};

function Panel({
  title,
  href,
  evidence,
  now,
  actions,
  children,
}: {
  title: string;
  href?: string;
  evidence?: ResourceEvidence;
  now: Date;
  actions?: ReactNode;
  children: ReactNode;
}) {
  return (
    <section className="dashboard-panel">
      <header className="dashboard-panel-heading">
        <h2>{title}</h2>
        {actions}
        {href && (
          <a href={href} aria-label={`Open ${title}`}>
            <ArrowUpRight size={14} />
          </a>
        )}
      </header>
      {evidence?.freshness === "STALE" && (
        <p className="dashboard-stale" role="alert">
          STALE · Last reported values
        </p>
      )}
      {children}
      <footer className="panel-provenance">
        {evidence ? (
          <>
            <span>
              {evidence.source} · {evidence.status} · {evidence.freshness}
            </span>
            <span>
              {evidence.source_updated_at
                ? `${formatWitaTimestamp(evidence.source_updated_at)} WITA · ${formatAge(evidence.source_updated_at, now)}`
                : "Source time unavailable"}
            </span>
            {evidence.reason && (
              <span>{evidence.reason.replaceAll("_", " ")}</span>
            )}
          </>
        ) : (
          <span>Authoritative source unavailable</span>
        )}
      </footer>
    </section>
  );
}

function Unavailable({
  children = "No authoritative snapshot available.",
}: {
  children?: ReactNode;
}) {
  return <div className="dashboard-unavailable">{children}</div>;
}

/** Rows per page in every per-pair table of the overview (an account can hold many coins). */
const OVERVIEW_PAGE = 8;
const pairLabel = (pair: string) => pair.toUpperCase().replaceAll("_", "/");
const WORKING = new Set(["NEW", "SUBMITTING", "ACKNOWLEDGED", "PARTIALLY_FILLED", "CANCEL_PENDING", "UNKNOWN"]);

export function DashboardContent({
  resources = {},
  now,
  scope = "all",
  refreshing = false,
  mode = null,
  historyRange = "24h",
  onHistoryRange,
}: {
  resources?: DashboardResources;
  now: Date;
  scope?: string;
  refreshing?: boolean;
  mode?: string | null;
  historyRange?: HistoryRange;
  onHistoryRange?: (range: HistoryRange) => void;
}) {
  const portfolio = dashboardData(resources.portfolio);
  const balances =
    portfolio?.balance_authority === "AVAILABLE" ? portfolio : undefined;
  const positions = dashboardData(resources.positions);
  const orders = dashboardData(resources.orders);
  const risk = dashboardData(resources.risk);
  const reconciliation = dashboardData(resources.reconciliation);
  const audit = dashboardData(resources.audit);
  const valuation = dashboardData(resources.valuation);
  const history = resources.history?.data.evidence.status === "AVAILABLE" ? resources.history.data : undefined;
  const limits = dashboardData(resources.limits);
  const quote = balances?.quote_currency ?? valuation?.quote_currency ?? null;
  const alerts = [
    reconciliation &&
    (reconciliation.healthy === false ||
      (reconciliation.mismatch_count ?? 0) > 0)
      ? "Reconciliation mismatch detected"
      : null,
    risk?.status === "HALTED" ? "Production risk is HALTED" : null,
    risk?.kill_switch_active === true ? "Kill switch is ACTIVE" : null,
    orders?.data.some((order) => order.state === "UNKNOWN")
      ? "Unresolved UNKNOWN order detected"
      : null,
  ].filter((alert): alert is string => alert !== null);
  const matchesScope = (row: { pair: string }) =>
    scope === "all" || row.pair.toLowerCase().replaceAll("/", "_") === scope;
  const equity = valuation?.equity ?? null;
  const limitOf = (key: string) => limits?.items.find((item) => item.key === key);
  const trend = history?.points.map((point) => Number(point.equity)) ?? [];
  const metrics = [
    {
      label: "Portfolio Equity",
      value: accountValue(derived(equity), quote),
      note:
        equity == null
          ? "Authoritative equity mark unavailable"
          : `Observed at ${valuation?.marks_source ?? "mark source"} · cash + positions`,
      evidence: valuation?.evidence ?? balances?.evidence,
      spark: trend,
    },
    {
      label: "Daily P&L",
      value: signedMoney(derived(history?.daily_pnl), quote),
      note: history
        ? `${signedPct(history.daily_pnl_fraction)} vs ${history.day_open_basis === "PREVIOUS_CLOSE" ? "prior close" : "first observation today"}`
        : "Daily return series unavailable",
    },
    {
      label: "Exposure",
      value: pct(valuation?.exposure_fraction),
      note: valuation?.exposure
        ? `${accountValue(derived(valuation.exposure), quote)} in positions`
        : "Account exposure snapshot unavailable",
    },
    {
      label: "Drawdown",
      value: pct(history?.drawdown, 2),
      note: history
        ? `Peak ${accountValue(derived(history.peak), quote)}${limitOf("drawdown")?.limit ? ` · limit ${pct(limitOf("drawdown")?.limit, 0)}` : ""}`
        : "Percentage and risk period unavailable",
    },
    {
      label: "Available Cash",
      value: accountValue(balances?.quote_available, quote),
      note:
        balances?.quote_available != null && equity
          ? `${pct(String(Number(balances.quote_available) / Number(equity)))} of equity · account-wide`
          : "Available quote balance · account-wide",
      evidence: balances?.evidence,
    },
  ];
  const marks = new Map(valuation?.assets.map((asset) => [asset.currency, asset.mark_price]) ?? []);
  const killLabel =
    risk?.kill_switch_active == null ? "UNKNOWN" : risk.kill_switch_active ? "ARMED" : "DISARMED";
  const equityRows =
    balances && positions?.financial_authority === "AVAILABLE"
      ? balances.balances
          .filter((balance) => balance.currency !== quote)
          .map((balance) => {
            const internal = positions.data.find((p) => p.pair === `${balance.currency}_${quote ?? "idr"}`);
            return { currency: balance.currency, venue: balance.total, internal: internal?.base_qty ?? "0" };
          })
      : null;
  return (
    <>
      {refreshing && (
        <p className="dashboard-stale" role="status">
          Refreshing · Last reported snapshots remain visible; they may not
          reflect current state.
        </p>
      )}
      {alerts.length > 0 && (
        <section className="dashboard-safety-alert" role="alert">
          <ShieldCheck size={18} />
          <div>
            <strong>{alerts.join(" · ")}</strong>
            <p>
              Inspect the affected Production service. Backend safeguards retain
              order authority.
            </p>
          </div>
        </section>
      )}
      <section
        className="primary-metrics"
        aria-label="Account-wide portfolio metrics"
      >
        {metrics.map((metric) => (
          <article className="portfolio-metric" key={metric.label}>
            <h2>{metric.label}</h2>
            {metric.evidence?.freshness === "STALE" && (
              <span className="metric-stale">STALE</span>
            )}
            <strong>{metric.value}</strong>
            <p>{metric.note}</p>
            {metric.spark && metric.spark.length > 1 && (
              <Sparkline values={metric.spark} label={`${metric.label} trend, ${metric.spark.length} observations`} />
            )}
            {metric.evidence && (
              <span className="metric-source" title={metric.evidence.source}>
                {metric.evidence.freshness} ·{" "}
                {metric.evidence.source_updated_at
                  ? formatAge(metric.evidence.source_updated_at, now)
                  : "Source time unavailable"}
              </span>
            )}
          </article>
        ))}
      </section>
      <div className="dashboard-row chart-row">
        <Panel
          title="Portfolio Equity & Drawdown"
          evidence={resources.history?.data.evidence}
          now={now}
          actions={
            <Segmented
              label="Equity range"
              value={historyRange}
              onChange={(range) => onHistoryRange?.(range)}
              options={HISTORY_RANGES.map((range) => ({ value: range, label: range.toUpperCase() }))}
            />
          }
        >
          {history && history.points.length > 1 ? (
            <>
              <div className="chart-legend">
                <span><i className="legend-equity" />Equity</span>
                <span><i className="legend-drawdown" />Drawdown vs running peak</span>
              </div>
              <EquityChart points={history.points} now={now} />
              <p className="panel-note">
                Observed since {history.observed_since ? `${formatWitaTimestamp(history.observed_since)} WITA` : "—"} ·{" "}
                {history.total_points} samples · peak {accountValue(derived(history.peak), quote)}. History starts when this console started observing; it is not the account's full past.
              </p>
            </>
          ) : (
            <div className="equity-empty">
              <ChartLine size={28} weight="light" />
              <strong>Waiting for portfolio history</strong>
              <p>
                {resources.history?.data.evidence.reason?.replaceAll("_", " ") ??
                  "The current API provides snapshots. A historical equity series is required to draw this chart."}
              </p>
            </div>
          )}
          <HealthTimeline now={now} />
        </Panel>
        <Panel
          title="Risk Overview"
          href="/production/risk"
          evidence={resources.limits?.data.evidence ?? resources.risk?.data.evidence}
          now={now}
        >
          <dl className="dashboard-facts">
            <div>
              <dt>Risk authority</dt>
              <dd className={risk?.status === "HALTED" ? "critical-text" : ""}>
                {risk?.status ?? "UNAVAILABLE"}
              </dd>
            </div>
            <div>
              <dt>Kill switch</dt>
              <dd>
                <StatusBadge tone={risk?.kill_switch_active ? "crit" : "neutral"} icon={<Power size={11} weight="bold" />}>
                  {killLabel}
                </StatusBadge>
              </dd>
            </div>
            <div>
              <dt>Execution mode</dt>
              <dd>
                {mode ? (
                  <StatusBadge tone="info" icon={<Eye size={11} weight="bold" />}>{mode}</StatusBadge>
                ) : (
                  "UNAVAILABLE"
                )}
              </dd>
            </div>
          </dl>
          {limits && limits.items.length > 0 ? (
            <ul className="limit-list" aria-label="Limit utilization">
              {limits.items
                .filter((item) => item.key !== "open_positions")
                .map((item) => (
                  <li key={item.key}>
                    <span>{item.label}</span>
                    <LimitBar
                      utilization={item.utilization == null ? null : Number(item.utilization)}
                      warnAt={Number(limits.warn_at)}
                      status={item.status}
                    />
                    <b>
                      {item.status === "UNAVAILABLE"
                        ? "UNAVAILABLE"
                        : `${pct(item.used, 1)} / ${pct(item.limit, 0)}`}
                    </b>
                  </li>
                ))}
            </ul>
          ) : (
            <dl className="dashboard-facts">
              <div>
                <dt>Utilization · as reported</dt>
                <dd>{risk?.utilization ?? "—"}</dd>
              </div>
              <div>
                <dt>Drawdown · as reported</dt>
                <dd>{risk?.drawdown ?? "—"}</dd>
              </div>
              <div>
                <dt>Risk policy</dt>
                <dd>UNAVAILABLE</dd>
              </div>
            </dl>
          )}
          <p className="panel-note">
            {limits
              ? `Limits come from policy ${limits.policy_id ?? "—"}; the backend enforces them. This view is read-only.`
              : "Backend risk safeguards retain order authority. Unknown values do not indicate healthy operation."}
          </p>
        </Panel>
      </div>
      <div className="dashboard-row balanced-row">
        <Panel
          title="Active Positions"
          href="/production/positions"
          evidence={resources.positions?.data.evidence}
          now={now}
        >
          {positions?.financial_authority === "AVAILABLE" ? (
            <GridTable pageSize={OVERVIEW_PAGE}
              columns={[
                { label: "Pair", cell: (row) => pairLabel(row.pair), sort: (row) => row.pair },
                { label: "Base quantity", align: "num", cell: (row) => formatNumber(row.base_qty), sort: (row) => Number(row.base_qty) },
                { label: "Cost basis", align: "num", cell: (row) => formatIdrRounded(row.cost_basis), sort: (row) => Number(row.cost_basis) },
                {
                  label: "Mark",
                  align: "num",
                  cell: (row) => {
                    const mark = marks.get(row.pair.split("_")[0]);
                    return mark == null ? <span title="UNAVAILABLE">—</span> : formatIdrRounded(mark);
                  },
                },
              ]}
              rows={positions.data.filter(matchesScope)}
              rowKey={(row) => row.pair}
              empty="No positions in this scope."
            />
          ) : (
            <Unavailable />
          )}
        </Panel>
        <Panel
          title="Reconciliation"
          href="/production/reconciliation"
          evidence={resources.reconciliation?.data.evidence}
          now={now}
        >
          <dl className="dashboard-facts">
            <div>
              <dt>Account reconciliation</dt>
              <dd
                className={
                  reconciliation?.healthy === false ||
                  (reconciliation?.mismatch_count ?? 0) > 0
                    ? "critical-text"
                    : ""
                }
              >
                {reconciliation?.healthy === false ||
                (reconciliation?.mismatch_count ?? 0) > 0
                  ? "MISMATCH"
                  : reconciliation?.healthy === true
                    ? "HEALTHY"
                    : "UNKNOWN"}
              </dd>
            </div>
            <div>
              <dt>Mismatch count</dt>
              <dd>{reconciliation?.mismatch_count ?? "—"}</dd>
            </div>
          </dl>
          {balances ? (
            <GridTable pageSize={OVERVIEW_PAGE}
              columns={[
                { label: "Currency", cell: (row) => row.currency.toUpperCase(), sort: (row) => row.currency },
                { label: "Available", align: "num", cell: (row) => row.available, sort: (row) => row.available },
                { label: "On hold", align: "num", cell: (row) => row.hold, sort: (row) => row.hold },
              ]}
              rows={nonZeroBalances(balances.balances)}
              rowKey={(row) => row.currency}
              empty="No balance rows returned."
            />
          ) : (
            <Unavailable>Account balances unavailable.</Unavailable>
          )}
          {equityRows && (
            <GridTable pageSize={OVERVIEW_PAGE}
              columns={[
                { label: "Asset", cell: (row) => row.currency.toUpperCase(), sort: (row) => row.currency },
                { label: "Internal", align: "num", cell: (row) => row.internal, sort: (row) => row.internal },
                { label: "Venue", align: "num", cell: (row) => row.venue, sort: (row) => row.venue },
                {
                  label: "Delta",
                  align: "num",
                  cell: (row) => {
                    const delta = Number(row.venue) - Number(row.internal);
                    return delta === 0 ? "0" : delta.toString();
                  },
                },
              ]}
              rows={equityRows}
              rowKey={(row) => row.currency}
              empty="No asset balances to compare."
            />
          )}
          {balances && (
            <p className="panel-note">
              Balances: {balances.evidence.source} ·{" "}
              {balances.evidence.freshness} ·{" "}
              {balances.evidence.source_updated_at
                ? `${formatWitaTimestamp(balances.evidence.source_updated_at)} WITA`
                : "Source time unavailable"}
            </p>
          )}
        </Panel>
      </div>
      <div className="dashboard-row chart-row">
        <Panel
          title="Orders"
          href="/production/orders"
          evidence={resources.orders?.data.evidence}
          now={now}
        >
          {orders ? (
            <>
              <GridTable pageSize={OVERVIEW_PAGE}
                columns={[
                  { label: "State", cell: (row) => <OrderStateBadge state={row.state} />, sort: (row) => row.state },
                  { label: "Pair", cell: (row) => pairLabel(row.pair), sort: (row) => row.pair },
                  { label: "Side", cell: (row) => row.side.toUpperCase(), sort: (row) => row.side },
                  { label: "Price", align: "num", cell: (row) => row.limit_price ?? <span title="UNAVAILABLE">—</span>, sort: (row) => row.limit_price },
                  { label: "Quantity", align: "num", cell: (row) => row.desired_qty, sort: (row) => row.desired_qty },
                  { label: "Filled", align: "num", cell: (row) => row.filled_qty, sort: (row) => row.filled_qty },
                  {
                    label: "Note",
                    cell: (row) =>
                      row.state === "UNKNOWN" ? (
                        <span className="order-unknown">UNKNOWN</span>
                      ) : null,
                  },
                ]}
                rows={orders.data.filter(matchesScope).sort((a, b) => Number(WORKING.has(b.state)) - Number(WORKING.has(a.state)))}
                rowKey={(row) => row.internal_order_id}
                empty="No orders in this scope."
              />
              <p className="panel-note">
                First {orders.data.length} records · {orders.total ?? "unknown"}{" "}
                total · pair scope filters this page.
              </p>
            </>
          ) : (
            <Unavailable />
          )}
        </Panel>
        <Panel
          title="Recent Audit"
          href="/production/audit"
          evidence={resources.audit?.data.evidence}
          now={now}
        >
          {audit?.last_event ? (
            <dl className="dashboard-facts audit-facts">
              {Object.entries(audit.last_event).map(([key, value]) => (
                <div key={key}>
                  <dt>{key.replaceAll("_", " ")}</dt>
                  <dd>
                    {typeof value === "object"
                      ? JSON.stringify(value)
                      : String(value)}
                  </dd>
                </div>
              ))}
            </dl>
          ) : (
            <Unavailable>No authoritative audit event available.</Unavailable>
          )}
        </Panel>
      </div>
      <section className="qualification-note">
        <ShieldCheck size={17} />
        <div>
          <strong>Forward Qualification</strong>
          <p>
            Candidate qualification evidence is not available in this read
            model. Production eligibility is governed by backend release gates.
          </p>
        </div>
        <span>UNAVAILABLE</span>
      </section>
    </>
  );
}
