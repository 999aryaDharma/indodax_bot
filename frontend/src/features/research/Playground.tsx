import { useEffect, useMemo, useState } from "react";
import { ArrowUp, ArrowDown, Pause, Play, Prohibit, SkipForward } from "@phosphor-icons/react";
import { getResearchCollection, getResearchDetail, researchIdentity, type ResearchItem } from "../../api/research";
import { useMeasuredWidth } from "../../components/charts";
import { Button } from "../../components/Button";
import { Panel, Segmented } from "../../components/primitives";
import { Empty, Shell, list, obj, str } from "./Registries";
import "./Playground.css";

// ---------------------------------------------------------------------------------------------
// Data: one agent's detail flattened into what the playground draws
// ---------------------------------------------------------------------------------------------
type Bar = { t: number; close: number; qty: number; cash: number };
type Fill = { t: number; side: "BUY" | "SELL"; qty: number; price: number; fee: number; pnl: number | null; net: number | null; warmup: boolean };
type Gate = { t: number; passed: boolean; probability: number | null; threshold: number | null };
type Agent = {
  id: string;
  pair: string;
  cash0: number;
  started: number | null;
  bars: Bar[];
  fills: Fill[];
  gates: Gate[];
  stopLoss: number | null;
  takeProfit: number | null;
  forwardReturn: number | null;
  closedTrades: number;
};

const num = (value: unknown): number => Number(str(value));
const time = (value: unknown): number => Date.parse(str(value));

function toAgent(item: ResearchItem): Agent | null {
  const activity = obj(item.activity);
  const bars = list(activity.bars).map(obj).map((b) => ({ t: time(b.at), close: num(b.close), qty: num(b.qty), cash: num(b.cash_delta) }));
  const pair = str(activity.pair);
  if (!pair || bars.length === 0) return null;
  const started = activity.first_event_at ? time(activity.first_event_at) : null;
  const position = obj(activity.position);
  const performance = obj(item.performance);
  return {
    id: str(item.agent_id),
    pair,
    cash0: num(item.initial_cash),
    started,
    bars,
    fills: withNet(list(activity.fills).map(obj).map((f) => ({
      t: time(f.at),
      side: f.side === "SELL" ? "SELL" : "BUY",
      qty: num(f.qty),
      price: num(f.price),
      fee: num(f.fee),
      pnl: f.gross_pnl == null ? null : num(f.gross_pnl),
      net: null,
      warmup: f.phase === "WARMUP",
    }))),
    gates: list(activity.gate_decisions).map(obj).map((g) => ({
      t: time(g.decision_ts),
      passed: g.passed === true,
      probability: g.probability == null ? null : Number(g.probability),
      threshold: g.threshold == null ? null : Number(g.threshold),
    })),
    stopLoss: position.stop_loss == null ? null : num(position.stop_loss),
    takeProfit: position.take_profit == null ? null : num(position.take_profit),
    forwardReturn: performance.net_return == null || performance.net_return === "" ? null : num(performance.net_return),
    closedTrades: performance.closed_trades_count == null ? 0 : Number(performance.closed_trades_count),
  };
}

/** A sale's result after both fees: its own and the buys that opened the position. */
function withNet(fills: Fill[]): Fill[] {
  let buyFees = 0;
  return [...fills].sort((a, b) => a.t - b.t).map((f) => {
    if (f.side === "BUY") { buyFees += f.fee; return f; }
    const net = f.pnl == null ? null : f.pnl - f.fee - buyFees;
    buyFees = 0;
    return { ...f, net };
  });
}

/** Every RUNNING agent with its detail (price, wallet per bar, fills, gate calls). */
function useAgents(tick: number) {
  const [state, setState] = useState<{ agents: Agent[]; error: string | null; loading: boolean }>({ agents: [], error: null, loading: true });
  useEffect(() => {
    const controller = new AbortController();
    setState((s) => ({ ...s, loading: true }));
    (async () => {
      const page = await getResearchCollection("agents", null, controller.signal);
      const running = (page.data?.items ?? []).filter((item) => item.status === "RUNNING");
      const details = await Promise.all(running.map((item) => getResearchDetail("agents", researchIdentity(item), controller.signal)));
      const agents = details.map((d) => (d.data ? toAgent(d.data) : null)).filter((a): a is Agent => a !== null);
      setState({ agents, error: null, loading: false });
    })().catch((error: unknown) => {
      if (!controller.signal.aborted) setState({ agents: [], error: error instanceof Error ? error.message : "unknown error", loading: false });
    });
    return () => controller.abort();
  }, [tick]);
  return state;
}

