import { useCallback, useState, type ReactNode } from "react";
import { ShieldWarning } from "@phosphor-icons/react";
import type { ApprovalsView } from "../../api/types";
import { Button } from "../../components/Button";
import { GridTable } from "../../components/primitives";
import type { ProductionStatus } from "../../app/status";
import { ApprovalInbox } from "./approvals";
import { dashboardData, type DashboardResources } from "./Dashboard";
import { formatIdrRounded, formatNumber, formatSignedIdr } from "../../lib/format";

const UNAVAILABLE = "UNAVAILABLE";
const pairLabel = (pair: string) => pair.toUpperCase().replaceAll("_", "/");
const pctText = (value: number | null) => (value === null || !Number.isFinite(value) ? UNAVAILABLE : `${value >= 0 ? "+" : "−"}${Math.abs(value).toFixed(2).replace(".", ",")}%`);

/** Why no new entry can happen now, in plain words; null when entries are allowed. */
export function blockingReason(status: ProductionStatus): string | null {
  const mode = status.overview?.mode ?? status.command?.effective_mode ?? null;
  if (status.command?.kill_switch_active === true || status.risk?.kill_switch_active === true) return "Kill switch armed: no new orders";
  if (mode === null) return "Mode unavailable: entry state unknown";
  if (mode !== "MANUAL_APPROVAL") return `Mode ${mode}: no new orders until Resume`;
  const recon = status.reconciliation;
  if (status.overview?.reconciliation_healthy === false || recon?.healthy === false || (recon?.mismatch_count ?? 0) > 0) {
    return "Reconciliation mismatch: no new orders until it matches";
  }
  const unknown = status.overview?.unknown_orders_count ?? 0;
  if (unknown > 0) return `${unknown} UNKNOWN order${unknown === 1 ? "" : "s"}: reconcile before new orders`;
  if (status.command?.entries_paused === true) return "Entries paused";
  if (status.command?.entries_paused == null) return "Pause state unavailable";
  return null;
}

function Fact({ label, note, alert, tone, children }: { label: string; note?: ReactNode; alert?: boolean; tone?: string; children: ReactNode }) {
  return (
    <div>
      <dt>{label}</dt>
      <dd className={tone}>{children}</dd>
      {note && <dd className={`today-note ${alert ? "is-alert" : ""}`}>{note}</dd>}
    </div>
  );
}

