import { Table } from "@cloudflare/kumo";
import { BookOpen } from "@phosphor-icons/react";
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { getResearchArenas, type ArenasData, type ExperimentBoard, type MetricValueData, type ShadowCohort, type ShadowEntry } from "../../api/research";
import { Button } from "../../components/Button";
import { useMeasuredWidth } from "../../components/charts";
import { Notice } from "../../components/Notice";
import { Panel, Segmented, TabStrip } from "../../components/primitives";
import { formatIdr, formatPct } from "../production/format";
import {
  Glossary, PHASE_LABEL, ReplayBar, Stage, Story, coin, describe, momentOf, percent, timelineOf, useAgents, useReplay,
  type Agent, type Bar,
} from "./AgentStage";
import "./TournamentArena.css";

type ArenaTab = "shadow" | "experiment";
const UNAVAILABLE = "UNAVAILABLE";
const words = (code: string) => code.replaceAll("_", " ");
const dayLabel = new Intl.DateTimeFormat("id-ID", { timeZone: "Asia/Makassar", day: "numeric", month: "short" });
const tickLabel = new Intl.DateTimeFormat("id-ID", { timeZone: "Asia/Makassar", day: "numeric", month: "short", hour: "2-digit", minute: "2-digit", hourCycle: "h23" });

function metric(value: MetricValueData | null | undefined): { ratio: number | null; reason: string | null } {
  if (!value || value.value === null || value.validity !== "VALID") return { ratio: null, reason: value?.reason ? words(value.reason) : null };
  return { ratio: Number(value.value), reason: null };
}

/** The kind of contest a cohort is, in words (the MVP cohorts are named cohort-<kind>-<pair>). */
const KINDS: [RegExp, string, string][] = [
  [/^cohort-mvp-/, "TA only", "Strategi technical analysis tanpa model"],
  [/^cohort-ml-/, "TA + ML", "Strategi technical analysis dengan filter model machine learning"],
  [/^cohort-dl-/, "TA + DL", "Strategi technical analysis dengan filter model deep learning"],
  [/^cohort-c13-/, "Trend hold · C13", "Pegang koin selama rezim harian bull, rupiah saat tidak (riset swing 2026-12): jarang trading, menghindari crash"],
  [/^cohort-ta-/, "TA only · batch 2", "Strategi technical analysis lain (C01, C03, C05, C06, C09, S02): 2 terbaik per pair dari backtest 2024–2025"],
  [/^cohort-console-/, "Dari konsol", "Agent yang dipasang dari halaman Candidates"],
];
function kindOf(cohortId: string): { label: string; hint: string; order: number } {
  const index = KINDS.findIndex(([pattern]) => pattern.test(cohortId));
  return index < 0 ? { label: cohortId, hint: "Kelompok lain", order: KINDS.length } : { label: KINDS[index][1], hint: KINDS[index][2], order: index };
}

// ---------------------------------------------------------------------------------------------
// Standings: one table per pair, cohorts as group rows (rank is within the cohort: fair)
// ---------------------------------------------------------------------------------------------
function Standings({ cohorts, agents, now, focus, onFocus, onOpenCohort, onOpenAgent }: {
  cohorts: ShadowCohort[]; agents: Map<string, Agent>; now: number; focus: string | null;
  onFocus: (id: string) => void; onOpenCohort: (id: string) => void; onOpenAgent?: (id: string) => void;
}) {
  const ordered = [...cohorts].sort((a, b) => kindOf(a.cohort_id).order - kindOf(b.cohort_id).order || a.cohort_id.localeCompare(b.cohort_id));
  const extent = Math.max(0.005, ...cohorts.flatMap((c) => c.entries.map((e) => Math.abs(metric(e.net_return).ratio ?? 0))));
  return (
    <div className="table-scroll">
      <Table className="lb-table">
        <Table.Header>
          <Table.Row>
            <Table.Head>#</Table.Head><Table.Head>Agent</Table.Head><Table.Head className="numeric">Net return</Table.Head>
            <Table.Head className="numeric">Max drawdown</Table.Head><Table.Head className="numeric">Closed trades</Table.Head><Table.Head>Posisi</Table.Head>
          </Table.Row>
        </Table.Header>
        <Table.Body>
          {ordered.map((cohort) => {
            const kind = kindOf(cohort.cohort_id);
            const starts = cohort.agent_ids.map((id) => agents.get(id)?.started).filter((t): t is number => typeof t === "number");
            const since = starts.length ? `mulai ${dayLabel.format(new Date(Math.min(...starts)))}` : null;
            return (
              <CohortRows key={cohort.cohort_id} cohort={cohort} kind={kind} since={since} extent={extent} agents={agents} now={now} focus={focus} onFocus={onFocus} onOpenCohort={onOpenCohort} onOpenAgent={onOpenAgent} />
            );
          })}
        </Table.Body>
      </Table>
    </div>
  );
}

