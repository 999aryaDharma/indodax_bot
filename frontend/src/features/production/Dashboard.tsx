import type { ReactNode } from "react";
import { ChartLine, ArrowUpRight, ShieldCheck } from "@phosphor-icons/react";
import type {
  ApiEnvelope,
  ResourceEvidence,
  PortfolioView,
  PositionsView,
  OrdersView,
  RiskView,
  ReconciliationView,
  AuditView,
} from "../../api/types";
import { formatAge, formatWitaTimestamp } from "../../app/time";
import { Table } from "./pages";

export type DashboardResources = {
  portfolio?: ApiEnvelope<PortfolioView>;
  positions?: ApiEnvelope<PositionsView>;
  orders?: ApiEnvelope<OrdersView>;
  risk?: ApiEnvelope<RiskView>;
  reconciliation?: ApiEnvelope<ReconciliationView>;
  audit?: ApiEnvelope<AuditView>;
};

export function dashboardData<T extends { evidence: ResourceEvidence }>(
  response?: ApiEnvelope<T>,
): T | undefined {
  return response &&
    ["AVAILABLE", "PARTIAL"].includes(response.status) &&
    ["AVAILABLE", "PARTIAL"].includes(response.data.evidence.status)
    ? response.data
    : undefined;
}

// Format decimal strings without rounding account values through floating point.
export function accountValue(
  value: string | null | undefined,
  currency?: string | null,
): string {
  if (value == null) return "—";
  const [whole, fraction] = value.split(".");
  return `${currency?.toUpperCase() === "IDR" ? "Rp " : currency ? `${currency.toUpperCase()} ` : ""}${whole.replace(/\B(?=(\d{3})+(?!\d))/g, ",")}${fraction ? `.${fraction}` : ""}`;
}

function Panel({
  title,
  href,
  evidence,
  now,
  children,
}: {
  title: string;
  href?: string;
  evidence?: ResourceEvidence;
  now: Date;
  children: ReactNode;
}) {
  return (
    <section className="dashboard-panel">
      <header className="dashboard-panel-heading">
        <h2>{title}</h2>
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

export function DashboardContent({
  resources = {},
  now,
  scope = "all",
  refreshing = false,
}: {
  resources?: DashboardResources;
  now: Date;
  scope?: string;
  refreshing?: boolean;
}) {
  const portfolio = dashboardData(resources.portfolio);
  const balances =
    portfolio?.balance_authority === "AVAILABLE" ? portfolio : undefined;
  const positions = dashboardData(resources.positions);
  const orders = dashboardData(resources.orders);
  const risk = dashboardData(resources.risk);
  const reconciliation = dashboardData(resources.reconciliation);
  const audit = dashboardData(resources.audit);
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
  const metrics = [
    {
      label: "Portfolio Equity",
      value: accountValue(balances?.equity, balances?.quote_currency),
      note:
        balances?.equity == null
          ? "Authoritative equity mark unavailable"
          : "Production account · authoritative mark",
      evidence: balances?.evidence,
    },
    { label: "Daily P&L", value: "—", note: "Daily return series unavailable" },
    {
      label: "Exposure",
      value: "—",
      note: "Account exposure snapshot unavailable",
    },
    {
      label: "Drawdown",
      value: "—",
      note: "Percentage and risk period unavailable",
    },
    {
      label: "Available Cash",
      value: accountValue(balances?.quote_available, balances?.quote_currency),
      note: "Available quote balance · account-wide",
      evidence: balances?.evidence,
    },
  ];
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
        <Panel title="Portfolio Equity & Drawdown" now={now}>
          <div className="chart-toolbar">
            <div className="chart-legend">
              <span>
                <i />
                Equity
              </span>
              <span>
                <i />
                Drawdown
              </span>
              <span className="chart-series-status">History unavailable</span>
            </div>
            <span className="chart-period">24H</span>
          </div>
          <div className="equity-empty">
            <ChartLine size={28} weight="light" />
            <strong>Waiting for portfolio history</strong>
            <p>
              The current API provides snapshots. A historical equity series is
              required to draw this chart.
            </p>
          </div>
          <div className="health-summary">
            <ShieldCheck size={15} />
            <div>
              <strong>Health Timeline</strong>
              <span>
                Historical service events are not available in this read model.
              </span>
            </div>
          </div>
        </Panel>
        <Panel
          title="Risk Overview"
          href="/production/risk"
          evidence={resources.risk?.data.evidence}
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
                {risk?.kill_switch_active == null
                  ? "UNKNOWN"
                  : risk.kill_switch_active
                    ? "ACTIVE"
                    : "INACTIVE"}
              </dd>
            </div>
            <div>
              <dt>Utilization · as reported</dt>
              <dd>{risk?.utilization ?? "—"}</dd>
            </div>
            <div>
              <dt>Drawdown · as reported</dt>
              <dd>{risk?.drawdown ?? "—"}</dd>
            </div>
            <div>
              <dt>Exposure limit</dt>
              <dd>UNAVAILABLE</dd>
            </div>
            <div>
              <dt>Risk policy</dt>
              <dd>UNAVAILABLE</dd>
            </div>
          </dl>
          <p className="panel-note">
            Backend risk safeguards retain order authority. Unknown values do
            not indicate healthy operation.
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
            <Table
              columns={[
                {
                  label: "Pair",
                  value: (row) => row.pair.toUpperCase().replaceAll("_", "/"),
                },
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
              rows={positions.data.filter(matchesScope)}
              rowKey={(row) => row.pair}
              emptyLabel="No positions in this scope."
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
              ]}
              rows={balances.balances}
              rowKey={(row) => row.currency}
              emptyLabel="No balance rows returned."
            />
          ) : (
            <Unavailable>Account balances unavailable.</Unavailable>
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
              <Table
                columns={[
                  {
                    label: "Pair",
                    value: (row) => row.pair.toUpperCase().replaceAll("_", "/"),
                  },
                  { label: "Side", value: (row) => row.side.toUpperCase() },
                  {
                    label: "Quantity",
                    value: (row) => row.desired_qty,
                    numeric: true,
                  },
                  {
                    label: "Filled",
                    value: (row) => row.filled_qty,
                    numeric: true,
                  },
                  {
                    label: "State",
                    value: (row) => (
                      <span
                        className={
                          row.state === "UNKNOWN" ? "order-unknown" : ""
                        }
                      >
                        {row.state}
                      </span>
                    ),
                  },
                ]}
                rows={orders.data.filter(matchesScope)}
                rowKey={(row) => row.internal_order_id}
                emptyLabel="No orders in this scope."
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
