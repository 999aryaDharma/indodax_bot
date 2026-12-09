import { useEffect, useState, type ReactNode } from "react";
import { ArrowLeft } from "@phosphor-icons/react";
import { getBacktestReport, getResearchDetail, researchIdentity, type BacktestReport, type BacktestTrade, type ResearchItem } from "../../api/research";
import { Button } from "../../components/Button";
import { useMeasuredWidth } from "../../components/charts";
import { Notice } from "../../components/Notice";
import { GridTable, MetricStrip, Panel } from "../../components/primitives";
import { coin, describe, percent, rupiah } from "./AgentStage";
import { GLOSSARY } from "./glossary";
import { Empty, Facts, Shell, obj, str, useCollection } from "./Registries";
import "./AgentStage.css";
import "./Backtests.css";

// ---------------------------------------------------------------------------------------------
// Plain words for one run: strategy, model, money, time
// ---------------------------------------------------------------------------------------------
type Metric = { value: string | null; status: string; reason: string | null };
const metricOf = (row: ResearchItem, key: string): Metric | null => {
  const value = obj(obj(row.performance)[key]);
  return typeof value.status === "string" ? (value as Metric) : null;
};

const REASONS: Record<string, string> = {
  COST_SCHEDULE_NOT_VERIFIED: "jadwal fee belum terverifikasi",
  COST_SCHEDULE_UNAVAILABLE: "jadwal fee tidak terbaca",
  FEES_UNKNOWN: "fee belum terikat ke run ini",
  CAPITAL_NOT_POSITIVE: "modal tidak positif",
  "no closed trades": "belum ada trade selesai",
  "no losing trade": "tidak ada trade rugi",
  "no winning trade": "tidak ada trade untung",
};
/** A machine reason as a short phrase; unknown codes stay readable rather than hidden. */
const why = (reason: unknown) => {
  const text = str(reason);
  const code = text.split(":")[0];
  return REASONS[code] ?? REASONS[text] ?? (code.replaceAll("_", " ").toLowerCase() || "tidak tercatat");
};

/** Strategy and model from the run's name or pipeline id (the batch naming: …-c02-m02). */
export function runOf(row: ResearchItem) {
  const manifest = obj(row.manifest);
  const name = str(row.name) || str(manifest.name);
  const pipeline = str(obj(manifest.pipeline_ref).id);
  const d = describe(`${name}-${pipeline.replaceAll("_", "-")}`);
  const [strategyCode, modelCode] = [d.codes.split(" + ")[0] ?? "", d.hasModel ? d.codes.split(" + ")[1] ?? "" : ""];
  const gloss = (code: string) => GLOSSARY.find((entry) => entry.term === code || entry.aka?.includes(code))?.text ?? null;
  return {
    title: d.strategy ? d.title : name || pipeline || researchIdentity(row),
    codes: d.codes,
    strategy: d.strategy ? `${d.strategy.name} (${strategyCode})` : strategyCode || pipeline || "—",
    strategyIdea: d.strategy?.idea ?? (strategyCode ? gloss(strategyCode) : null),
    model: modelCode ? `${d.model?.name ?? modelCode} (${modelCode})` : null,
    modelIdea: d.model?.idea ?? (modelCode ? gloss(modelCode) : null),
    pairs: (Array.isArray(manifest.pairs) ? manifest.pairs : []).map((pair) => `${coin(str(pair))}/IDR`).join(", "),
  };
}