function CohortRows({ cohort, kind, since, extent, agents, now, focus, onFocus, onOpenCohort, onOpenAgent }: {
  cohort: ShadowCohort; kind: ReturnType<typeof kindOf>; since: string | null; extent: number; agents: Map<string, Agent>; now: number;
  focus: string | null; onFocus: (id: string) => void; onOpenCohort: (id: string) => void; onOpenAgent?: (id: string) => void;
}) {
  return (
    <>
      <Table.Row className="lb-group" data-cohort={cohort.cohort_id}>
        <Table.Cell colSpan={6}>
          <div className="lb-group-line">
            <strong title={kind.hint}>{kind.label}</strong>
            <span className="muted">{[`${cohort.agent_ids.length} agent`, since, `modal awal ${formatIdr(cohort.initial_virtual_cash ?? null)}/agent`].filter(Boolean).join(" · ")}</span>
            <Button variant="ghost" size="sm" className="link-button" onClick={() => onOpenCohort(cohort.cohort_id)}>Detail {cohort.cohort_id}</Button>
          </div>
        </Table.Cell>
      </Table.Row>
      {cohort.status !== "AVAILABLE" ? (
        <Table.Row className="lb-note"><Table.Cell colSpan={6}>Leaderboard cohort ini tidak bisa dibaca: data agent-nya gagal dibaca. Tidak ada angka yang ditebak.</Table.Cell></Table.Row>
      ) : cohort.entries.length === 0 ? (
        <Table.Row className="lb-note"><Table.Cell colSpan={6}>Belum ada agent yang diperingkat.</Table.Cell></Table.Row>
      ) : (
        cohort.entries.map((row) => <AgentRow key={row.agent_id} row={row} extent={extent} agent={agents.get(row.agent_id)} now={now} focused={row.agent_id === focus} onFocus={onFocus} onOpenAgent={onOpenAgent} />)
      )}
      {/* One line per reason, not one per agent: a fresh cohort would otherwise fill the page with "not ranked". */}
      {[...new Set(cohort.excluded_entries.map((row) => row.reason))].map((reason) => [reason, cohort.excluded_entries.filter((row) => row.reason === reason)] as const).map(([reason, rows]) => (
        <Table.Row key={reason} className="lb-note">
          <Table.Cell colSpan={6}>
            {rows.length} agent belum diperingkat · {words(reason)}: {rows.map((row, i) => <span key={row.agent_id}>{i ? ", " : ""}<code>{row.agent_id}</code></span>)}
          </Table.Cell>
        </Table.Row>
      ))}
    </>
  );
}