// ---------------------------------------------------------------------------------------------
// Plain language: names, money, time
// ---------------------------------------------------------------------------------------------
const STRATEGY: Record<string, { name: string; idea: string }> = {
  C02: { name: "Ikut tren", idea: "membeli saat harga turun sebentar di tengah tren naik, berharap tren naik berlanjut" },
  C07: { name: "Pantul balik", idea: "membeli saat harga jatuh terlalu dalam ketika pasar sedang datar, berharap harga memantul naik" },
};
const MODEL: Record<string, { name: string; idea: string }> = {
  M01: { name: "model statistik", idea: "model statistik sederhana menghitung peluang harga naik" },
  M02: { name: "model pohon keputusan", idea: "model machine learning (XGBoost) menghitung peluang harga naik" },
  M06: { name: "model penjaga anomali", idea: "model yang mengenali kondisi pasar yang tidak biasa" },
  D03: { name: "model deep learning", idea: "jaringan saraf membaca pola 400 jam terakhir dan menghitung peluang harga naik" },
};

/** shortcut: reads the strategy/model codes from the agent id (the MVP naming); console-made agents fall back to their id. */
function describe(id: string) {
  const strategy = /-(c\d\d)(?:-|$)/i.exec(id)?.[1]?.toUpperCase() ?? null;
  const model = /-([md]\d\d)(?:-|$)/i.exec(id)?.[1]?.toUpperCase() ?? null;
  const s = strategy ? STRATEGY[strategy] : undefined;
  const m = model ? MODEL[model] : undefined;
  const title = s ? `${s.name}${m ? ` + ${m.name}` : ""}` : id;
  const codes = [strategy, model].filter(Boolean).join(" + ");
  return { title, codes, strategy: s, model: m, hasModel: model !== null };
}

const coin = (pair: string) => pair.split("_")[0]?.toUpperCase() ?? pair;
const idNumber = new Intl.NumberFormat("id-ID", { maximumFractionDigits: 0 });
const idQty = new Intl.NumberFormat("id-ID", { maximumFractionDigits: 8 });
function rupiah(value: number, signed = false): string {
  const sign = value < 0 ? "−" : signed && value > 0 ? "+" : "";
  const abs = Math.abs(value);
  const text = abs >= 1e9 ? `${(abs / 1e9).toLocaleString("id-ID", { maximumFractionDigits: 2 })} M`
    : abs >= 1e6 ? `${(abs / 1e6).toLocaleString("id-ID", { maximumFractionDigits: 1 })} jt`
    : idNumber.format(abs);
  return `${sign}Rp ${text}`;
}
const percent = (value: number, signed = true) =>
  `${value < 0 ? "−" : signed && value > 0 ? "+" : ""}${Math.abs(value * 100).toLocaleString("id-ID", { maximumFractionDigits: 2, minimumFractionDigits: 2 })}%`;
const clock = new Intl.DateTimeFormat("id-ID", { timeZone: "Asia/Makassar", weekday: "short", day: "numeric", month: "short", hour: "2-digit", minute: "2-digit", hourCycle: "h23" });
const when = (t: number) => `${clock.format(new Date(t))} WITA`;
const axisDay = new Intl.DateTimeFormat("id-ID", { timeZone: "Asia/Makassar", day: "numeric", month: "short" });

// ---------------------------------------------------------------------------------------------
// The state of one agent at the replay cursor
// ---------------------------------------------------------------------------------------------
type Moment = {
  phase: "WARMUP" | "WAITING" | "HOLDING" | "SOLD";
  equity: number;
  change: number | null; // wallet change since the agent's forward start (or the window start), as a fraction
  entry: Fill | null;
  lastSell: Fill | null;
  close: number;
};

function barAt(bars: Bar[], t: number): Bar | null {
  let found: Bar | null = null;
  for (const bar of bars) {
    if (bar.t > t) break;
    found = bar;
  }
  return found;
}