const dateTime = new Intl.DateTimeFormat("id-ID", { timeZone: "Asia/Makassar", day: "numeric", month: "short", year: "numeric", hour: "2-digit", minute: "2-digit", hourCycle: "h23" });
const dateOnly = new Intl.DateTimeFormat("id-ID", { timeZone: "Asia/Makassar", day: "numeric", month: "short", year: "numeric" });
const axisMonth = new Intl.DateTimeFormat("id-ID", { timeZone: "Asia/Makassar", month: "short", year: "2-digit" });
const qtyText = new Intl.NumberFormat("id-ID", { maximumFractionDigits: 8 });
/** Full price: "Rp 40 jt" would hide the move between an entry and its exit. */
const price = (value: string | number) => `Rp ${Number(value).toLocaleString("id-ID", { maximumFractionDigits: Number(value) < 100 ? 6 : 0 })}`;
const at = (iso: string | null) => (iso ? `${dateTime.format(new Date(iso))} WITA` : "—");
const period = (window: unknown) => {
  const w = obj(window);
  return w.start && w.end ? `${dateOnly.format(new Date(str(w.start)))} – ${dateOnly.format(new Date(str(w.end)))}` : "—";
};
function held(trade: BacktestTrade): string {
  if (!trade.opened_at || !trade.closed_at) return "—";
  const hours = Math.round((Date.parse(trade.closed_at) - Date.parse(trade.opened_at)) / 3_600_000);
  return hours < 24 ? `${hours} jam` : `${Math.floor(hours / 24)} hari ${hours % 24} jam`;
}

/** A metric as text, or "—" with the reason underneath: never a number the run did not produce. */
function MetricText({ metric, kind, signed }: { metric: Metric | null; kind: "percent" | "money" | "ratio"; signed: boolean }) {
  if (!metric || metric.value === null) return <span title={str(metric?.reason) || undefined}>—<small className="bt-why">{why(metric?.reason)}</small></span>;
  const n = Number(metric.value);
  const text = kind === "percent" ? percent(n, signed) : kind === "money" ? rupiah(n, signed) : n.toLocaleString("id-ID", { maximumFractionDigits: 2 });
  return <span title={metric.reason ?? undefined}>{metric.status === "ESTIMATED" ? "≈ " : ""}{text}</span>;
}
// Returns and PnL carry a sign; drawdown, win rate and fees are sizes, not directions.
const metricText = (row: ResearchItem, key: string, kind: "percent" | "money" | "ratio") =>
  <MetricText metric={metricOf(row, key)} kind={kind} signed={/return|pnl/.test(key)} />;

const href = (id: string) => `/research/backtests?selected=${encodeURIComponent(id)}`;
/** Sort key of a metric: its number, or null (sorts last) when the run has no value for it. */
const metricSort = (key: string) => (row: ResearchItem) => {
  const value = metricOf(row, key)?.value;
  return value == null || value === "" ? null : Number(value);
};

// ---------------------------------------------------------------------------------------------
// List
// ---------------------------------------------------------------------------------------------
export function BacktestsPage({ onNavigate }: { onNavigate: (path: string) => void }) {
  const backtests = useCollection("backtests");
  const rows = [...(backtests.data?.data.items ?? [])].sort((a, b) => str(a.name).localeCompare(str(b.name)));
  const total = backtests.data?.data.total ?? rows.length;
  const open = (event: React.MouseEvent, id: string) => { event.preventDefault(); onNavigate(href(id)); };

  return (
    <Shell title="Hasil Backtest" subtitle="Backtest yang sudah selesai dengan uang virtual. Klik nama strategi untuk melihat setiap trade-nya." onRefresh={backtests.reload} error={backtests.error}>
      <Panel title="Backtest selesai" meta={rows.length < total ? `${rows.length} dari ${total}` : `${rows.length} run`}>
        {rows.length === 0 ? (
          <Empty title={backtests.loading ? "Memuat…" : "Belum ada backtest selesai"} text="Backtest adalah experiment yang sudah selesai dan menyimpan hasilnya." />
        ) : (
          <div className="bt-list">
          <GridTable
            rows={rows}
            pageSize={25}
            rowKey={researchIdentity}
            empty=""
            onRowClick={(row) => onNavigate(href(researchIdentity(row)))}
            columns={[
              {
                label: "Strategi",
                sort: (row) => runOf(row).title,
                cell: (row) => {
                  const run = runOf(row);
                  return (
                    <a className="bt-name" href={href(researchIdentity(row))} onClick={(e) => open(e, researchIdentity(row))}>
                      <strong>{run.title}</strong>
                      <small>{run.codes || str(row.name)}</small>
                    </a>
                  );
                },
              },
              { label: "Pair", cell: (row) => runOf(row).pairs || "—", sort: (row) => runOf(row).pairs || null },
              { label: "Periode", align: "muted", cell: (row) => period(row.window) },
              { label: "Trade", align: "num", cell: (row) => str(obj(row.performance).closed_trades) || "—", sort: (row) => str(obj(row.performance).closed_trades) || null },
              { label: "Return gross", align: "num", cell: (row) => metricText(row, "gross_return", "percent"), sort: metricSort("gross_return") },
              { label: "Return net", align: "num", cell: (row) => metricText(row, "net_return", "percent"), sort: metricSort("net_return") },
              { label: "Max drawdown", align: "num", cell: (row) => metricText(row, "max_drawdown", "percent"), sort: metricSort("max_drawdown") },
              { label: "Win rate", align: "num", cell: (row) => metricText(row, "win_rate", "percent"), sort: metricSort("win_rate") },
            ]}
          />
          </div>
        )}
        <p className="panel-note panel-note--pad">
          Return gross = hasil selisih harga sebelum fee. Return net = setelah fee, bertanda ≈ karena satu jadwal fee (taker) dipakai untuk semua fill;
          kalau jadwal fee belum terverifikasi, net tampil “—” dengan alasannya. Max drawdown diukur dari equity trade yang sudah selesai.
        </p>
      </Panel>
    </Shell>
  );
}