function AgentRow({ row, extent, agent, now, focused, onFocus, onOpenAgent }: {
  row: ShadowEntry; extent: number; agent: Agent | undefined; now: number; focused: boolean; onFocus: (id: string) => void; onOpenAgent?: (id: string) => void;
}) {
  const net = metric(row.net_return);
  const drawdown = metric(row.max_drawdown);
  const d = describe(row.agent_id);
  const m = agent ? momentOf(agent, now) : null;
  const share = net.ratio === null ? 0 : (Math.abs(net.ratio) / extent) * 50;
  return (
    <Table.Row data-agent={row.agent_id} className={`lb-row ${focused ? "is-focus" : ""}`} onClick={() => onFocus(row.agent_id)}>
      <Table.Head className="lb-rank">{row.rank}</Table.Head>
      <Table.Cell>
        <button type="button" className="lb-name" aria-pressed={focused} onClick={(e) => { e.stopPropagation(); onFocus(row.agent_id); }}>
          <strong>{d.title}</strong><small>{d.codes ? `${d.codes} · ` : ""}{row.agent_id}</small>
        </button>
      </Table.Cell>
      <Table.Cell className="numeric">
        {net.ratio === null ? (
          <span className="lb-missing">{UNAVAILABLE}{net.reason && <small> · {net.reason}</small>}</span>
        ) : (
          <span className="lb-return">
            <span className="lb-track" aria-hidden="true"><span className="lb-zero" /><span className={`lb-bar ${net.ratio >= 0 ? "is-up" : "is-down"}`} style={{ transform: `scaleX(${(share / 50).toFixed(4)})` }} /></span>
            <b className={net.ratio > 0 ? "is-up" : net.ratio < 0 ? "is-down" : ""}>{percent(net.ratio)}</b>
          </span>
        )}
      </Table.Cell>
      <Table.Cell className="numeric">{drawdown.ratio === null ? <span className="lb-missing">{UNAVAILABLE}{drawdown.reason && <small> · {drawdown.reason}</small>}</span> : percent(-drawdown.ratio, false)}</Table.Cell>
      <Table.Cell className="numeric">{row.closed_trades_count}<small className="muted"> · {row.forward_days} hari forward</small></Table.Cell>
      <Table.Cell>
        <span className={`lb-state lb-state--${m?.phase.toLowerCase() ?? "none"}`}>{m ? PHASE_LABEL[m.phase] : "—"}</span>
        {onOpenAgent && <Button variant="ghost" size="sm" className="link-button lb-open" onClick={(e) => { e.stopPropagation(); onOpenAgent(row.agent_id); }}>Detail</Button>}
      </Table.Cell>
    </Table.Row>
  );
}

// ---------------------------------------------------------------------------------------------
// Race: every agent's wallet change since its own start, on the pair's clock
// ---------------------------------------------------------------------------------------------
const RACE_H = 260;
const GUTTER = 56;
const PAD_T = 14;
const PAD_B = 24;