function momentOf(agent: Agent, t: number): Moment | null {
  const bar = barAt(agent.bars, t);
  if (!bar) return null;
  const equity = agent.cash0 + bar.cash + bar.qty * bar.close;
  const warmup = agent.started !== null && t < agent.started;
  // Baseline: the last warmup bar, so replayed history never counts (same rule as the Tournament).
  const base = agent.bars.filter((b) => agent.started === null || b.t < agent.started).at(-1) ?? agent.bars[0];
  const baseEquity = agent.cash0 + base.cash + base.qty * base.close;
  const past = agent.fills.filter((f) => f.t <= t).sort((a, b) => a.t - b.t);
  const entry = bar.qty > 0 ? [...past].reverse().find((f) => f.side === "BUY") ?? null : null;
  const lastSell = [...past].reverse().find((f) => f.side === "SELL") ?? null;
  const justSold = lastSell !== null && bar.qty === 0 && t - lastSell.t <= 3 * 3600_000;
  return {
    phase: warmup ? "WARMUP" : bar.qty > 0 ? "HOLDING" : justSold ? "SOLD" : "WAITING",
    equity,
    change: warmup ? null : equity / baseEquity - 1,
    entry,
    lastSell,
    close: bar.close,
  };
}

const PHASE_LABEL: Record<Moment["phase"], string> = {
  WARMUP: "Pemanasan",
  WAITING: "Menunggu peluang",
  HOLDING: "Memegang koin",
  SOLD: "Baru menjual",
};

// ---------------------------------------------------------------------------------------------
// Page
// ---------------------------------------------------------------------------------------------
export function PlaygroundPage() {
  const [tick, setTick] = useState(0);
  const { agents, error, loading } = useAgents(tick);
  const pairs = useMemo(() => [...new Set(agents.map((a) => a.pair))].sort(), [agents]);
  const [pair, setPair] = useState<string | null>(null);
  const activePair = pair && pairs.includes(pair) ? pair : (pairs[0] ?? null);
  const crew = useMemo(() => agents.filter((a) => a.pair === activePair).sort((a, b) => a.id.localeCompare(b.id)), [agents, activePair]);
  // The pair's clock: all its agents read the same feed, so the longest bar list is the timeline.
  const timeline = useMemo(() => crew.reduce<Bar[]>((best, a) => (a.bars.length > best.length ? a.bars : best), []), [crew]);
  const [cursor, setCursor] = useState<number | null>(null);
  const [playing, setPlaying] = useState(false);
  const [focusId, setFocusId] = useState<string | null>(null);
  const last = timeline.length - 1;
  const index = cursor === null || cursor > last ? last : cursor;
  const focus = crew.find((a) => a.id === focusId) ?? crew[0] ?? null;

  useEffect(() => {
    if (!playing) return;
    const timer = window.setInterval(() => {
      setCursor((current) => {
        const next = (current === null || current >= last ? 0 : current) + 1;
        if (next >= last) setPlaying(false);
        return Math.min(next, last);
      });
    }, 140);
    return () => window.clearInterval(timer);
  }, [playing, last]);

  const now = timeline[index]?.t ?? 0;
  const live = index === last;

  return (
    <Shell
      title="Playground"
      subtitle="Lihat para agent shadow berlatih dengan uang virtual di harga pasar sungguhan. Tidak ada uang asli yang dipakai di sini."
      onRefresh={() => setTick((n) => n + 1)}
      error={error}
    >
      {loading && agents.length === 0 ? (
        <Panel><div className="panel-body"><p>Memuat agent…</p></div></Panel>
      ) : crew.length === 0 || !focus ? (
        <Panel><Empty title="Belum ada agent yang berjalan" text="Agent muncul di sini setelah dijalankan dari halaman Candidates." /></Panel>
      ) : (
        <>
          <div className="pg-toolbar">
            <Segmented
              label="Pilih pasar"
              value={activePair ?? ""}
              options={pairs.map((p) => ({ value: p, label: `${coin(p)}/IDR · ${agents.filter((a) => a.pair === p).length} agent` }))}
              onChange={(p) => { setPair(p); setCursor(null); setPlaying(false); setFocusId(null); }}
            />
            <div className="pg-replay" role="group" aria-label="Putar ulang">
              <Button variant="secondary" size="sm" onClick={() => { if (!playing && index >= last) setCursor(0); setPlaying(!playing); }}>
                {playing ? <Pause size={15} weight="fill" /> : <Play size={15} weight="fill" />} {playing ? "Jeda" : "Putar ulang 7 hari"}
              </Button>
              <Button variant="secondary" size="sm" disabled={live} onClick={() => { setPlaying(false); setCursor(null); }}>
                <SkipForward size={15} /> Sekarang
              </Button>
              <label className="pg-scrub">
                <span className="visually-hidden">Geser waktu</span>
                <input type="range" min={0} max={Math.max(last, 0)} value={index} onChange={(e) => { setPlaying(false); setCursor(Number(e.target.value)); }} />
              </label>
              <span className="pg-clock" aria-live="off">{now ? when(now) : "—"}{live ? <em> · terbaru</em> : null}</span>
            </div>
          </div>

          <Stage crew={crew} timeline={timeline} index={index} focus={focus} onFocus={setFocusId} onScrub={(i) => { setPlaying(false); setCursor(i); }} />

          <div className="pg-lower">
            <Story agent={focus} now={now} live={live} />
            <Race crew={crew} now={now} focus={focus.id} onFocus={setFocusId} />
          </div>
          <Glossary />
        </>
      )}
    </Shell>
  );
}

