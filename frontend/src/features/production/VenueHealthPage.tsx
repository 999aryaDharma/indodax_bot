import { ArrowClockwise, CheckCircle, MinusCircle, ProhibitInset, ShieldWarning } from "@phosphor-icons/react";
import { Notice } from "../../components/Notice";
import { getProductionOverview, getProductionReconciliation, getProductionVenueHealth } from "../../api/client";
import { useApi } from "../../api/useApi";
import { Button } from "../../components/Button";
import { GridTable, MetricStrip, Panel, StatusBadge } from "../../components/primitives";
import { formatAge } from "../../app/time";

/** What each client method really calls. The console's client has no trade or withdraw path. */
const ENDPOINTS: Record<string, { path: string; http: string }> = {
  get_account_snapshot: { path: "/tapi (method=getInfo)", http: "POST" },
  get_open_orders: { path: "/tapi (method=openOrders)", http: "POST" },
  get_order: { path: "/tapi (method=getOrder)", http: "POST" },
  get_trade_fills: { path: "/api/v2/myTrades", http: "GET" },
  get_order_history: { path: "/api/v2/order/histories", http: "GET" },
};
const BLOCKED = [
  { path: "/tapi (method=trade)", http: "POST", note: "BLOCKED IN CODE" },
  { path: "/tapi (method=cancelOrder)", http: "POST", note: "BLOCKED IN CODE" },
  { path: "/tapi (method=withdrawCoin)", http: "POST", note: "FORBIDDEN" },
];

const pct = (value: string | null) => (value === null ? "NO OBSERVATIONS" : `${(Number(value) * 100).toFixed(2)}%`);
const ms = (value: number | null) => (value === null ? "NO OBSERVATIONS" : `${Math.round(value)} ms`);
const health = (word: string | undefined) =>
  word === "HEALTHY" ? "HEALTHY" : word === "WARNING" ? "WARNING" : word === "CRITICAL" ? "CRITICAL" : "UNKNOWN";
const tone = (word: string): "good" | "crit" | undefined => (word === "HEALTHY" ? "good" : word === "CRITICAL" ? "crit" : undefined);