function RaceChart({ crew, timeline: full, index: fullIndex, focus, onFocus, onScrub: scrub }: {
  crew: Agent[]; timeline: Bar[]; index: number; focus: Agent; onFocus: (id: string) => void; onScrub: (i: number) => void;
}) {
  // The race starts a few hours before the first agent does, so young agents fill the width.
  const firstStart = Math.min(...crew.map((a) => a.started ?? full[0]?.t ?? 0));
  const from = Math.max(0, full.findIndex((bar) => bar.t >= firstStart) - 6);
  const timeline = useMemo(() => full.slice(from), [full, from]);
  const index = Math.max(0, fullIndex - from);
  const onScrub = (i: number) => scrub(i + from);
  const [ref, width] = useMeasuredWidth();
  const [hover, setHover] = useState<number | null>(null);
  const W = Math.max(width, 280);
  const t0 = timeline[0]?.t ?? 0;
  const t1 = timeline.at(-1)?.t ?? t0 + 1;
  const series = useMemo(() => crew.map((agent) => ({
    agent,
    points: timeline.map((bar) => (agent.started !== null && bar.t < agent.started ? null : momentOf(agent, bar.t)?.change ?? null)),
  })), [crew, timeline]);
  const values = series.flatMap((s) => s.points.filter((v): v is number => v !== null));
  const lo = Math.min(0, ...values);
  const hi = Math.max(0, ...values);
  const span = Math.max(hi - lo, 0.004);
  const x = (t: number) => GUTTER + ((t - t0) / Math.max(t1 - t0, 1)) * (W - GUTTER - 120);
  const y = (v: number) => PAD_T + (1 - (v - (lo - span * 0.08)) / (span * 1.16)) * (RACE_H - PAD_T - PAD_B);
  const path = (points: (number | null)[]) => {
    let d = "";
    let pen = false;
    points.forEach((v, i) => {
      if (v === null) { pen = false; return; }
      d += `${pen ? "L" : "M"}${x(timeline[i].t).toFixed(1)},${y(v).toFixed(1)}`;
      pen = true;
    });
    return d;
  };
  const shown = hover ?? index;
  const at = timeline[shown]?.t ?? t1;
  const standing = series
    .map((s) => ({ agent: s.agent, value: s.points[shown] ?? null }))
    .filter((s): s is { agent: Agent; value: number } => s.value !== null)
    .sort((a, b) => b.value - a.value);
  const mine = standing.findIndex((s) => s.agent.id === focus.id);
  const focusSeries = series.find((s) => s.agent.id === focus.id);
  let lastIndex = -1;
  if (focusSeries) for (let i = Math.min(index, focusSeries.points.length - 1); i >= 0; i--) if (focusSeries.points[i] !== null) { lastIndex = i; break; }
  const hourly = t1 - t0 < 3 * 86_400_000;
  const ticks = (W < 520 ? [0, 1] : hourly ? [0, 0.5, 1] : [0, 0.25, 0.5, 0.75, 1]).map((f) => t0 + (t1 - t0) * f);

  function locate(event: React.MouseEvent<SVGSVGElement>) {
    const box = event.currentTarget.getBoundingClientRect();
    const px = ((event.clientX - box.left) / box.width) * W;
    const t = t0 + ((px - GUTTER) / (W - GUTTER - 120)) * (t1 - t0);
    let best = 0;
    for (let i = 1; i < timeline.length; i++) if (Math.abs(timeline[i].t - t) < Math.abs(timeline[best].t - t)) best = i;
    return { i: best, py: ((event.clientY - box.top) / box.height) * RACE_H };
  }
  function pick(event: React.MouseEvent<SVGSVGElement>) {
    const { i, py } = locate(event);
    // A click picks the line nearest the pointer at that hour, and moves the replay there.
    const nearest = series
      .filter((s) => s.points[i] != null)
      .sort((a, b) => Math.abs(y(a.points[i]!) - py) - Math.abs(y(b.points[i]!) - py))[0];
    if (nearest) onFocus(nearest.agent.id);
    onScrub(i);
  }

  return (
    <div className="race-chart" ref={ref}>
      <svg width={W} height={RACE_H} viewBox={`0 0 ${W} ${RACE_H}`} role="img"
        aria-label={`Equity curve ${crew.length} agent, return sejak masing-masing start; ${focus.id} ${standing[mine] ? percent(standing[mine].value) : "belum start"}`}
        onPointerMove={(e) => setHover(locate(e).i)} onPointerLeave={() => setHover(null)} onClick={pick}>
        {[0, 1, 2, 3].map((k) => {
          const v = lo - span * 0.04 + (span * 1.08 * k) / 3;
          return (
            <g key={k}>
              <line x1={GUTTER} x2={W - 120} y1={y(v)} y2={y(v)} className="chart-grid" />
              <text x={GUTTER - 6} y={y(v) + 3} textAnchor="end" className="chart-axis">{percent(v)}</text>
            </g>
          );
        })}
        <line x1={GUTTER} x2={W - 120} y1={y(0)} y2={y(0)} className="race-zero" />
        <text x={W - 116} y={y(0) + 3} className="chart-axis">0% = modal awal</text>
        {ticks.map((t, k) => (
          <text key={t} x={x(t)} y={RACE_H - 6} textAnchor={k === 0 ? "start" : k === ticks.length - 1 ? "end" : "middle"} className="chart-axis">{(hourly ? tickLabel : dayLabel).format(new Date(t))}</text>
        ))}
        {series.filter((s) => s.agent.id !== focus.id).map((s) => <path key={s.agent.id} d={path(s.points.slice(0, index + 1))} className="race-line" />)}
        {focusSeries && <path d={path(focusSeries.points.slice(0, index + 1))} className="race-line race-line--focus" />}
        {focusSeries && lastIndex >= 0 && (
          <g>
            <circle cx={x(timeline[lastIndex].t)} cy={y(focusSeries.points[lastIndex]!)} r={4} className="race-dot" />
            <text x={x(timeline[lastIndex].t) + 8} y={y(focusSeries.points[lastIndex]!) + 4} className="race-label">{percent(focusSeries.points[lastIndex]!)}</text>
          </g>
        )}
        <line x1={x(timeline[index]?.t ?? t1)} x2={x(timeline[index]?.t ?? t1)} y1={PAD_T} y2={RACE_H - PAD_B} className="pg-cursor" />
        {hover !== null && <line x1={x(timeline[hover].t)} x2={x(timeline[hover].t)} y1={PAD_T} y2={RACE_H - PAD_B} className="chart-cursor" />}
      </svg>
      <dl className="race-readout" aria-live="off">
        <div><dt>Jam</dt><dd>{dayLabel.format(new Date(at))} {new Intl.DateTimeFormat("id-ID", { timeZone: "Asia/Makassar", hour: "2-digit", minute: "2-digit", hourCycle: "h23" }).format(new Date(at))} WITA</dd></div>
        <div><dt>{describe(focus.id).title}</dt><dd>{mine >= 0 ? `${percent(standing[mine].value)} · #${mine + 1} dari ${standing.length} di pair ini` : "belum start"}</dd></div>
        <div><dt>Leader saat itu</dt><dd>{standing[0] ? `${describe(standing[0].agent.id).title} ${percent(standing[0].value)}` : "—"}</dd></div>
      </dl>
    </div>
  );
}

