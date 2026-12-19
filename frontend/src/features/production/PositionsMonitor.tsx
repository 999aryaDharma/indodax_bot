import { ArrowClockwise } from "@phosphor-icons/react";
import { formatAmount } from "../../lib/format";
import { Notice } from "../../components/Notice";
import { getProductionLedger, getProductionPositions, getProductionValuation } from "../../api/client";
import { useApi } from "../../api/useApi";
import { Button } from "../../components/Button";
import { GridTable, MetricStrip, Panel, StatusBadge } from "../../components/primitives";
import { ClosedTrades } from "./LedgerPage";

const n = (value: string | null | undefined) => (value == null ? null : Number(value));
const idr = (value: number | null) =>
  formatAmount(value);
const signed = (value: number) => `${value >= 0 ? "+" : "−"}${idr(Math.abs(value))}`;
const percent = (value: number, digits = 1) => `${value >= 0 ? "+" : "−"}${Math.abs(value * 100).toFixed(digits)}%`;
const pair = (value: string) => value.toUpperCase().replace("_", "/");

type Row = {
  pair: string;
  base: string;
  qty: number;
  avgEntry: number | null;
  mark: number | null;
  exposure: number | null;
  pnl: number | null;
  pnlFraction: number | null;
  weight: number | null;
};

export function PositionsMonitor({ now }: { now: Date }) {
  const positions = useApi((signal) => getProductionPositions(signal), []);
  const valuation = useApi((signal) => getProductionValuation(signal), []);
  const ledger = useApi((signal) => getProductionLedger(signal), []);
  const reload = () => [positions, valuation, ledger].forEach((state) => state.reload());
  const view = positions.data?.data;
  const val = valuation.data?.data.evidence.status === "UNAVAILABLE" ? undefined : valuation.data?.data;
  const authoritative = view?.financial_authority === "AVAILABLE";
  const equity = n(val?.equity);
  const marks = new Map(val?.assets.map((asset) => [asset.currency, n(asset.mark_price)]) ?? []);

  const rows: Row[] = (view?.data ?? []).map((position) => {
    const base = position.pair.split("_")[0];
    const qty = Number(position.base_qty);
    const cost = Number(position.cost_basis);
    const mark = marks.get(base) ?? null;
    const exposure = mark == null ? null : qty * mark;
    const pnl = exposure == null ? null : exposure - cost;
    return {
      pair: position.pair,
      base,
      qty,
      avgEntry: qty > 0 ? cost / qty : null,
      mark,
      exposure,
      pnl,
      pnlFraction: pnl == null || cost === 0 ? null : pnl / cost,
      weight: exposure == null || !equity ? null : exposure / equity,
    };
  });
  const open = rows.filter((row) => row.qty > 0);
  const priced = open.filter((row) => row.exposure != null);
  const grossExposure = priced.reduce((sum, row) => sum + (row.exposure ?? 0), 0);
  const totalPnl = priced.reduce((sum, row) => sum + (row.pnl ?? 0), 0);
  const largest = [...priced].sort((a, b) => (b.weight ?? 0) - (a.weight ?? 0))[0];
  const complete = open.length > 0 && priced.length === open.length;

  return (
    <main className="workspace">
      <header className="page-heading">
        <div>
          <h1>Positions</h1>
          <p>Open positions from the Production ledger with observed mark price, unrealized P&L and exposure. Values are read-only.</p>
        </div>
        <div className="heading-tools">
          <Button variant="secondary" size="sm" onClick={reload}>
            <ArrowClockwise size={15} /> Refresh
          </Button>
        </div>
      </header>
      {positions.error && (
        <Notice tone="critical" role="alert">
          <strong>Could not read positions</strong>
          <p>{positions.error}</p>
        </Notice>
      )}
      {view && !authoritative && (
        <Notice tone="info" role="status">
          <strong>Position authority unavailable</strong>
          <p>
            {(view.evidence.reason ?? "The execution ledger is not corroborated by a healthy reconciliation").replaceAll("_", " ")}. Quantities are hidden rather than shown unverified.
          </p>
        </Notice>
      )}
      {view && authoritative && (
        <>
          <MetricStrip
            label="Position summary"
            items={[
              { label: "Open positions", value: String(open.length) },
              { label: "Gross exposure", value: complete && equity ? `${((grossExposure / equity) * 100).toFixed(1)}%` : "—", note: complete ? `IDR ${idr(grossExposure)}` : "Needs marks for every position" },
              { label: "Total unrealized P&L", value: complete ? `${totalPnl >= 0 ? "+" : "−"}IDR ${idr(Math.abs(totalPnl))}` : "—", tone: complete ? (totalPnl >= 0 ? "good" : "crit") : undefined },
              { label: "Largest position", value: largest ? `${pair(largest.pair)} · ${((largest.weight ?? 0) * 100).toFixed(1)}%` : "—" },
              { label: "Avg holding time", value: "UNAVAILABLE", note: "Entry time is not in the ledger snapshot" },
            ]}
          />
          <Panel title="Open positions" meta={`${open.length} active · ledger revision ${view.evidence.source_revision ?? "—"}`}>
            <GridTable
              rows={open}
              rowKey={(row) => row.pair}
              empty="No open positions in the Production ledger."
              columns={[
                { label: "Pair", cell: (row) => pair(row.pair), sort: (row) => row.pair },
                { label: "Side", cell: () => <StatusBadge tone="info">LONG</StatusBadge> },
                { label: "Qty", align: "num", cell: (row) => row.qty, sort: (row) => row.qty },
                { label: "Avg entry", align: "num", cell: (row) => idr(row.avgEntry), sort: (row) => row.avgEntry },
                { label: "Mark", align: "num", cell: (row) => idr(row.mark) },
                { label: "Exposure", align: "num", cell: (row) => (row.exposure == null ? "—" : `IDR ${idr(row.exposure)}`), sort: (row) => row.exposure },
                {
                  label: "Unrealized P&L",
                  align: "num",
                  sort: (row) => row.pnlFraction,
                  cell: (row) =>
                    row.pnl == null || row.pnlFraction == null ? (
                      "—"
                    ) : (
                      <span className={row.pnl >= 0 ? "pnl-up" : "pnl-down"} title={`${signed(row.pnl)} IDR`}>
                        {percent(row.pnlFraction)}
                      </span>
                    ),
                },
                { label: "Of equity", align: "num", cell: (row) => (row.weight == null ? "—" : `${(row.weight * 100).toFixed(1)}%`), sort: (row) => row.weight },
                { label: "Age", align: "muted", cell: () => <span title="UNAVAILABLE: entry time is not in the ledger snapshot">—</span> },
              ]}
            />
            {!val && (
              <p className="panel-note">
                Mark prices unavailable ({(valuation.data?.data.evidence.reason ?? "no mark source").replaceAll("_", " ")}); exposure and P&L are not estimated.
              </p>
            )}
          </Panel>
          <Panel title="Recently closed" meta="newest 5 · all of them are on the Ledger page">
            {ledger.data?.data.evidence.status === "AVAILABLE" ? (
              <ClosedTrades trades={ledger.data.data.trades.slice(0, 5)} />
            ) : (
              <p className="panel-note">
                UNAVAILABLE ({(ledger.data?.data.evidence.reason ?? ledger.error ?? "ledger not read yet").replaceAll("_", " ")}). No closed trades are inferred.
              </p>
            )}
          </Panel>
        </>
      )}
      <footer className="workspace-foot">Observed {now.toISOString().slice(11, 19)} UTC · quantities from the ledger, marks from the observation layer.</footer>
    </main>
  );
}