// ---------------------------------------------------------------------------------------------
// Stage: the pair's price with one lane per agent on the same time axis
// ---------------------------------------------------------------------------------------------
const PRICE_H = 210;
const LANE_H = 34;
const PAD_T = 12;
const PAD_B = 22;

function Stage({ crew, timeline, index, focus, onFocus, onScrub }: {
  crew: Agent[]; timeline: Bar[]; index: number; focus: Agent; onFocus: (id: string) => void; onScrub: (i: number) => void;
}) {
  const [ref, width] = useMeasuredWidth();
  const [hover, setHover] = useState<number | null>(null);
  const W = Math.max(width, 280);
  const t0 = timeline[0]?.t ?? 0;
  const t1 = timeline.at(-1)?.t ?? t0 + 1;
  const GUTTER = 78; // price labels sit left of the plot so the line never runs under them
  const x = (t: number) => ((t - t0) / Math.max(t1 - t0, 1)) * (W - GUTTER - 6) + GUTTER;
  const closes = timeline.map((b) => b.close);
  const lo = Math.min(...closes, focus.stopLoss ?? Infinity);
  const hi = Math.max(...closes);
  const span = hi - lo || hi * 0.01 || 1;
  const y = (v: number) => PAD_T + (1 - (v - (lo - span * 0.08)) / (span * 1.16)) * (PRICE_H - PAD_T - PAD_B);
  const line = timeline.map((b) => `${x(b.t).toFixed(1)},${y(b.close).toFixed(1)}`).join(" ");
  const cursorX = x(timeline[index]?.t ?? t0);
  const ticks = [0, 0.25, 0.5, 0.75, 1].map((f) => t0 + (t1 - t0) * f);
  const focusFills = focus.fills.filter((f) => f.t >= t0 && f.t <= (timeline[index]?.t ?? t1));
  const shown = hover ?? index;
  const asset = coin(focus.pair);

  function pick(event: React.MouseEvent<SVGSVGElement>) {
    const box = event.currentTarget.getBoundingClientRect();
    const t = t0 + ((((event.clientX - box.left) / box.width) * W - GUTTER) / (W - GUTTER - 6)) * (t1 - t0);
    let best = 0;
    for (let i = 1; i < timeline.length; i++) if (Math.abs(timeline[i].t - t) < Math.abs(timeline[best].t - t)) best = i;
    return best;
  }

  return (
    <Panel title={`Harga ${asset}/IDR dan apa yang dilakukan tiap agent`} meta="1 titik = 1 jam · klik grafik untuk lompat ke jam itu">
      <div className="pg-stage">
        <div className="pg-row pg-row--price">
          <div className="pg-label">
            <strong>Harga {asset}</strong>
            <span>{rupiah(timeline[shown]?.close ?? 0)}</span>
            <span className="pg-muted">{when(timeline[shown]?.t ?? t0)}</span>
          </div>
          <div className="pg-plot" ref={ref}>
            <svg width={W} height={PRICE_H} viewBox={`0 0 ${W} ${PRICE_H}`} role="img"
              aria-label={`Harga ${asset} dari ${rupiah(closes[0] ?? 0)} ke ${rupiah(closes.at(-1) ?? 0)} dalam ${timeline.length} jam`}
              onPointerMove={(e) => setHover(pick(e))} onPointerLeave={() => setHover(null)} onClick={(e) => onScrub(pick(e))}>
              {[0, 1, 2, 3].map((i) => {
                const v = lo + (span * i) / 3;
                return (
                  <g key={i}>
                    <line x1={GUTTER} x2={W} y1={y(v)} y2={y(v)} className="chart-grid" />
                    <text x={GUTTER - 6} y={y(v) + 3} textAnchor="end" className="chart-axis">{rupiah(v)}</text>
                  </g>
                );
              })}
              {ticks.map((t, i) => (
                <text key={t} x={x(t)} y={PRICE_H - 6} textAnchor={i === 0 ? "start" : i === ticks.length - 1 ? "end" : "middle"} className="chart-axis">{axisDay.format(new Date(t))}</text>
              ))}
              <polyline points={line} className="pg-price" />
              {focus.stopLoss !== null && index === timeline.length - 1 && (
                <g>
                  <line x1={GUTTER} x2={W} y1={y(focus.stopLoss)} y2={y(focus.stopLoss)} className="pg-stop" />
                  <text x={W - 4} y={y(focus.stopLoss) - 4} textAnchor="end" className="pg-stop-label">stop loss {rupiah(focus.stopLoss)}</text>
                </g>
              )}
              {focusFills.map((f) => (
                <TradeMark key={`${f.t}-${f.side}`} fill={f} cx={x(f.t)} cy={y(f.price)} asset={asset} big />
              ))}
              <line x1={cursorX} x2={cursorX} y1={0} y2={PRICE_H - PAD_B} className="pg-cursor" />
              {hover !== null && <line x1={x(timeline[hover].t)} x2={x(timeline[hover].t)} y1={0} y2={PRICE_H - PAD_B} className="chart-cursor" />}
            </svg>
          </div>
        </div>

        {crew.map((agent) => {
          const d = describe(agent.id);
          const m = momentOf(agent, timeline[index]?.t ?? t1);
          const held = segments(agent, t0);
          const vetoes = agent.gates.filter((g) => !g.passed && g.t >= t0 && g.t <= (timeline[index]?.t ?? t1));
          const isFocus = agent.id === focus.id;
          return (
            <div key={agent.id} className={`pg-row ${isFocus ? "is-focus" : ""}`}>
              <button type="button" className="pg-label pg-label--agent" onClick={() => onFocus(agent.id)} aria-pressed={isFocus}>
                <strong>{d.title}</strong>
                <span className="pg-muted">{d.codes || agent.id}</span>
              </button>
              <div className="pg-plot">
                <svg width={W} height={LANE_H} viewBox={`0 0 ${W} ${LANE_H}`} role="img" aria-label={`${d.title}: ${m ? PHASE_LABEL[m.phase] : "belum ada data"}`} onClick={(e) => { onFocus(agent.id); onScrub(pick(e)); }}>
                  <line x1={GUTTER} x2={W} y1={LANE_H / 2} y2={LANE_H / 2} className="chart-grid" />
                  {agent.started !== null && agent.started > t0 && (
                    <rect x={GUTTER} y={4} width={Math.max(0, x(Math.min(agent.started, t1)) - GUTTER)} height={LANE_H - 8} rx={4} className="pg-warmup"><title>Pemanasan: replay histori, tidak dihitung</title></rect>
                  )}
                  {held.map(([a, b]) => (
                    <rect key={a} x={x(a)} y={9} width={Math.max(3, x(b) - x(a))} height={LANE_H - 18} rx={4} className="pg-hold"><title>Memegang {coin(agent.pair)}</title></rect>
                  ))}
                  {vetoes.map((g) => (
                    <circle key={g.t} cx={x(g.t)} cy={LANE_H / 2} r={4} className="pg-veto"><title>{`${when(g.t)}: model menolak beli (peluang ${pct(g.probability)}, butuh ${pct(g.threshold)})`}</title></circle>
                  ))}
                  {agent.fills.filter((f) => f.t >= t0 && f.t <= (timeline[index]?.t ?? t1)).map((f) => (
                    <TradeMark key={`${f.t}-${f.side}`} fill={f} cx={x(f.t)} cy={LANE_H / 2} asset={coin(agent.pair)} />
                  ))}
                  <line x1={cursorX} x2={cursorX} y1={0} y2={LANE_H} className="pg-cursor" />
                </svg>
              </div>
              <div className={`pg-state pg-state--${m?.phase.toLowerCase() ?? "none"}`}>
                <span>{m ? PHASE_LABEL[m.phase] : "Belum mulai"}</span>
                {m?.change != null && <strong className={m.change > 0 ? "is-up" : m.change < 0 ? "is-down" : ""}>{percent(m.change)}</strong>}
              </div>
            </div>
          );
        })}
      </div>
      <ul className="pg-legend" aria-label="Arti tanda">
        <li><svg width="14" height="14" viewBox="-7 -7 14 14" aria-hidden="true"><path d="M0,-6 L6,5 L-6,5 Z" className="pg-buy" /></svg> beli</li>
        <li><svg width="14" height="14" viewBox="-7 -7 14 14" aria-hidden="true"><path d="M0,6 L6,-5 L-6,-5 Z" className="pg-sell-up" /></svg> jual untung</li>
        <li><svg width="14" height="14" viewBox="-7 -7 14 14" aria-hidden="true"><path d="M0,6 L6,-5 L-6,-5 Z" className="pg-sell-down" /></svg> jual rugi</li>
        <li><i className="pg-key pg-key--hold" /> sedang memegang koin</li>
        <li><svg width="14" height="14" viewBox="-7 -7 14 14" aria-hidden="true"><circle r="4" className="pg-veto" /></svg> model menolak beli</li>
        <li><i className="pg-key pg-key--warmup" /> pemanasan (tidak dihitung)</li>
      </ul>
    </Panel>
  );
}