// ---------------------------------------------------------------------------------------------
// Experiments arena (history): unchanged ranking, one pair at a time
// ---------------------------------------------------------------------------------------------
function ExperimentBoardView({ board }: { board: ExperimentBoard }) {
  return (
    <section className="arena-pair" data-pair={board.pair} aria-label={`Backtest ${coin(board.pair)}/IDR`}>
      <header><h2>Backtest {coin(board.pair)}/IDR</h2><span className="muted">dataset {board.dataset_ref?.id ?? "unknown"}@{board.dataset_ref?.version ?? "?"} · data dan pair sama</span></header>
      <div className="table-scroll">
          <Table className="read-table">
            <Table.Header>
              <Table.Row>
                <Table.Head>#</Table.Head><Table.Head>Experiment</Table.Head><Table.Head className="numeric">Gross return</Table.Head>
                <Table.Head className="numeric">Net return</Table.Head><Table.Head className="numeric">Gross PnL</Table.Head><Table.Head className="numeric">Closed trades</Table.Head>
                <Table.Head className="numeric">Win rate</Table.Head>
              </Table.Row>
            </Table.Header>
            <Table.Body>
              {board.entries.map((entry) => (
                <Table.Row key={entry.experiment_id} data-experiment={entry.experiment_id}>
                  <Table.Head>{entry.rank}</Table.Head>
                  <Table.Cell>{entry.name ?? entry.experiment_id}<small className="muted"> · {entry.experiment_id}</small></Table.Cell>
                  <Table.Cell className="numeric">{formatPct(entry.return_pct)}</Table.Cell>
                  <Table.Cell className="numeric">{entry.net_return_pct == null ? UNAVAILABLE : formatPct(entry.net_return_pct)}</Table.Cell>
                  <Table.Cell className="numeric">{formatIdr(entry.realized_pnl)}</Table.Cell>
                  <Table.Cell className="numeric">{entry.closed_trades}{entry.open_remnants > 0 && <small className="muted"> · {entry.open_remnants} open</small>}</Table.Cell>
                  <Table.Cell className="numeric">{entry.win_rate === null ? UNAVAILABLE : formatPct(String(Number(entry.win_rate) * 100)).replace(/^\+/, "")}</Table.Cell>
                </Table.Row>
              ))}
            </Table.Body>
          </Table>
      </div>
    </section>
  );
}