// ---------------------------------------------------------------------------------------------
// Detail
// ---------------------------------------------------------------------------------------------
type DetailState = { item: ResearchItem | null; report: BacktestReport | null; error: string | null; loading: boolean };

export function BacktestDetailPage({ id, onNavigate }: { id: string; onNavigate: (path: string) => void }) {
  const [tick, setTick] = useState(0);
  const [state, setState] = useState<DetailState>({ item: null, report: null, error: null, loading: true });
  useEffect(() => {
    const controller = new AbortController();
    setState((s) => ({ ...s, loading: true, error: null }));
    Promise.all([getResearchDetail("backtests", id, controller.signal), getBacktestReport(id, controller.signal)])
      .then(([item, report]) => setState({ item: item.data, report: report.data, error: null, loading: false }))
      .catch((error: unknown) => {
        if (!controller.signal.aborted) setState({ item: null, report: null, error: error instanceof Error ? error.message : "unknown error", loading: false });
      });
    return () => controller.abort();
  }, [id, tick]);

  const { item, report } = state;
  const run = item ? runOf(item) : null;
  const back = <Button variant="secondary" size="sm" onClick={() => onNavigate("/research/backtests")}><ArrowLeft size={14} /> Semua backtest</Button>;

  if (!item || !report || !run) {
    return (
      <Shell title="Detail backtest" subtitle={id} onRefresh={() => setTick((t) => t + 1)} error={state.error}>
        <div className="bt-back">{back}</div>
        {state.loading && <Notice tone="info" role="status"><p>Memuat hasil backtest…</p></Notice>}
        {!state.loading && !state.error && <Empty title="Hasil tidak tersedia" text="API tidak mengirim hasil untuk backtest ini." />}
      </Shell>
    );
  }

  const manifest = obj(item.manifest);
  const gate = report.pairs.find((p) => p.gate)?.gate ?? null;
  const hasGate = report.trades.some((t) => t.entry_gate) || gate !== null;
  return (
    <Shell title={run.title} subtitle={`${run.codes ? `${run.codes} · ` : ""}${run.pairs} · ${period(report.window ?? item.window)}`} onRefresh={() => setTick((t) => t + 1)} error={state.error}>
      <div className="bt-back">{back}</div>
      <Panel title="Hasil" meta={report.fees.status === "ESTIMATED" ? "≈ net memakai satu jadwal fee untuk semua fill" : "net belum bisa dihitung"}>
        <MetricStrip
          label="Hasil backtest"
          items={[
            { label: "Return gross", value: metricText(item, "gross_return", "percent") },
            { label: "Return net", value: metricText(item, "net_return", "percent") },
            { label: "PnL gross", value: metricText(item, "gross_pnl", "money") },
            { label: "Total fee", value: metricText(item, "fees", "money") },
            { label: "PnL net", value: metricText(item, "net_pnl", "money") },
            { label: "Max drawdown", value: metricText(item, "max_drawdown", "percent") },
            { label: "Win rate", value: metricText(item, "win_rate", "percent") },
            { label: "Profit factor", value: metricText(item, "profit_factor", "ratio") },
            { label: "Trade selesai", value: str(obj(item.performance).closed_trades) || "—" },
          ]}
        />
      </Panel>

      <Panel title="Apa yang dijalankan">
        <div className="bt-facts">
        <Facts
          rows={[
            ["Strategi", <>{run.strategy}{run.strategyIdea && <small className="bt-why">{run.strategyIdea}</small>}</>],
            ["Model gate", run.model
              ? <>{run.model}{gate?.threshold ? ` · entry hanya diambil kalau probabilitas ≥ ${percent(Number(gate.threshold), false)}` : ""}{run.modelIdea && <small className="bt-why">{run.modelIdea}</small>}</>
              : "Tidak ada: setiap sinyal entry strategi langsung dijalankan"],
            ...(gate?.outcomes ? ([["Keputusan model", gateSentence(gate.entry_signals ?? 0, gate.outcomes)]] as [string, ReactNode][]) : []),
            ["Sizing", "Ukuran posisi ditentukan strategi, lalu dibatasi aturan risiko Research"],
            ["Exit & stop loss", "Stop loss (dan take profit, kalau ada) awal dari strategi. Trailing stop ikut naik: 2× ATR di bawah harga tertinggi. Setelah 14 candle tanpa naik 1× ATR, stop pindah ke harga beli (breakeven). Strategi juga bisa memberi sinyal exit. Stop dicek lebih dulu."],
            ["Pair", run.pairs],
            ["Periode", `${period(report.window)} · candle 1 jam`],
            ["Modal virtual", rupiah(Number(str(manifest.capital)))],
            ["Fee", report.fees.status === "ESTIMATED"
              ? `≈ ${percent(Number(report.fees.buy_rate), false)} saat beli, ${percent(Number(report.fees.sell_rate), false)} saat jual (taker)`
              : <>—<small className="bt-why">{why(report.fees.reason)}</small></>],
            ["Experiment", <span className="mono">{id}</span>],
          ]}
        />
        </div>
      </Panel>

      {report.pairs.map((pair) => (
        <PricePanel key={pair.pair} pair={pair} trades={report.trades.filter((t) => t.pair === pair.pair)} hasFees={report.fees.status === "ESTIMATED"} />
      ))}

      <Panel title="Equity" meta={report.equity.basis === "NET_ESTIMATED" ? "≈ net, per hari, hanya trade selesai" : "gross, per hari, hanya trade selesai"}>
        {report.equity.status === "AVAILABLE" && report.equity.points.length > 1 ? (
          <TimeChart
            label="Equity"
            points={report.equity.points.map((p) => ({ t: Date.parse(p.at), v: Number(p.equity) }))}
            readout={(p) => `${dateOnly.format(new Date(p.t))} · equity ${rupiah(p.v)}`}
          />
        ) : (
          <p className="bt-note">Kurva equity tidak tersedia: {why(report.equity.reason)}.</p>
        )}
      </Panel>

      <TradeTable trades={report.trades} hasGate={hasGate}>
        Alasan setiap exit (stop loss, take profit, atau sinyal strategi) tidak tercatat di hasil run ini.
        {report.open_lots.length > 0 && ` Masih terbuka di akhir periode (tidak dihitung sebagai trade selesai): ${report.open_lots.map((lot) => `${qtyText.format(Number(lot.open_qty))} ${coin(lot.pair)} @ ${price(lot.price)}`).join(", ")}.`}
      </TradeTable>
    </Shell>
  );
}