const pct = (value: number | null) => (value == null ? "—" : `${Math.round(value * 100)}%`);

/** Spans where the agent held coin, from its wallet per bar (complete even past the fill list). */
function segments(agent: Agent, t0: number): [number, number][] {
  const spans: [number, number][] = [];
  let open: number | null = null;
  for (const bar of agent.bars) {
    if (bar.t < t0) continue;
    if (bar.qty > 0 && open === null) open = bar.t;
    if (bar.qty === 0 && open !== null) { spans.push([open, bar.t]); open = null; }
  }
  if (open !== null) spans.push([open, agent.bars.at(-1)?.t ?? open]);
  return spans;
}

function TradeMark({ fill, cx, cy, asset, big }: { fill: Fill; cx: number; cy: number; asset: string; big?: boolean }) {
  const s = big ? 7 : 6;
  const buy = fill.side === "BUY";
  const path = buy ? `M0,${-s} L${s},${s * 0.8} L${-s},${s * 0.8} Z` : `M0,${s} L${s},${-s * 0.8} L${-s},${-s * 0.8} Z`;
  const tone = buy ? "pg-buy" : (fill.net ?? 0) >= 0 ? "pg-sell-up" : "pg-sell-down";
  const text = buy
    ? `${when(fill.t)}: membeli ${idQty.format(fill.qty)} ${asset} di ${rupiah(fill.price)} (biaya ${rupiah(fill.fee)})`
    : `${when(fill.t)}: menjual ${idQty.format(fill.qty)} ${asset} di ${rupiah(fill.price)}, hasil bersih ${fill.net == null ? "—" : rupiah(fill.net, true)} setelah biaya`;
  return (
    <path d={path} transform={`translate(${cx.toFixed(1)},${cy.toFixed(1)})`} className={`pg-mark ${tone} ${fill.warmup ? "is-warmup" : ""}`}>
      <title>{fill.warmup ? `${text} — pemanasan, tidak dihitung` : text}</title>
    </path>
  );
}