// ---------------------------------------------------------------------------------------------
// Page
// ---------------------------------------------------------------------------------------------
/** Per-pair tournament: standings, a race over time, and what each agent did. Rank is evidence, never promotion. */
export function TournamentArena({ onOpenCohort, onOpenRegistry, onOpenAgent, onNavigate }: {
  onOpenCohort: (id: string) => void; onOpenRegistry: () => void; onOpenAgent?: (id: string) => void; onNavigate?: (path: string) => void;
}) {
  const [tab, setTab] = useState<ArenaTab>("shadow");
  const [data, setData] = useState<ArenasData | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);
  const [tick, setTick] = useState(0);
  const generation = useRef(0);
  const { agents } = useAgents(tick);

  const load = useCallback(async (signal?: AbortSignal) => {
    const current = ++generation.current;
    setLoading(true); setError(null);
    try {
      const result = await getResearchArenas(signal);
      if (signal?.aborted || current !== generation.current) return;
      setData(result);
    } catch (caught) {
      if (signal?.aborted || current !== generation.current) return;
      setError(caught instanceof Error ? caught.message : "Unexpected API error.");
    } finally {
      if (current === generation.current) setLoading(false);
    }
  }, []);

  useEffect(() => {
    const controller = new AbortController();
    void load(controller.signal);
    return () => controller.abort();
  }, [load]);

  const shadow = data?.shadow;
  const experiment = data?.experiment;
  const shadowPairs = shadow?.status === "AVAILABLE" ? shadow.pairs : [];
  const boardPairs = experiment?.status === "AVAILABLE" ? [...new Set(experiment.boards.map((b) => b.pair))] : [];
  const [pair, setPair] = useState<string | null>(null);
  const pairs = tab === "shadow" ? shadowPairs.map((g) => g.pair) : boardPairs;
  const activePair = pair && pairs.includes(pair) ? pair : (pairs[0] ?? null);

  return (
    <main className="workspace research-workspace">
      <header className="page-heading">
        <div>
          <h1>Tournament</h1>
          <p>Leaderboard per pair. Live shadow: agent trading di harga market sungguhan dengan modal virtual (paper trading). Backtest: experiment di data historis yang sama.</p>
        </div>
        <div className="heading-actions">
          <Button variant="secondary" size="sm" onClick={onOpenRegistry}>Daftar cohort</Button>
          <Button variant="secondary" size="sm" onClick={() => { void load(); setTick((n) => n + 1); }} disabled={loading}>Refresh</Button>
        </div>
      </header>
      <TabStrip label="Arena tournament" value={tab} options={[{ value: "shadow", label: "Live shadow" }, { value: "experiment", label: "Backtest" }]} onChange={(next) => setTab(next as ArenaTab)} />
      {loading && !data && <Notice tone="info" role="status">Memuat tournament…</Notice>}
      {error && (
        <Notice tone="critical" role="alert">
          <strong>Tournament tidak bisa dimuat</strong>
          <p>{error}</p>
          <Button variant="secondary" onClick={() => void load()}>Coba lagi</Button>
        </Notice>
      )}
      {data && pairs.length > 0 && (
        <div className="lb-pairs">
          <Segmented
            label="Pilih pasar"
            value={activePair ?? ""}
            options={pairs.map((p) => ({
              value: p,
              label: tab === "shadow"
                ? `${coin(p)}/IDR · ${shadowPairs.find((g) => g.pair === p)?.cohorts.reduce((n, c) => n + c.agent_ids.length, 0) ?? 0} agent`
                : `${coin(p)}/IDR`,
            }))}
            onChange={setPair}
          />
        </div>
      )}
      {data && tab === "shadow" && shadow && (shadow.status !== "AVAILABLE" ? <Unavailable reason={shadow.reason} /> : (
        <>
          {shadow.pairs.length === 0 && shadow.unpaired.length === 0 && <p className="muted">Belum ada cohort.</p>}
          {shadow.pairs.filter((g) => g.pair === activePair).map((group) => (
            <PairArena key={group.pair} pair={group.pair} cohorts={group.cohorts} allAgents={agents} onOpenCohort={onOpenCohort} onOpenAgent={onOpenAgent} onNavigate={onNavigate} />
          ))}
          {shadow.unpaired.length > 0 && (
            <section className="arena-pair" aria-label="Cohorts without a pair">
              <header><h2>Kelompok tanpa pair</h2></header>
              <ul className="arena-excluded">
                {shadow.unpaired.map((cohort) => <li key={cohort.cohort_id}><code>{cohort.cohort_id}</code> · {cohort.agent_count} agent · {cohort.reason}</li>)}
              </ul>
            </section>
          )}
        </>
      ))}
      {data && tab === "experiment" && experiment && (experiment.status !== "AVAILABLE" ? <Unavailable reason={experiment.reason} /> : (
        <>
          <Notice tone="info" role="note">{experiment.notice} <strong>{words(experiment.fee_status)}</strong></Notice>
          {experiment.boards.length === 0 && <p className="muted">Belum ada experiment satu-pair yang hasilnya bisa dibaca.</p>}
          {experiment.boards.filter((b) => b.pair === activePair).map((board) => <ExperimentBoardView key={`${board.pair}-${board.dataset_ref?.sha256}`} board={board} />)}
          {experiment.excluded.length > 0 && (
            <ul className="arena-excluded" aria-label="Excluded experiments">
              {experiment.excluded.map((row) => <li key={row.experiment_id}><code>{row.experiment_id}</code> tidak diperingkat · {words(row.reason)}</li>)}
            </ul>
          )}
        </>
      ))}
      <footer className="workspace-foot">Ranking bukan kelulusan. Untuk uang asli, satu candidate butuh 90 hari forward, 100 closed trades, dan operasi bersih, lalu lewat Promotions dan release yang kamu tinjau.</footer>
    </main>
  );
}

