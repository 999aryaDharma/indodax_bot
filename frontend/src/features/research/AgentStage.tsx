import { useEffect, useState } from "react";
import { ArrowUp, ArrowDown, BookOpen, Pause, Play, Prohibit, SkipForward } from "@phosphor-icons/react";
import { getResearchCollection, getResearchDetail, researchIdentity, type ResearchItem } from "../../api/research";
import { useMeasuredWidth } from "../../components/charts";
import { Button } from "../../components/Button";
import { Panel } from "../../components/primitives";
import { list, obj, str } from "./Registries";
import { GLOSSARY } from "./glossary";
import "./AgentStage.css";

// ---------------------------------------------------------------------------------------------
// Data: one agent's detail flattened into what the playground draws
// ---------------------------------------------------------------------------------------------
export type Bar = { t: number; close: number; qty: number; cash: number };
type Fill = { t: number; side: "BUY" | "SELL"; qty: number; price: number; fee: number; pnl: number | null; net: number | null; warmup: boolean };
type Gate = { t: number; passed: boolean; probability: number | null; threshold: number | null };
export type Agent = {
  id: string;
  base: Bar | null;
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
  const base = obj(activity.base);
  const position = obj(activity.position);
  const performance = obj(item.performance);
  return {
    id: str(item.agent_id),
    base: base.at ? { t: time(base.at), close: num(base.close), qty: num(base.qty), cash: num(base.cash_delta) } : null,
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
export function useAgents(tick: number) {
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
export const STRATEGY: Record<string, { name: string; idea: string }> = {
  C02: { name: "Trend pullback", idea: "trend following: entry saat pullback (koreksi sebentar) di tengah uptrend, berharap trend berlanjut" },
  C01: { name: "Donchian breakout", idea: "breakout: entry saat harga menembus high N candle terakhir dengan volume cukup; stop loss dari ATR" },
  C03: { name: "Time-series momentum", idea: "momentum: ikut arah harga sendiri, ukuran posisi menyesuaikan volatilitas; kembali ke rupiah kalau momentum hilang" },
  C05: { name: "Range expansion", idea: "breakout setelah kontraksi: entry saat range harga yang sempit tiba-tiba melebar ke atas; stop dari ATR" },
  C06: { name: "Trend strength", idea: "entry saat ADX menunjukkan trend kuat dan arahnya naik (+DI di atas −DI)" },
  C09: { name: "VWAP mean reversion", idea: "entry saat harga jauh di bawah VWAP, trend tidak sedang turun, dan volume mendukung" },
  S02: { name: "Squeeze", idea: "volatility squeeze: entry saat Bollinger Band masuk ke dalam Keltner Channel lalu harga pecah ke atas" },
  C13: { name: "Trend hold", idea: "pegang koin selama rezim harian bull (harga di atas EMA200 dengan tren kuat), pindah ke rupiah saat rezim berubah; stop loss tetap 15% sebagai rem crash" },
  C07: { name: "Mean reversion", idea: "entry saat harga oversold (di bawah Bollinger Band bawah, RSI rendah) ketika market sideways, berharap harga kembali ke rata-ratanya" },
};
export const MODEL: Record<string, { name: string; idea: string }> = {
  M01: { name: "Logistic regression", idea: "model logistic regression menghitung probabilitas harga naik" },
  M02: { name: "XGBoost", idea: "model machine learning XGBoost menghitung probabilitas harga naik" },
  M06: { name: "Anomaly filter", idea: "model anomaly detection mengenali kondisi market yang tidak biasa" },
  D03: { name: "Deep learning", idea: "model deep learning (ResNet-LSTM) membaca pola 400 candle terakhir dan menghitung probabilitas harga naik" },
};

/** shortcut: reads the strategy/model codes from the agent id (the MVP naming); console-made agents fall back to their id. */
export function describe(id: string) {
  const strategy = /-([cs]\d\d)(?:-|$)/i.exec(id)?.[1]?.toUpperCase() ?? null;
  const model = /-([md]\d\d)(?:-|$)/i.exec(id)?.[1]?.toUpperCase() ?? null;
  const s = strategy ? STRATEGY[strategy] : undefined;
  const m = model ? MODEL[model] : undefined;
  const title = s ? `${s.name}${m ? ` + ${m.name}` : ""}` : id;
  const codes = [strategy, model].filter(Boolean).join(" + ");
  return { title, codes, strategy: s, model: m, hasModel: model !== null };
}

export const coin = (pair: string) => pair.split("_")[0]?.toUpperCase() ?? pair;
const idNumber = new Intl.NumberFormat("id-ID", { maximumFractionDigits: 0 });
const idQty = new Intl.NumberFormat("id-ID", { maximumFractionDigits: 8 });
export function rupiah(value: number, signed = false): string {
  const sign = value < 0 ? "−" : signed && value > 0 ? "+" : "";
  const abs = Math.abs(value);
  const text = abs >= 1e9 ? `${(abs / 1e9).toLocaleString("id-ID", { maximumFractionDigits: 2 })} M`
    : abs >= 1e6 ? `${(abs / 1e6).toLocaleString("id-ID", { maximumFractionDigits: 1 })} jt`
    : idNumber.format(abs);
  return `${sign}Rp ${text}`;
}
export const percent = (value: number, signed = true) =>
  `${value < 0 ? "−" : signed && value > 0 ? "+" : ""}${Math.abs(value * 100).toLocaleString("id-ID", { maximumFractionDigits: 2, minimumFractionDigits: 2 })}%`;
const clock = new Intl.DateTimeFormat("id-ID", { timeZone: "Asia/Makassar", weekday: "short", day: "numeric", month: "short", hour: "2-digit", minute: "2-digit", hourCycle: "h23" });
export const when = (t: number) => `${clock.format(new Date(t))} WITA`;
const axisDay = new Intl.DateTimeFormat("id-ID", { timeZone: "Asia/Makassar", day: "numeric", month: "short" });

// ---------------------------------------------------------------------------------------------
// The state of one agent at the replay cursor
// ---------------------------------------------------------------------------------------------
export type Moment = {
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

export function momentOf(agent: Agent, t: number): Moment | null {
  const bar = barAt(agent.bars, t);
  if (!bar) return null;
  const equity = agent.cash0 + bar.cash + bar.qty * bar.close;
  const warmup = agent.started !== null && t < agent.started;
  // Baseline: the last warmup bar, so replayed history never counts (same rule as the Tournament).
  const base = agent.base ?? agent.bars[0];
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

export const PHASE_LABEL: Record<Moment["phase"], string> = {
  WARMUP: "Warmup",
  WAITING: "Flat",
  HOLDING: "Long",
  SOLD: "Baru exit",
};

// ---------------------------------------------------------------------------------------------
// Replay: one cursor over a pair's hourly timeline, shared by every chart on the page
// ---------------------------------------------------------------------------------------------
export function useReplay(length: number) {
  const [cursor, setCursor] = useState<number | null>(null);
  const [playing, setPlaying] = useState(false);
  const last = length - 1;
  const index = cursor === null || cursor > last ? last : cursor;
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
  return {
    index,
    last,
    playing,
    live: index === last,
    toggle: () => { if (!playing && index >= last) setCursor(0); setPlaying(!playing); },
    toLive: () => { setPlaying(false); setCursor(null); },
    seek: (i: number) => { setPlaying(false); setCursor(i); },
    reset: () => { setPlaying(false); setCursor(null); },
  };
}

export function ReplayBar({ replay, now }: { replay: ReturnType<typeof useReplay>; now: number }) {
  return (
    <div className="pg-replay" role="group" aria-label="Putar ulang">
      <Button variant="secondary" size="sm" onClick={replay.toggle}>
        {replay.playing ? <Pause size={15} weight="fill" /> : <Play size={15} weight="fill" />} {replay.playing ? "Jeda" : "Putar ulang 7 hari"}
      </Button>
      <Button variant="secondary" size="sm" disabled={replay.live} onClick={replay.toLive}>
        <SkipForward size={15} /> Sekarang
      </Button>
      <label className="pg-scrub">
        <span className="visually-hidden">Geser waktu</span>
        <input type="range" min={0} max={Math.max(replay.last, 0)} value={replay.index} onChange={(e) => replay.seek(Number(e.target.value))} />
      </label>
      <span className="pg-clock" aria-live="off">{now ? when(now) : "—"}{replay.live ? <em> · terbaru</em> : null}</span>
    </div>
  );
}

/** The pair's clock: all its agents read the same feed, so the longest bar list is the timeline. */
export const timelineOf = (crew: Agent[]): Bar[] => crew.reduce<Bar[]>((best, a) => (a.bars.length > best.length ? a.bars : best), []);

// ---------------------------------------------------------------------------------------------
// Stage: the pair's price with one lane per agent on the same time axis
// ---------------------------------------------------------------------------------------------
const PRICE_H = 210;
const LANE_H = 34;
const PAD_T = 12;
const PAD_B = 22;

export function Stage({ crew, timeline, index, focus, onFocus, onScrub }: {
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
    <Panel title={`Chart ${asset}/IDR dan posisi tiap agent`} meta="timeframe 1 jam · klik chart untuk lompat ke jam itu">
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
                  {vetoes.map((g, gi) => (
                    <circle key={gi} cx={x(g.t)} cy={LANE_H / 2} r={4} className="pg-veto"><title>{`${when(g.t)}: model menolak beli (peluang ${pct(g.probability)}, butuh ${pct(g.threshold)})`}</title></circle>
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
        <li><svg width="14" height="14" viewBox="-7 -7 14 14" aria-hidden="true"><path d="M0,-6 L6,5 L-6,5 Z" className="pg-buy" /></svg> buy (entry)</li>
        <li><svg width="14" height="14" viewBox="-7 -7 14 14" aria-hidden="true"><path d="M0,6 L6,-5 L-6,-5 Z" className="pg-sell-up" /></svg> sell, profit</li>
        <li><svg width="14" height="14" viewBox="-7 -7 14 14" aria-hidden="true"><path d="M0,6 L6,-5 L-6,-5 Z" className="pg-sell-down" /></svg> sell, loss</li>
        <li><i className="pg-key pg-key--hold" /> posisi long</li>
        <li><svg width="14" height="14" viewBox="-7 -7 14 14" aria-hidden="true"><circle r="4" className="pg-veto" /></svg> entry di-veto model</li>
        <li><i className="pg-key pg-key--warmup" /> warmup (tidak dihitung)</li>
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
    ? `${when(fill.t)}: buy ${idQty.format(fill.qty)} ${asset} @ ${rupiah(fill.price)} (fee ${rupiah(fill.fee)})`
    : `${when(fill.t)}: sell ${idQty.format(fill.qty)} ${asset} @ ${rupiah(fill.price)}, net PnL ${fill.net == null ? "—" : rupiah(fill.net, true)}`;
  return (
    <path d={path} transform={`translate(${cx.toFixed(1)},${cy.toFixed(1)})`} className={`pg-mark ${tone} ${fill.warmup ? "is-warmup" : ""}`}>
      <title>{fill.warmup ? `${text} — warmup, tidak dihitung` : text}</title>
    </path>
  );
}

// ---------------------------------------------------------------------------------------------
// Story: the focused agent in sentences
// ---------------------------------------------------------------------------------------------
export function Story({ agent, now, live }: { agent: Agent; now: number; live: boolean }) {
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
        ? `Buy (entry) ${idQty.format(f.qty)} ${asset} @ ${rupiah(f.price)}. Fee ${rupiah(f.fee)}.`
        : `Sell (exit) ${idQty.format(f.qty)} ${asset} @ ${rupiah(f.price)}. Gross PnL ${rupiah(f.pnl ?? 0, true)}; net PnL setelah fee buy dan sell ${f.net == null ? "—" : rupiah(f.net, true)}.`,
    })),
    ...agent.gates.filter((g) => g.t <= now).map((g): Line => ({
      t: g.t,
      warmup: agent.started !== null && g.t < agent.started,
      icon: g.passed ? <ArrowUp size={14} className="pg-muted" /> : <Prohibit size={14} className="pg-muted" />,
      text: g.passed
        ? `Sinyal entry dari strategi. Probabilitas naik dari model ${pct(g.probability)}, di atas threshold ${pct(g.threshold)}: lolos.`
        : `Sinyal entry dari strategi, tapi probabilitas naik dari model hanya ${pct(g.probability)}, di bawah threshold ${pct(g.threshold)}: veto, entry batal.`,
    })),
  ].sort((a, b) => b.t - a.t).slice(0, 6);

  return (
    <Panel title={d.title} meta={d.codes ? `${d.codes} · ${agent.id}` : agent.id}>
      <div className="pg-story">
        <p className="pg-idea">
          {d.strategy ? <>Strategi: {d.strategy.idea}.</> : <>Agent ini menjalankan candidate-nya sendiri.</>}
          {d.model ? <> Filter: sebelum entry, {d.model.idea}; kalau di bawah threshold, entry di-veto.</> : null}
          {" "}Modal virtual {rupiah(agent.cash0)} per agent, spot long-only (tidak bisa short).
        </p>

        {m && (
          <div className={`pg-now pg-now--${m.phase.toLowerCase()}`}>
            <strong>{live ? "Sekarang" : `Pada ${when(now)}`}: {PHASE_LABEL[m.phase].toLowerCase()}</strong>
            <p>{nowSentence(agent, m, asset, live)}</p>
            <dl>
              <div><dt>Equity</dt><dd>{rupiah(m.equity)}</dd></div>
              <div><dt>Return sejak start</dt><dd>{m.change == null ? "masih warmup" : percent(m.change)}</dd></div>
              <div><dt>Closed trades</dt><dd>{agent.closedTrades}</dd></div>
            </dl>
          </div>
        )}

        <h3>Log keputusan, terbaru di atas</h3>
        {lines.length === 0 ? (
          <p className="pg-muted">Belum ada keputusan sampai jam ini. Agent menunggu sinyal entry dari strateginya.</p>
        ) : (
          <ol className="pg-events">
            {lines.map((line, i) => (
              <li key={i} className={line.warmup ? "is-warmup" : ""}>
                <span className="pg-event-icon">{line.icon}</span>
                <div>
                  <time>{when(line.t)}{line.warmup ? " · warmup, tidak dihitung" : ""}</time>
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
  if (m.phase === "WARMUP") return "Warmup: agent diputar di data historis supaya indikator dan modelnya siap. Keputusan di masa ini tidak dihitung sebagai bukti.";
  if (m.phase === "HOLDING" && m.entry) {
    const move = m.close / m.entry.price - 1;
    const stop = live && agent.stopLoss !== null ? ` Stop loss di ${rupiah(agent.stopLoss)}: kalau tersentuh, posisi otomatis ditutup untuk membatasi loss.` : "";
    return `Long ${asset}, entry di ${rupiah(m.entry.price)}; harga sekarang ${rupiah(m.close)} (unrealized ${percent(move)}). PnL baru realized saat exit.${stop}`;
  }
  if (m.phase === "HOLDING") return `Long ${asset}, menunggu sinyal exit.`;
  if (m.phase === "SOLD" && m.lastSell) return `Baru exit dari ${asset} di ${rupiah(m.lastSell.price)}; sekarang flat (pegang rupiah).`;
  return `Flat (pegang rupiah), menunggu sinyal entry ${asset} dari strategi.`;
}

// ---------------------------------------------------------------------------------------------
// Glossary
// ---------------------------------------------------------------------------------------------
const PLAYGROUND_TERMS = ["Cohort", "Long", "Flat", "Entry", "Exit", "Equity", "Return", "Net", "Unrealized", "Drawdown", "Closed trade", "Fee", "Stop loss", "Pullback", "Mean reversion", "Model gate", "Probability & threshold", "Warmup"];

export function Glossary({ onNavigate }: { onNavigate?: (path: string) => void }) {
  const terms = PLAYGROUND_TERMS.map((name) => GLOSSARY.find((entry) => entry.term === name)).filter((e): e is (typeof GLOSSARY)[number] => e !== undefined);
  return (
    <Panel
      title="Istilah di halaman ini"
      actions={onNavigate && <Button variant="secondary" size="sm" onClick={() => onNavigate("/research/glossary")}><BookOpen size={15} /> Kamus Istilah lengkap ({GLOSSARY.length})</Button>}
    >
      <dl className="pg-glossary">
        {terms.map((entry) => (
          <div key={entry.term}><dt>{entry.term}</dt><dd>{entry.text}</dd></div>
        ))}
      </dl>
    </Panel>
  );
}
