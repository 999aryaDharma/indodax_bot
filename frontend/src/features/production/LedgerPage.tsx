import { ArrowClockwise } from "@phosphor-icons/react";
import { getProductionLedger } from "../../api/client";
import type { LedgerTradeView } from "../../api/types";
import { useApi } from "../../api/useApi";
import { formatWitaTimestamp } from "../../app/time";
import { Button } from "../../components/Button";
import { Notice } from "../../components/Notice";
import { GridTable, MetricStrip, Panel } from "../../components/primitives";
import { formatIdrRounded, formatNumber, formatSignedIdr } from "../../lib/format";

const pairLabel = (pair: string) => pair.toUpperCase().replaceAll("_", "/");
const signedPct = (fraction: string) => `${Number(fraction) >= 0 ? "+" : "−"}${Math.abs(Number(fraction) * 100).toFixed(2).replace(".", ",")}%`;
const Signed = ({ value, children }: { value: string; children: string }) => <span className={Number(value) >= 0 ? "pnl-up" : "pnl-down"}>{children}</span>;

/** Closed round trips, newest first. A position the bot still holds is not here. */
export function ClosedTrades({ trades }: { trades: LedgerTradeView[] }) {
  return (
    <GridTable
      pageSize={20}
      rows={trades}
      rowKey={(row) => row.trade_id}
      empty="No closed trades yet. A trade is listed once the bot has sold everything it bought."
      columns={[
        { label: "Closed · WITA", align: "mono", cell: (row) => formatWitaTimestamp(row.closed_at), sort: (row) => row.closed_at },
        { label: "Pair", cell: (row) => pairLabel(row.pair), sort: (row) => row.pair },
        { label: "Net P&L", align: "num", cell: (row) => <Signed value={row.net_pnl}>{formatSignedIdr(Number(row.net_pnl))}</Signed>, sort: (row) => row.net_pnl },
        { label: "Return", align: "num", cell: (row) => <Signed value={row.return_fraction}>{signedPct(row.return_fraction)}</Signed>, sort: (row) => row.return_fraction },
        { label: "Agent", cell: (row) => row.strategy_id ?? <span title="No order links this fill to an agent">UNAVAILABLE</span>, sort: (row) => row.strategy_id },
        { label: "Quantity", align: "num", cell: (row) => formatNumber(row.quantity) },
        { label: "Avg buy", align: "num", cell: (row) => formatIdrRounded(row.avg_buy_price) },
        { label: "Avg sell", align: "num", cell: (row) => formatIdrRounded(row.avg_sell_price) },
        { label: "Gross", align: "num", cell: (row) => formatSignedIdr(Number(row.gross_pnl)), sort: (row) => row.gross_pnl },
        { label: "Fees", align: "num", cell: (row) => formatIdrRounded(row.fees), sort: (row) => row.fees },
      ]}
    />
  );
}

/** The bot's own books: what it earned after fees and every rupiah that moved. Read-only. */
export function LedgerPage({ now }: { now: Date }) {
  const { data, error, loading, reload } = useApi((signal) => getProductionLedger(signal), []);
  const view = data?.data;
  const ledger = view?.evidence.status === "AVAILABLE" ? view : undefined;
  const deposits = Number(ledger?.deposits ?? 0);
  return (
    <main className="workspace">
      <header className="page-heading">
        <div>
          <h1>Ledger</h1>
          <p>The bot's own books: closed trades after fees, and every cash movement. Your other coins and cash in the account are not part of it.</p>
        </div>
        <div className="heading-tools">
          <Button variant="secondary" size="sm" onClick={reload} disabled={loading}>
            <ArrowClockwise size={15} /> Refresh
          </Button>
        </div>
      </header>
      {loading && !view && <Notice tone="info" role="status">Loading the bot ledger…</Notice>}
      {error && (
        <Notice tone="critical" role="alert">
          <strong>Could not read the ledger</strong>
          <p>{error}{view ? " The values below are the last ones read." : ""}</p>
        </Notice>
      )}
      {view && !ledger && (
        <Notice tone="info" role="status">
          <strong>Ledger unavailable</strong>
          <p>{(view.evidence.reason ?? "The trader did not provide its ledger").replaceAll("_", " ")}. No profit or loss is estimated.</p>
        </Notice>
      )}
      {ledger && (
        <>
          <MetricStrip
            label="Ledger summary"
            items={[
              { label: "Net P&L since start", value: formatSignedIdr(Number(ledger.net_pnl)), note: `${formatSignedIdr(Number(ledger.gross_pnl))} from sales, minus ${formatIdrRounded(ledger.fees)} fees`, tone: Number(ledger.net_pnl) >= 0 ? "good" : "crit" },
              { label: "Closed trades", value: String(ledger.closed_trades), note: `${ledger.winning_trades} won after fees` },
              { label: "Bot cash", value: formatIdrRounded(ledger.cash), note: `Started with ${formatIdrRounded(ledger.initial_cash)}${deposits > 0 ? `, ${formatIdrRounded(ledger.deposits)} added` : ""}` },
              { label: "Bot equity", value: formatIdrRounded(ledger.bot_equity), note: "Cash plus the coins the bot holds" },
            ]}
          />
          <Panel title="Closed trades" meta={ledger.trades.length < ledger.closed_trades ? `newest ${ledger.trades.length} of ${ledger.closed_trades}` : undefined}>
            <ClosedTrades trades={ledger.trades} />
          </Panel>
          <Panel title="Cash movements" meta={ledger.entries.length < ledger.entries_total ? `newest ${ledger.entries.length} of ${ledger.entries_total}` : undefined}>
            <GridTable
              pageSize={20}
              rows={ledger.entries}
              rowKey={(row) => row.entry_id}
              empty="No cash has moved yet."
              columns={[
                { label: "Time · WITA", align: "mono", cell: (row) => formatWitaTimestamp(row.at), sort: (row) => row.at },
                { label: "Type", cell: (row) => ({ CAPITAL: "Starting cash", DEPOSIT: "Deposit", BUY: "Buy", SELL: "Sell" })[row.kind], sort: (row) => row.kind },
                { label: "Pair", cell: (row) => (row.pair ? pairLabel(row.pair) : "—"), sort: (row) => row.pair },
                { label: "Quantity", align: "num", cell: (row) => (row.quantity === null ? "—" : formatNumber(row.quantity)) },
                { label: "Price", align: "num", cell: (row) => (row.price === null ? "—" : formatIdrRounded(row.price)) },
                { label: "Fee", align: "num", cell: (row) => (row.fee === null ? "—" : formatIdrRounded(row.fee)) },
                { label: "Cash change", align: "num", cell: (row) => formatSignedIdr(Number(row.cash_delta)), sort: (row) => row.cash_delta },
                { label: "Cash after", align: "num", cell: (row) => formatIdrRounded(row.cash_after) },
              ]}
            />
          </Panel>
          <footer className="workspace-foot">
            {ledger.evidence.source} · {ledger.evidence.source_revision} entries · read {ledger.evidence.as_of ? `${formatWitaTimestamp(ledger.evidence.as_of)} WITA` : now.toISOString()}. Amounts are rounded to whole rupiah. The net total already counts the entry fee of a position that is still open.
          </footer>
        </>
      )}
    </main>
  );
}