function gateSentence(signals: number, outcomes: Record<string, number>): string {
  const passed = outcomes.PASSED ?? 0;
  const vetoed = outcomes.VETOED ?? 0;
  const other = signals - passed - vetoed;
  return `Strategi memberi ${signals} sinyal entry: model meloloskan ${passed}, menolak ${vetoed}${other > 0 ? `, ${other} belum bisa dinilai (warmup atau model tidak menjawab)` : ""}.`;
}

// ---------------------------------------------------------------------------------------------
// Price with every entry and exit, and the periods the position was long
// ---------------------------------------------------------------------------------------------
type Point = { t: number; v: number; lo?: number; hi?: number };
type Mark = { t: number; v: number; kind: "buy" | "win" | "loss"; title: string };

function PricePanel({ pair, trades, hasFees }: { pair: BacktestReport["pairs"][number]; trades: BacktestTrade[]; hasFees: boolean }) {
  const asset = coin(pair.pair);
  const prices = pair.prices;
  const spans = trades.filter((t) => t.opened_at && t.closed_at).map((t) => [Date.parse(t.opened_at!), Date.parse(t.closed_at!)] as [number, number]);
  const marks: Mark[] = trades.flatMap((t, i) => {
    const result = Number(hasFees && t.net_pnl !== null ? t.net_pnl : t.gross_pnl);
    const basis = hasFees && t.net_pnl !== null ? "net" : "gross";
    return [
      ...(t.opened_at ? [{ t: Date.parse(t.opened_at), v: Number(t.buy_price), kind: "buy" as const, title: `Trade ${i + 1} · entry ${at(t.opened_at)}: buy ${qtyText.format(Number(t.qty))} ${asset} @ ${price(t.buy_price)}${t.entry_gate?.probability ? ` · model ${percent(Number(t.entry_gate.probability), false)}` : ""}` }] : []),
      ...(t.closed_at ? [{ t: Date.parse(t.closed_at), v: Number(t.sell_price), kind: result >= 0 ? ("win" as const) : ("loss" as const), title: `Trade ${i + 1} · exit ${at(t.closed_at)}: sell @ ${price(t.sell_price)}, ${result >= 0 ? "profit" : "loss"} ${basis} ${rupiah(result, true)}` }] : []),
    ];
  });
  const longAt = (t: number) => spans.some(([a, b]) => a <= t && t < b);
  const meta = prices.candles_per_point && prices.candles_per_point > 1 ? `1 titik = ${prices.candles_per_point} candle 1 jam · arahkan kursor ke tanda untuk detail` : "candle 1 jam · arahkan kursor ke tanda untuk detail";
  return (
    <Panel title={`Harga ${asset}/IDR, entry & exit`} meta={meta}>
      {prices.status === "AVAILABLE" && prices.points.length > 1 ? (
        <>
          <TimeChart
            label={`Harga ${asset} dengan ${trades.length} trade`}
            points={prices.points.map((p) => ({ t: Date.parse(p.at), v: Number(p.close), lo: Number(p.low), hi: Number(p.high) }))}
            spans={spans}
            marks={marks}
            readout={(p) => `${at(new Date(p.t).toISOString())} · close ${price(p.v)} · ${longAt(p.t) ? `Long ${asset}` : "Flat (rupiah)"}`}
          />
          <ul className="pg-legend" aria-label="Arti tanda">
            <li><svg width="14" height="14" viewBox="-7 -7 14 14" aria-hidden="true"><path d={SHAPE.buy} className="pg-buy" /></svg> buy (entry)</li>
            <li><svg width="14" height="14" viewBox="-7 -7 14 14" aria-hidden="true"><path d={SHAPE.win} className="pg-sell-up" /></svg> sell, profit</li>
            <li><svg width="14" height="14" viewBox="-7 -7 14 14" aria-hidden="true"><path d={SHAPE.loss} className="pg-sell-down" /></svg> sell, loss</li>
            <li><i className="pg-key pg-key--hold" /> posisi long</li>
            <li><i className="pg-key bt-key--range" /> rentang high–low</li>
          </ul>
        </>
      ) : (
        <p className="bt-note">Grafik harga tidak tersedia: {why(prices.reason)}.</p>
      )}
    </Panel>
  );
}