/** "Hari ini / Today": what the owner needs at a glance. Unknown is UNAVAILABLE, never zero. */
export function TodaySection({ resources, status, now, onNavigate }: { resources: DashboardResources; status: ProductionStatus; now: Date; onNavigate: (path: string) => void }) {
  const [pool, setPool] = useState<string | null>(null);
  const onLoaded = useCallback((view: ApprovalsView | null) => {
    const known = view && [...view.pending, ...view.recent].find((item) => item.pool_idr !== null);
    if (known) setPool(known.pool_idr);
  }, []);
  const positions = dashboardData(resources.positions);
  const valuation = dashboardData(resources.valuation);
  const limits = dashboardData(resources.limits);
  const marks = new Map(valuation?.assets.map((asset) => [asset.currency, asset.mark_price]) ?? []);
  const rows = (positions?.data ?? []).map((row) => {
    const mark = marks.get(row.pair.split("_")[0]);
    const markN = mark == null ? null : Number(mark);
    const qty = Number(row.base_qty);
    const distance = (price: string | null | undefined) => (price == null || markN === null ? null : ((Number(price) - markN) / markN) * 100);
    return {
      row,
      mark: mark ?? null,
      unrealized: markN === null ? null : qty * markN - Number(row.cost_basis),
      toStop: distance(row.stop_loss),
      toTarget: distance(row.take_profit),
    };
  });
  const unrealized = positions && rows.every((r) => r.unrealized !== null) ? rows.reduce((sum, r) => sum + (r.unrealized ?? 0), 0) : null;
  const reason = blockingReason(status);
  const mode = status.overview?.mode ?? status.command?.effective_mode ?? UNAVAILABLE;
  const ledger = dashboardData(resources.ledger);
  const net = ledger?.net_pnl == null ? null : Number(ledger.net_pnl);
  const tone = (value: number | null) => (value === null || value === 0 ? undefined : value > 0 ? "pnl-up" : "pnl-down");
  const room = (key: string, label: string) => {
    const item = limits?.items.find((entry) => entry.key === key);
    if (!item || item.used === null || item.limit === null) return <Fact label={label}>{UNAVAILABLE}</Fact>;
    const left = (Math.max(0, Number(item.limit) - Number(item.used)) * 100).toFixed(1).replace(".", ",");
    return <Fact label={label} note={`left of the ${(Number(item.limit) * 100).toFixed(0)}% limit`}>{left}%</Fact>;
  };
  return (
    <section className="today panel" aria-label="Hari ini / Today">
      <header className="panel__head">
        <h2>Hari ini · Today</h2>
        <div className="panel__actions">
          <Button variant="destructive" size="sm" onClick={() => onNavigate("/production/operations")} aria-label="Halt: open Pause Entry and the kill switch" title="Opens Operations. Pause Entry stops new buys and keeps stop/target exits running; the kill switch also stops take-profit and strategy exits, but the protective stop-loss still fires.">
            <ShieldWarning size={14} /> Halt
          </Button>
        </div>
      </header>
      <dl className="today-facts">
        <Fact label="Mode" note={reason ?? "New entries allowed, each needs your approval"} alert={reason !== null}>
          {mode}
        </Fact>
        <Fact label="Bot equity" note={pool === null ? "Cash plus the coins the bot holds" : `Policy pool ${formatIdrRounded(pool)}`}>
          {formatIdrRounded(ledger?.bot_equity)}
        </Fact>
        <Fact
          label="Realized P&L since start"
          tone={tone(net)}
          note={
            ledger ? (
              <>
                After {formatIdrRounded(ledger.fees)} fees · {ledger.winning_trades} of {ledger.closed_trades} trades won ·{" "}
                <a href="/production/ledger" onClick={(event) => { event.preventDefault(); onNavigate("/production/ledger"); }}>Open ledger</a>
              </>
            ) : undefined
          }
        >
          {formatSignedIdr(net)}
        </Fact>
        <Fact label="Unrealized P&L" tone={tone(unrealized)} note={rows.length === 0 && positions ? "No open bot positions" : "Open bot positions"}>
          {formatSignedIdr(unrealized)}
        </Fact>
        {room("daily_loss", "Room for daily loss")}
        {room("drawdown", "Room for drawdown")}
      </dl>
      <h3>Pending approvals</h3>
      <ApprovalInbox now={now} compact onLoaded={onLoaded} />
      <h3>Open positions</h3>
      {positions ? (
        <GridTable
          pageSize={8}
          columns={[
            { label: "Pair", cell: (r) => pairLabel(r.row.pair), sort: (r) => r.row.pair },
            { label: "Quantity", align: "num", cell: (r) => formatNumber(r.row.base_qty) },
            { label: "Mark", align: "num", cell: (r) => formatIdrRounded(r.mark) },
            { label: "Unrealized", align: "num", cell: (r) => formatSignedIdr(r.unrealized), sort: (r) => r.unrealized ?? 0 },
            { label: "To stop", align: "num", cell: (r) => (r.row.stop_loss == null ? UNAVAILABLE : `${pctText(r.toStop)} · ${formatIdrRounded(r.row.stop_loss)}`) },
            { label: "To target", align: "num", cell: (r) => (r.row.take_profit == null ? "NOT SET / UNAVAILABLE" : `${pctText(r.toTarget)} · ${formatIdrRounded(r.row.take_profit)}`) },
          ]}
          rows={rows}
          rowKey={(r) => r.row.pair}
          empty="No open bot positions."
        />
      ) : (
        <p className="muted">Bot positions unavailable.</p>
      )}
    </section>
  );
}