// ---------------------------------------------------------------------------------------------
// Story: the focused agent in sentences
// ---------------------------------------------------------------------------------------------
function Story({ agent, now, live }: { agent: Agent; now: number; live: boolean }) {
  const d = describe(agent.id);
  const m = momentOf(agent, now);
  const asset = coin(agent.pair);
  type Line = { t: number; icon: React.ReactNode; text: string; warmup: boolean };
  const lines: Line[] = [
    ...agent.fills.filter((f) => f.t <= now).map((f): Line => ({
      t: f.t,
      warmup: f.warmup,
      icon: f.side === "BUY" ? <ArrowUp size={14} weight="bold" className="pg-buy-ink" /> : <ArrowDown size={14} weight="bold" className={(f.net ?? 0) >= 0 ? "pg-up-ink" : "pg-down-ink"} />,
      text: f.side === "BUY"
        ? `Membeli ${idQty.format(f.qty)} ${asset} di ${rupiah(f.price)}. Biaya transaksi ${rupiah(f.fee)}.`
        : `Menjual ${idQty.format(f.qty)} ${asset} di ${rupiah(f.price)}. Selisih harga ${rupiah(f.pnl ?? 0, true)}; setelah biaya beli dan jual hasilnya ${f.net == null ? "—" : rupiah(f.net, true)}.`,
    })),
    ...agent.gates.filter((g) => g.t <= now).map((g): Line => ({
      t: g.t,
      warmup: agent.started !== null && g.t < agent.started,
      icon: g.passed ? <ArrowUp size={14} className="pg-muted" /> : <Prohibit size={14} className="pg-muted" />,
      text: g.passed
        ? `Strategi melihat peluang beli. Model memberi peluang naik ${pct(g.probability)} (minimal ${pct(g.threshold)}), jadi boleh beli.`
        : `Strategi ingin beli, tapi model hanya memberi peluang naik ${pct(g.probability)} (butuh ${pct(g.threshold)}). Beli dibatalkan.`,
    })),
  ].sort((a, b) => b.t - a.t).slice(0, 12);

  return (
    <Panel title={d.title} meta={d.codes ? `${d.codes} · ${agent.id}` : agent.id}>
      <div className="pg-story">
        <p className="pg-idea">
          {d.strategy ? <>Cara mainnya: {d.strategy.idea}.</> : <>Agent ini menjalankan candidate-nya sendiri.</>}
          {d.model ? <> Sebelum membeli, {d.model.idea}; kalau peluangnya di bawah batas, beli dibatalkan.</> : null}
          {" "}Setiap agent memegang dompet virtual {rupiah(agent.cash0)} sendiri dan hanya bisa membeli lalu menjual (tidak bisa short).
        </p>

        {m && (
          <div className={`pg-now pg-now--${m.phase.toLowerCase()}`}>
            <strong>{live ? "Sekarang" : `Pada ${when(now)}`}: {PHASE_LABEL[m.phase].toLowerCase()}</strong>
            <p>{nowSentence(agent, m, asset, live)}</p>
            <dl>
              <div><dt>Nilai dompet</dt><dd>{rupiah(m.equity)}</dd></div>
              <div><dt>Perubahan sejak mulai</dt><dd>{m.change == null ? "masih pemanasan" : percent(m.change)}</dd></div>
              <div><dt>Trade selesai (resmi)</dt><dd>{agent.closedTrades}</dd></div>
            </dl>
          </div>
        )}

        <h3>Yang terjadi, terbaru di atas</h3>
        {lines.length === 0 ? (
          <p className="pg-muted">Belum ada keputusan sampai jam ini. Agent menunggu sinyal dari strateginya.</p>
        ) : (
          <ol className="pg-events">
            {lines.map((line) => (
              <li key={`${line.t}-${line.text}`} className={line.warmup ? "is-warmup" : ""}>
                <span className="pg-event-icon">{line.icon}</span>
                <div>
                  <time>{when(line.t)}{line.warmup ? " · pemanasan, tidak dihitung" : ""}</time>
                  <p>{line.text}</p>
                </div>
              </li>
            ))}
          </ol>
        )}
      </div>
    </Panel>
  );
}