/** Request health of the Indodax connection as this process observed it. Not a probe. */
export function VenueHealthPage({ now }: { now: Date }) {
  const venue = useApi((signal) => getProductionVenueHealth(signal), []);
  const overview = useApi((signal) => getProductionOverview(signal), []);
  const reconciliation = useApi((signal) => getProductionReconciliation(signal), []);
  const reloadAll = () => [venue, overview, reconciliation].forEach((state) => state.reload());
  const view = venue.data?.data;
  const trading = view?.trade_client_in_use === true;
  const observed = view && view.evidence.status !== "UNAVAILABLE";
  const privateWord = health(overview.data?.data.venue_health);
  const publicWord = health(overview.data?.data.market_health);
  const rec = reconciliation.data?.data;
  const recAge = rec?.evidence.status === "AVAILABLE" && rec.evidence.source_updated_at ? formatAge(rec.evidence.source_updated_at, now) : "UNAVAILABLE";
  const successRate = view?.error_rate != null ? String(1 - Number(view.error_rate)) : null;
  const byMethod = new Map(view?.by_method.map((row) => [row.method, row]) ?? []);

  return (
    <main className="workspace">
      <header className="page-heading">
        <div>
          <h1>Indodax</h1>
          <p>Connection health and request activity for the Indodax private and public APIs, as this process observed them. No extra calls are made to measure it.</p>
        </div>
        <div className="heading-tools">
          <Button variant="secondary" size="sm" onClick={reloadAll}>
            <ArrowClockwise size={15} /> Refresh
          </Button>
        </div>
      </header>
      {venue.error && (
        <Notice tone="critical" role="alert">
          <strong>Could not read venue health</strong>
          <p>{venue.error}</p>
        </Notice>
      )}
      {view && !observed && (
        <Notice tone="info" role="status">
          <strong>No venue health source</strong>
          <p>{(view.evidence.reason ?? "").replaceAll("_", " ")}. Nothing is shown as healthy without observed requests.</p>
        </Notice>
      )}
      {view && observed && (
        <>
          <MetricStrip
            label="Connection summary"
            items={[
              { label: "Public API", value: publicWord, tone: tone(publicWord), note: "from the public ticker" },
              { label: "Private API", value: privateWord, tone: tone(privateWord), note: "from observed request outcomes" },
              { label: "Auth", value: view.last_success_at ? "VALID" : "UNKNOWN", tone: view.last_success_at ? "good" : undefined, note: view.last_success_at ? "a private call succeeded" : "no successful private call yet" },
              { label: "Last private request", value: view.last_success_at ? `${formatAge(view.last_success_at, now).replace(" ago", "")} ago` : "NEVER IN WINDOW" },
              { label: "Last reconciliation", value: recAge },
            ]}
          />
          <div className="risk-mid venue-split">
            <Panel title="Permission scope" meta={trading ? "API key capabilities · trader holds a separate trade key" : "API key capabilities · read-only enforced"}>
              <ul className="check-list">
                <li>
                  <span>
                    <strong><CheckCircle size={14} aria-hidden="true" /> VIEW / INFO</strong>
                    <small>Balance, order history, trade history</small>
                  </span>
                  <StatusBadge tone="good">REQUIRED</StatusBadge>
                </li>
                <li>
                  <span>
                    <strong><MinusCircle size={14} aria-hidden="true" /> TRADE</strong>
                    <small>{trading ? "The trader places and cancels limit orders with its own trade key, only after your approval; those calls are not counted below" : "This console's client has no trade code path"}</small>
                  </span>
                  <StatusBadge tone={trading ? "warn" : "neutral"}>{trading ? "IN USE BY TRADER" : "NOT USED"}</StatusBadge>
                </li>
                <li>
                  <span>
                    <strong><ShieldWarning size={14} aria-hidden="true" /> WITHDRAW</strong>
                    <small>Never requested, never used, hard-blocked in code</small>
                  </span>
                  <StatusBadge tone="crit">FORBIDDEN FOR BOT</StatusBadge>
                </li>
              </ul>
              <p className="panel-note panel-note--pad">
                What the key actually permits is UNAVAILABLE: Indodax does not expose a key's scope to the key itself. {view.permission_scope_reason ?? ""}
              </p>
            </Panel>
            <Panel title="Request activity" meta={`last ${view.window_seconds === null ? "?" : Math.round(view.window_seconds / 60)} min`}>
              <dl className="kv-rows kv-rows--num">
                <div><dt>Total requests</dt><dd>{view.requests_total}</dd></div>
                <div><dt>Success rate</dt><dd>{successRate === null ? "NO OBSERVATIONS" : pct(successRate)}</dd></div>
                <div><dt>Errors</dt><dd>{view.errors_total}{view.last_error_kind ? ` · last ${view.last_error_kind}` : ""}</dd></div>
                <div><dt>Latency p50</dt><dd>{ms(view.latency_p50_ms)}</dd></div>
                <div><dt>Latency p95</dt><dd>{ms(view.latency_p95_ms)}</dd></div>
                <div><dt>Last successful call</dt><dd>{view.last_success_at ? formatAge(view.last_success_at, now) : "NEVER IN WINDOW"}</dd></div>
              </dl>
              <p className="panel-note panel-note--pad">An idle window shows NO OBSERVATIONS, not a healthy score. 429 and 5xx counts are not classified separately yet.</p>
            </Panel>
          </div>
          <Panel title="Endpoint activity" meta="allowed endpoints only, enforced in code">
            <GridTable
              rows={[
                ...Object.entries(ENDPOINTS).map(([method, endpoint]) => ({ key: method, ...endpoint, stat: byMethod.get(method), blocked: null as string | null })),
                ...BLOCKED.map((row) => ({ key: row.path, path: row.path, http: row.http, stat: undefined, blocked: trading && row.note === "BLOCKED IN CODE" ? "TRADER ONLY · NOT COUNTED HERE" : row.note })),
              ]}
              rowKey={(row) => row.key}
              empty="No endpoints."
              columns={[
                { label: "Endpoint", align: "mono", cell: (row) => <span className={row.blocked ? "muted" : undefined}>{row.path}{row.blocked ? "" : <small className="muted"> · {row.key}</small>}</span> },
                { label: "Method", align: "mono", cell: (row) => row.http },
                { label: "Calls", align: "num", cell: (row) => (row.blocked ? 0 : (row.stat?.count ?? 0)) },
                { label: "Errors", align: "num", cell: (row) => (row.blocked ? "—" : (row.stat?.errors ?? 0)) },
                { label: "Last call", align: "muted", cell: (row) => (row.stat ? formatAge(row.stat.last_at, now) : "never called") },
                {
                  label: "Status",
                  cell: (row) =>
                    row.blocked === "FORBIDDEN" ? (
                      <StatusBadge tone="crit" icon={<ShieldWarning size={11} weight="bold" />}>FORBIDDEN</StatusBadge>
                    ) : row.blocked ? (
                      <span className="muted"><ProhibitInset size={12} aria-hidden="true" /> {row.blocked}</span>
                    ) : (
                      <StatusBadge tone="good" icon={<CheckCircle size={11} weight="bold" />}>ALLOWED</StatusBadge>
                    ),
                },
              ]}
            />
          </Panel>
        </>
      )}
      <footer className="workspace-foot">Observed by this process over its own calls · {now.toISOString().slice(11, 19)} UTC.</footer>
    </main>
  );
}
