import { useState } from "react";
import { Notice } from "../../components/Notice";
import { ArrowClockwise } from "@phosphor-icons/react";
import { getProductionEquityHistory, getProductionPortfolio, getProductionValuation } from "../../api/client";
import { useApi } from "../../api/useApi";
import { Button } from "../../components/Button";
import { EquityChart } from "../../components/charts";
import { GridTable, MetricStrip, Panel, Segmented } from "../../components/primitives";
import { formatAmount, nonZeroBalances } from "../../lib/format";

const RANGES = ["1h", "6h", "24h", "7d", "30d", "90d"] as const;
type Range = (typeof RANGES)[number];
const SWATCH = ["var(--blue)", "var(--amber)", "var(--indigo)", "var(--bar-neutral)", "var(--green)"];

const idr = (value: number | null) =>
  formatAmount(value);
const pct = (fraction: number | null, digits = 1) => (fraction == null ? "—" : `${(fraction * 100).toFixed(digits).replace(".", ",")}%`);

export function PortfolioMonitor({ now }: { now: Date }) {
  const [range, setRange] = useState<Range>("24h");
  const portfolio = useApi((signal) => getProductionPortfolio(signal), []);
  const valuation = useApi((signal) => getProductionValuation(signal), []);
  const history = useApi((signal) => getProductionEquityHistory(range, signal), [range]);
  const reload = () => [portfolio, valuation, history].forEach((state) => state.reload());

  const book = portfolio.data?.data;
  const authoritative = book?.balance_authority === "AVAILABLE";
  const val = valuation.data?.data.evidence.status === "UNAVAILABLE" ? undefined : valuation.data?.data;
  const hist = history.data?.data.evidence.status === "AVAILABLE" ? history.data.data : undefined;
  const equity = val?.equity ? Number(val.equity) : null;
  const cash = book?.quote_available != null ? Number(book.quote_available) + Number(book.quote_hold ?? 0) : null;
  const first = hist?.points[0];
  const last = hist?.points[hist.points.length - 1];
  const change = first && last ? Number(last.equity) - Number(first.equity) : null;
  const changeFraction = first && change != null && Number(first.equity) !== 0 ? change / Number(first.equity) : null;
  const dailyPnl = hist?.daily_pnl != null ? Number(hist.daily_pnl) : null;
  const quote = (book?.quote_currency ?? "idr").toUpperCase();

  const allocation = [
    ...(cash != null ? [{ key: quote, label: `${quote} cash`, amount: cash, share: equity ? cash / equity : null }] : []),
    ...(val?.assets.map((asset) => ({
      key: asset.currency,
      label: asset.currency.toUpperCase(),
      amount: asset.value ? Number(asset.value) : null,
      share: asset.weight ? Number(asset.weight) : null,
    })) ?? []),
  ];
  const estimatedValue = (currency: string, total: string): number | null => {
    if (currency === quote.toLowerCase()) return Number(total);
    const value = val?.assets.find((a) => a.currency === currency)?.value;
    return value ? Number(value) : null;
  };

  return (
    <main className="workspace">
      <header className="page-heading">
        <div>
          <h1>Portfolio</h1>
          <p>Balance composition, allocation by asset and observed equity over time. Balances are the venue's; valuations use public marks.</p>
        </div>
        <div className="heading-tools">
          <Button variant="secondary" size="sm" onClick={reload}>
            <ArrowClockwise size={15} /> Refresh
          </Button>
        </div>
      </header>
      {portfolio.error && (
        <Notice tone="critical" role="alert">
          <strong>Could not read the portfolio</strong>
          <p>{portfolio.error}</p>
        </Notice>
      )}
      {book && !authoritative && (
        <Notice tone="info" role="status">
          <strong>Balance authority unavailable</strong>
          <p>{(book.evidence.reason ?? "The venue account was not readable").replaceAll("_", " ")}. No balance is shown unverified.</p>
        </Notice>
      )}
      {book && authoritative && (
        <>
          <MetricStrip
            label="Portfolio summary"
            items={[
              { label: "Portfolio equity", value: equity != null ? `${quote} ${idr(equity)}` : "—", note: equity == null ? (valuation.data?.data.evidence.reason ?? "").replaceAll("_", " ") : undefined },
              { label: "Available cash", value: book.quote_available != null ? `${quote} ${idr(Number(book.quote_available))}` : "—" },
              { label: "In positions", value: val?.exposure ? `${quote} ${idr(Number(val.exposure))}` : "—" },
              { label: "Daily P&L", value: dailyPnl != null ? `${dailyPnl >= 0 ? "+" : "−"}${quote} ${idr(Math.abs(dailyPnl))}` : "—", note: hist?.daily_pnl_fraction ? `${Number(hist.daily_pnl_fraction) >= 0 ? "+" : "−"}${Math.abs(Number(hist.daily_pnl_fraction) * 100).toFixed(2).replace(".", ",")}%` : undefined, tone: dailyPnl == null ? undefined : dailyPnl >= 0 ? "good" : "crit" },
              { label: `${range.toUpperCase()} change`, value: change != null ? `${change >= 0 ? "+" : "−"}${quote} ${idr(Math.abs(change))}` : "—", note: changeFraction != null ? `${changeFraction >= 0 ? "+" : "−"}${Math.abs(changeFraction * 100).toFixed(2).replace(".", ",")}% · observed` : undefined, tone: change == null ? undefined : change >= 0 ? "good" : "crit" },
            ]}
          />
          <Panel
            title="Portfolio Equity & Drawdown"
            actions={<Segmented label="Equity range" value={range} onChange={setRange} options={RANGES.map((value) => ({ value, label: value.toUpperCase() }))} />}
          >
            {hist && hist.points.length > 1 ? (
              <EquityChart points={hist.points} now={now} />
            ) : (
              <p className="chart-empty" role="status">
                {(history.data?.data.evidence.reason ?? "Waiting for observations").replaceAll("_", " ")}
              </p>
            )}
            {hist && (
              <p className="panel-note panel-note--pad">
                Observed since {hist.observed_since ? new Date(hist.observed_since).toISOString().slice(0, 16).replace("T", " ") : "—"} UTC · {hist.total_points} samples.
              </p>
            )}
          </Panel>
          <div className="risk-mid">
            <Panel title="Allocation by asset">
              <ul className="alloc-list">
                {allocation.length === 0 && <li>No allocation available.</li>}
                {allocation.map((row, index) => (
                  <li key={row.key}>
                    <span>
                      <i className="dot" style={{ background: SWATCH[index % SWATCH.length] }} />
                      {row.label}
                      <small>{quote} {idr(row.amount)}</small>
                    </span>
                    <b>{pct(row.share)}</b>
                  </li>
                ))}
              </ul>
            </Panel>
            <Panel title="Balance detail" meta={`${quote} + crypto`}>
              <GridTable
                pageSize={10}
                initialSort={{ label: `Est. value (${quote})`, desc: true }}
                rows={nonZeroBalances(book.balances)}
                rowKey={(row) => row.currency}
                empty="No balances returned."
                columns={[
                  { label: "Asset", cell: (row) => row.currency.toUpperCase(), sort: (row) => row.currency },
                  { label: "Amount", align: "num", cell: (row) => row.total, sort: (row) => row.total },
                  { label: "On hold", align: "num", cell: (row) => row.hold, sort: (row) => row.hold },
                  {
                    label: `Est. value (${quote})`,
                    align: "num",
                    sort: (row) => estimatedValue(row.currency, row.total),
                    cell: (row) => {
                      const value = estimatedValue(row.currency, row.total);
                      return value != null ? idr(value) : <span title="UNAVAILABLE">—</span>;
                    },
                  },
                  {
                    label: "Share",
                    align: "num",
                    sort: (row) => allocation.find((a) => a.key.toLowerCase() === row.currency)?.share ?? null,
                    cell: (row) => {
                      const share = allocation.find((a) => a.key.toLowerCase() === row.currency)?.share ?? null;
                      return pct(share);
                    },
                  },
                ]}
              />
            </Panel>
          </div>
        </>
      )}
      <footer className="workspace-foot">Balances from production.venue_account · valuation at public marks · observed {now.toISOString().slice(11, 19)} UTC.</footer>
    </main>
  );
}