function nowSentence(agent: Agent, m: Moment, asset: string, live: boolean): string {
  if (m.phase === "WARMUP") return "Agent sedang dilatih dengan data jam-jam sebelumnya. Keputusan di masa ini tidak dihitung sebagai bukti.";
  if (m.phase === "HOLDING" && m.entry) {
    const move = m.close / m.entry.price - 1;
    const stop = live && agent.stopLoss !== null ? ` Kalau harga turun ke ${rupiah(agent.stopLoss)} (stop loss), agent otomatis menjual untuk membatasi rugi.` : "";
    return `Agent membeli ${asset} di ${rupiah(m.entry.price)}; harga sekarang ${rupiah(m.close)} (${percent(move)}). Untung atau rugi baru nyata saat dijual.${stop}`;
  }
  if (m.phase === "HOLDING") return `Agent sedang memegang ${asset} dan menunggu saat yang tepat untuk menjual.`;
  if (m.phase === "SOLD" && m.lastSell) return `Agent baru saja menjual ${asset} di ${rupiah(m.lastSell.price)} dan kembali memegang rupiah.`;
  return `Agent memegang rupiah dan menunggu strateginya memberi sinyal beli ${asset}.`;
}

// ---------------------------------------------------------------------------------------------
// Race: every agent's wallet change at the cursor
// ---------------------------------------------------------------------------------------------
function Race({ crew, now, focus, onFocus }: { crew: Agent[]; now: number; focus: string; onFocus: (id: string) => void }) {
  // Order is fixed by the latest result, so bars grow and shrink in place while the replay runs.
  const order = [...crew].sort((a, b) => (b.forwardReturn ?? -Infinity) - (a.forwardReturn ?? -Infinity));
  const rows = order.map((agent) => ({ agent, m: momentOf(agent, now) }));
  const extent = Math.max(0.005, ...rows.map((r) => Math.abs(r.m?.change ?? 0)));
  return (
    <Panel title="Adu dompet" meta="perubahan nilai dompet sejak agent mulai, pemanasan tidak dihitung">
      <ol className="pg-race">
        {rows.map(({ agent, m }) => {
          const change = m?.change ?? null;
          const share = change == null ? 0 : (Math.abs(change) / extent) * 50;
          return (
            <li key={agent.id} className={agent.id === focus ? "is-focus" : ""}>
              <button type="button" onClick={() => onFocus(agent.id)} aria-pressed={agent.id === focus}>
                <span className="pg-race-name">{describe(agent.id).title}<small>{describe(agent.id).codes}</small></span>
                <span className="pg-race-track" aria-hidden="true">
                  <span className="pg-race-zero" />
                  {change != null && (
                    <span className={`pg-race-bar ${change >= 0 ? "is-up" : "is-down"}`}
                      style={change >= 0 ? { left: "50%", width: `${share}%` } : { right: "50%", width: `${share}%` }} />
                  )}
                </span>
                <span className={`pg-race-value ${change != null && change > 0 ? "is-up" : change != null && change < 0 ? "is-down" : ""}`}>
                  {change == null ? "pemanasan" : percent(change)}
                </span>
              </button>
            </li>
          );
        })}
      </ol>
      <p className="pg-note">Peringkat bukan bukti agent bagus. Untuk dipercaya memakai uang asli, satu agent butuh minimal 90 hari dan 100 trade selesai.</p>
    </Panel>
  );
}