function Unavailable({ reason }: { reason: string | undefined }) {
  return <p className="resource-reason" role="status">{reason ? words(reason) : "Sumber data tidak memberi angka resmi."}</p>;
}

function PairArena({ pair, cohorts, allAgents, onOpenCohort, onOpenAgent, onNavigate }: {
  pair: string; cohorts: ShadowCohort[]; allAgents: Agent[]; onOpenCohort: (id: string) => void; onOpenAgent?: (id: string) => void; onNavigate?: (path: string) => void;
}) {
  const ids = useMemo(() => new Set(cohorts.flatMap((c) => c.agent_ids)), [cohorts]);
  const crew = useMemo(() => allAgents.filter((a) => a.pair === pair && ids.has(a.id)), [allAgents, pair, ids]);
  const byId = useMemo(() => new Map(crew.map((a) => [a.id, a])), [crew]);
  const timeline = useMemo(() => timelineOf(crew), [crew]);
  const replay = useReplay(timeline.length);
  const leader = cohorts.flatMap((c) => c.entries).sort((a, b) => (metric(b.net_return).ratio ?? -Infinity) - (metric(a.net_return).ratio ?? -Infinity))[0];
  const [focusId, setFocusId] = useState<string | null>(null);
  const focus = byId.get(focusId ?? "") ?? byId.get(leader?.agent_id ?? "") ?? crew[0] ?? null;
  const now = timeline[replay.index]?.t ?? 0;

  return (
    <section className="lb-arena" data-pair={pair} aria-label={`${coin(pair)}/IDR`}>
      <Panel title={`Leaderboard ${coin(pair)}/IDR`} meta="# = ranking di dalam cohort-nya">
        <p className="lb-explain">
          Agent dibagi per <strong>cohort</strong> (kelompok lomba): pair, modal awal, fee, dan waktu start sama, supaya perbandingannya adil.
          Klik satu agent untuk melihat equity curve dan log keputusannya.
          {onNavigate && <> <Button variant="ghost" size="sm" className="link-button lb-learn" onClick={() => onNavigate("/research/glossary#istilah-cohort")}><BookOpen size={14} /> Apa itu cohort?</Button></>}
        </p>
        <Standings cohorts={cohorts} agents={byId} now={now} focus={focus?.id ?? null} onFocus={setFocusId} onOpenCohort={onOpenCohort} onOpenAgent={onOpenAgent} />
      </Panel>
      <div className="lb-grid">
        <Panel title="Equity curve" meta="return sejak tiap agent start · warmup tidak dihitung">
          {focus && timeline.length > 1 ? (
            <>
              <div className="race-tools"><ReplayBar replay={replay} now={now} /></div>
              <RaceChart crew={crew} timeline={timeline} index={replay.index} focus={focus} onFocus={setFocusId} onScrub={replay.seek} />
              <p className="race-legend"><i className="race-key race-key--focus" /> agent terpilih <i className="race-key" /> agent lain di pair ini · klik garis untuk memilih</p>
            </>
          ) : (
            <p className="lb-explain">Grafik muncul setelah agent di pair ini punya data harga.</p>
          )}
        </Panel>
        {focus && timeline.length > 1 && <Story agent={focus} now={now} live={replay.live} />}
      </div>
      {focus && timeline.length > 1 && <Stage crew={crew} timeline={timeline} index={replay.index} focus={focus} onFocus={setFocusId} onScrub={replay.seek} />}
      <Glossary onNavigate={onNavigate} />
    </section>
  );
}