// Buy = triangle up, profitable sell = triangle down, losing sell = diamond: shape tells them apart without color.
const SHAPE = { buy: "M0,-6 L6,5 L-6,5 Z", win: "M0,6 L6,-5 L-6,-5 Z", loss: "M0,-6 L6,0 L0,6 L-6,0 Z" } as const;
const MARK_CLASS = { buy: "pg-buy", win: "pg-sell-up", loss: "pg-sell-down" } as const;
const H = 240;
const PAD = { l: 76, r: 8, t: 10, b: 22 };

function TimeChart({ points, spans = [], marks = [], label, readout }: {
  points: Point[]; spans?: [number, number][]; marks?: Mark[]; label: string; readout: (p: Point) => string;
}) {
  const [ref, width] = useMeasuredWidth();
  const [hover, setHover] = useState<number | null>(null);
  const W = Math.max(width, 280);
  const t0 = points[0].t;
  const t1 = Math.max(points[points.length - 1].t, t0 + 1);
  const values = [...points.flatMap((p) => [p.lo ?? p.v, p.hi ?? p.v]), ...marks.map((m) => m.v)];
  const span = Math.max(...values) - Math.min(...values) || 1;
  const lo = Math.min(...values) - span * 0.06;
  const hi = Math.max(...values) + span * 0.06;
  const x = (t: number) => PAD.l + ((t - t0) / (t1 - t0)) * (W - PAD.l - PAD.r);
  const y = (v: number) => PAD.t + (1 - (v - lo) / (hi - lo)) * (H - PAD.t - PAD.b);
  const line = points.map((p) => `${x(p.t).toFixed(1)},${y(p.v).toFixed(1)}`).join(" ");
  const band = points.some((p) => p.lo !== undefined)
    ? [...points.map((p) => `${x(p.t).toFixed(1)},${y(p.hi ?? p.v).toFixed(1)}`), ...[...points].reverse().map((p) => `${x(p.t).toFixed(1)},${y(p.lo ?? p.v).toFixed(1)}`)].join(" ")
    : null;
  const ticks = [0, 0.25, 0.5, 0.75, 1].map((f) => t0 + (t1 - t0) * f);
  const shown = hover === null ? null : points[hover];

  function pick(event: React.PointerEvent<SVGSVGElement>) {
    const box = event.currentTarget.getBoundingClientRect();
    const t = t0 + ((((event.clientX - box.left) / box.width) * W - PAD.l) / (W - PAD.l - PAD.r)) * (t1 - t0);
    let best = 0;
    for (let i = 1; i < points.length; i++) if (Math.abs(points[i].t - t) < Math.abs(points[best].t - t)) best = i;
    setHover(best);
  }

  return (
    <div className="bt-chart" ref={ref}>
      <svg width={W} height={H} viewBox={`0 0 ${W} ${H}`} role="img" aria-label={`${label}: dari ${rupiah(points[0].v)} ke ${rupiah(points[points.length - 1].v)}`} onPointerMove={pick} onPointerLeave={() => setHover(null)}>
        {[0, 1, 2, 3].map((i) => {
          const v = lo + ((hi - lo) * i) / 3;
          return (
            <g key={i}>
              <line x1={PAD.l} x2={W - PAD.r} y1={y(v)} y2={y(v)} className="chart-grid" />
              <text x={PAD.l - 6} y={y(v) + 3} textAnchor="end" className="chart-axis">{rupiah(v)}</text>
            </g>
          );
        })}
        {ticks.map((t, i) => (
          <text key={t} x={x(t)} y={H - 6} textAnchor={i === 0 ? "start" : i === ticks.length - 1 ? "end" : "middle"} className="chart-axis">{axisMonth.format(new Date(t))}</text>
        ))}
        {spans.map(([a, b]) => (
          <rect key={`${a}-${b}`} x={x(a)} y={PAD.t} width={Math.max(1, x(b) - x(a))} height={H - PAD.t - PAD.b} className="bt-long" />
        ))}
        {band && <polygon points={band} className="bt-range" />}
        <polyline points={line} className="pg-price" />
        {marks.map((m, i) => (
          <path key={i} d={SHAPE[m.kind]} transform={`translate(${x(m.t).toFixed(1)},${y(m.v).toFixed(1)})`} className={`pg-mark ${MARK_CLASS[m.kind]}`}>
            <title>{m.title}</title>
          </path>
        ))}
        {shown && <line x1={x(shown.t)} x2={x(shown.t)} y1={PAD.t} y2={H - PAD.b} className="chart-cursor" />}
      </svg>
      <p className="bt-readout" aria-live="polite">{shown ? readout(shown) : "Arahkan kursor ke grafik untuk melihat nilainya."}</p>
    </div>
  );
}