// ---------------------------------------------------------------------------------------------
// Glossary
// ---------------------------------------------------------------------------------------------
const TERMS: [string, string][] = [
  ["Agent", "Robot trading yang menjalankan satu rencana (candidate) dengan dompet virtualnya sendiri."],
  ["Candidate", "Rencana trading yang sudah dibekukan: strategi, pengaturan, dan model (kalau ada). Diubah sedikit saja berarti candidate baru."],
  ["Shadow / uang virtual", "Agent membaca harga pasar sungguhan, tapi pembelian dan penjualannya hanya simulasi. Tidak ada order ke Indodax."],
  ["Strategi", "Aturan kapan membeli dan menjual, misalnya dari tren harga atau indikator teknikal (TA)."],
  ["Model / gate", "Program machine learning yang memeriksa setiap rencana beli. Model hanya bisa membatalkan beli, tidak pernah menambah beli atau memaksa jual."],
  ["Peluang dan batas", "Model memberi angka peluang harga naik (0–100%). Kalau di bawah batas (misalnya 40%), beli dibatalkan."],
  ["Pemanasan (warmup)", "Saat agent baru dipasang, ia diputar ulang di data lama supaya indikatornya siap. Hasil masa ini tidak dihitung."],
  ["Forward", "Keputusan yang diambil setelah agent berjalan, di harga yang belum ia lihat sebelumnya. Hanya ini yang dihitung sebagai bukti."],
  ["Stop loss", "Harga batas bawah: kalau tersentuh, agent menjual untuk membatasi rugi."],
  ["Take profit", "Harga target: kalau tercapai, agent menjual untuk mengambil untung."],
  ["Biaya (fee)", "Potongan Indodax setiap transaksi: sekitar 0,21% saat beli dan 0,42% saat jual. Karena itu harga harus naik cukup jauh dulu agar untung."],
  ["Selisih harga (gross)", "Untung atau rugi dari beda harga beli dan jual, sebelum dikurangi biaya."],
  ["Trade selesai", "Satu kali beli lalu jual. Posisi yang masih dipegang belum dihitung."],
  ["Drawdown", "Penurunan terdalam nilai dompet dari titik tertingginya. Makin kecil makin aman."],
  ["Win rate", "Persentase trade selesai yang untung."],
  ["Cohort", "Kelompok agent yang dibandingkan dengan adil: pair, modal, dan biaya sama."],
];

function Glossary() {
  return (
    <Panel title="Kamus istilah">
      <dl className="pg-glossary">
        {TERMS.map(([term, meaning]) => (
          <div key={term}><dt>{term}</dt><dd>{meaning}</dd></div>
        ))}
      </dl>
    </Panel>
  );
}