// ---------------------------------------------------------------------------------------------
// Every closed trade
// ---------------------------------------------------------------------------------------------
const FIRST_ROWS = 100;

function TradeTable({ trades, hasGate, children }: { trades: BacktestTrade[]; hasGate: boolean; children: ReactNode }) {
  const [all, setAll] = useState(false);
  const rows = trades.map((trade, index) => ({ ...trade, n: index + 1 }));
  const shown = all ? rows : rows.slice(0, FIRST_ROWS);
  const money = (value: string | null, signed = true) => (value === null ? "—" : rupiah(Number(value), signed));
  return (
    <Panel title="Daftar trade" meta={`${trades.length} trade selesai · waktu WITA`}>
      {trades.length === 0 ? (
        <Empty title="Tidak ada trade selesai" text="Strategi tidak pernah membuka lalu menutup posisi di periode ini." />
      ) : (
        <GridTable
          rows={shown}
          rowKey={(row) => String(row.n)}
          empty=""
          columns={[
            { label: "#", align: "num", cell: (row) => row.n },
            { label: "Entry", cell: (row) => <span className="bt-cell">{at(row.opened_at)}<small>{price(row.buy_price)}</small></span> },
            { label: "Exit", cell: (row) => <span className="bt-cell">{at(row.closed_at)}<small>{price(row.sell_price)}</small></span> },
            { label: "Ukuran", align: "num", cell: (row) => <span className="bt-cell">{qtyText.format(Number(row.qty))} {coin(row.pair)}<small>{rupiah(Number(row.qty) * Number(row.buy_price))}</small></span> },
            { label: "Lama hold", align: "num", cell: (row) => held(row) },
            { label: "Return", align: "num", cell: (row) => (row.gross_return === null ? "—" : percent(Number(row.gross_return))) },
            { label: "PnL gross", align: "num", cell: (row) => money(row.gross_pnl) },
            { label: "Fee", align: "num", cell: (row) => money(row.fee, false) },
            { label: "PnL net", align: "num", cell: (row) => <strong className={row.net_pnl === null ? undefined : Number(row.net_pnl) >= 0 ? "is-up" : "is-down"}>{money(row.net_pnl)}</strong> },
            ...(hasGate ? [{ label: "Model", align: "num" as const, cell: (row: (typeof rows)[number]) => (row.entry_gate?.probability ? `lolos ${percent(Number(row.entry_gate.probability), false)}` : "—") }] : []),
          ]}
        />
      )}
      {rows.length > FIRST_ROWS && (
        <div className="bt-more">
          <Button variant="secondary" size="sm" onClick={() => setAll(!all)}>{all ? `Tampilkan ${FIRST_ROWS} pertama` : `Tampilkan semua ${rows.length} trade`}</Button>
        </div>
      )}
      <p className="bt-note">{children}</p>
    </Panel>
  );
}
