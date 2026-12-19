import { useCallback, useEffect, useRef, useState, type ReactNode } from "react";
import { ArrowRight, CheckCircle, HourglassMedium, MinusCircle, Prohibit, WarningCircle } from "@phosphor-icons/react";
import { Button } from "../../components/Button";
import { Notice } from "../../components/Notice";
import { StatusBadge, type Tone } from "../../components/primitives";
import { ControlPlaneError, getProductionAgents, getProductionLedger } from "../../api/client";
import type { AgentView, AgentsView, LedgerView } from "../../api/types";
import { useApi } from "../../api/useApi";
import { formatAge } from "../../app/time";
import { MODEL, STRATEGY } from "../research/AgentStage";
import { parseAgentStatus, plainReason, type AgentState, type ParsedAgentStatus } from "./agentStatus";
import { formatPlain } from "../../lib/format";
import { Evidence, PageLayout, type ReadState } from "./pages";

/** Hourly bars land a few minutes after the hour: past this, the agent is late, not just quiet. */
const LATE_BAR_MS = 90 * 60_000;

const STATE_BADGE: Record<AgentState, { tone: Tone; label: string; icon: ReactNode }> = {
  running: { tone: "good", label: "Running", icon: <CheckCircle size={12} weight="bold" /> },
  active: { tone: "good", label: "Active", icon: <CheckCircle size={12} weight="bold" /> },
  warming: { tone: "info", label: "Warming up", icon: <HourglassMedium size={12} weight="bold" /> },
  draining: { tone: "warn", label: "Draining", icon: <MinusCircle size={12} weight="bold" /> },
  retired: { tone: "neutral", label: "Retired", icon: <Prohibit size={12} weight="bold" /> },
  fault: { tone: "crit", label: "Fault", icon: <WarningCircle size={12} weight="bold" /> },
  other: { tone: "neutral", label: "", icon: <MinusCircle size={12} weight="bold" /> },
};

type Row = { agent: AgentView; status: ParsedAgentStatus };

function groupByPair(rows: Row[]): [string, Row[]][] {
  const groups = new Map<string, Row[]>();
  for (const row of rows) groups.set(row.agent.pair, [...(groups.get(row.agent.pair) ?? []), row]);
  return [...groups.entries()].sort(([a], [b]) => a.localeCompare(b));
}

const pairLabel = (pair: string) => pair.split(",").map((p) => p.toUpperCase().replace("_", " / ")).join(", ");

/** Plain name from the agent id (btc-c07-m06 → Mean reversion, ML veto M06). */
function describe(agent: AgentView) {
  const strategy = /(?:^|-)([cs]\d\d)(?:-|$)/i.exec(agent.strategy_id)?.[1]?.toUpperCase();
  const model = /-([md]\d\d)(?:-|$)/i.exec(agent.strategy_id)?.[1]?.toUpperCase();
  return {
    name: strategy ? STRATEGY[strategy]?.name ?? `Strategy ${strategy}` : agent.strategy_id,
    model: model ? `${model} · ${MODEL[model]?.name ?? "model"}` : null,
  };
}

function lastBar(agent: AgentView, now: Date) {
  if (!agent.last_bar_at) return <span className="muted">None processed yet</span>;
  const late = now.getTime() - Date.parse(agent.last_bar_at) > LATE_BAR_MS;
  return (
    <span className={late ? "agent-late" : undefined} title={agent.last_bar_at}>
      {late && <WarningCircle size={13} weight="bold" aria-hidden />}
      {formatAge(agent.last_bar_at, now)}
      {late && <span className="agent-late__word"> · late</span>}
    </span>
  );
}

function lastSignal(agent: AgentView, now: Date) {
  if (agent.last_signal_at) return <span title={agent.last_signal_at}>{formatAge(agent.last_signal_at, now)}</span>;
  return <span className="muted">{agent.last_bar_at ? "None since start" : "—"}</span>;
}

function position(agent: AgentView) {
  if (agent.owned_qty === null) return <span className="muted" title="The ledger did not report this agent's holding">Unavailable</span>;
  if (Number(agent.owned_qty) === 0) return <span className="muted">Flat</span>;
  const asset = agent.pair.includes(",") ? "" : ` ${agent.pair.split("_")[0].toUpperCase()}`;
  return <strong className="agent-held">{formatPlain(agent.owned_qty)}{asset}</strong>;
}

/** Share of this agent's closed trades that made money after fees, from the bot ledger. */
function winRate(agent: AgentView, ledger: LedgerView | undefined, loading: boolean) {
  if (!ledger) return <span className="muted" title="The bot ledger could not be read">{loading ? "—" : "Unavailable"}</span>;
  // shortcut: the ledger sends its newest 200 trades; count per agent in the backend once there are more.
  const partial = ledger.trades.length < ledger.closed_trades;
  const trades = ledger.trades.filter((trade) => trade.strategy_id?.split(",").includes(agent.strategy_id));
  if (trades.length === 0) return <span className="muted">No closed trades</span>;
  const won = trades.filter((trade) => Number(trade.net_pnl) > 0).length;
  return (
    <span title={`Closed trades that made money after fees${partial ? `, among the bot's newest ${ledger.trades.length}` : ""}`}>
      <strong className="agent-held">{Math.round((won / trades.length) * 100)}%</strong> · {won} of {trades.length} won
    </span>
  );
}

export const AGENTS_POLL_MS = 30_000;

/** The strategy agents running on Production Main, grouped by the pair they trade. */
export function AgentsPage({ now, onNavigate }: { now: Date; onNavigate: (path: string) => void }) {
  const [view, setView] = useState<AgentsView | null>(null);
  const [state, setState] = useState<ReadState>("loading");
  const [message, setMessage] = useState<string | null>(null);
  const generation = useRef(0);
  const { data: ledgerRead, loading: ledgerLoading, reload: reloadLedger } = useApi((signal) => getProductionLedger(signal), []);
  const ledger = ledgerRead?.data.evidence.status === "AVAILABLE" ? ledgerRead.data : undefined;

  const load = useCallback(async (signal?: AbortSignal, background = false) => {
    const current = ++generation.current;
    if (!background) setState("loading"); // a poll keeps the rows visible while it reads
    try {
      const result = await getProductionAgents(signal);
      if (signal?.aborted || current !== generation.current) return;
      setView(result.data);
      setState("ready");
    } catch (error) {
      if (signal?.aborted || current !== generation.current) return;
      setState("error");
      setMessage(error instanceof ControlPlaneError ? `${error.message} Request ${error.requestId ?? "unknown"}.` : "Unexpected API error.");
    }
  }, []);

  useEffect(() => {
    const controller = new AbortController();
    void load(controller.signal);
    // Polled so "late" reflects the agent, not a page opened an hour ago.
    const timer = window.setInterval(() => {
      void load(controller.signal, true);
      reloadLedger();
    }, AGENTS_POLL_MS);
    return () => {
      controller.abort();
      window.clearInterval(timer);
    };
  }, [load, reloadLedger]);

  const rows: Row[] = (view?.data ?? []).map((agent) => ({ agent, status: parseAgentStatus(agent.status) }));
  const groups = groupByPair(rows);
  const blocks = [...new Set(rows.map((r) => r.status.blockedBy).filter((b): b is string => b !== null))];
  const count = (s: AgentState) => rows.filter((r) => r.status.state === s).length;
  const holding = rows.filter((r) => r.agent.owned_qty !== null && Number(r.agent.owned_qty) > 0).length;
  const waiting = rows.reduce((sum, r) => sum + r.agent.pending_approvals, 0);
  const pairs = new Set(rows.map((r) => r.agent.pair)).size;

  return (
    <PageLayout
      title="Agents"
      summary={view && rows.length
        ? `${rows.length} ${rows.length === 1 ? "agent" : "agents"} on ${pairs} ${pairs === 1 ? "pair" : "pairs"}${view.evidence.source_revision ? ` · release ${view.evidence.source_revision}` : ""}`
        : "Strategy agents on Production Main, by pair"}
      state={state}
      message={message}
      reload={() => { void load(); reloadLedger(); }}
    >
      {view && (
        <>
          {blocks.map((block) => (
            <Notice key={block} tone="warn" role="status">
              <strong>No new entries · {plainReason(block)}</strong>
              <p>Agents still read every closed bar, but none can propose a buy until Production is in Manual approval mode with entries allowed.</p>
            </Notice>
          ))}
          <Evidence evidence={view.evidence} now={now}>
            {rows.length === 0 ? (
              <p className="muted agent-empty">No agents are registered.</p>
            ) : (
              <>
                <p className="agent-tally" aria-label="Fleet summary">
                  <span><b>{count("running") + count("active")}</b> running</span>
                  {count("warming") > 0 && <span><b>{count("warming")}</b> warming up</span>}
                  {count("fault") > 0 && <span className="agent-tally__crit"><WarningCircle size={13} weight="bold" aria-hidden /><b>{count("fault")}</b> fault</span>}
                  <span><b>{holding}</b> holding</span>
                  {waiting > 0 && <span className="agent-tally__warn"><b>{waiting}</b> {waiting === 1 ? "approval" : "approvals"} waiting</span>}
                </p>
                <table className="agent-table">
                  <thead>
                    <tr>
                      <th scope="col">Agent</th>
                      <th scope="col">State</th>
                      <th scope="col" className="num">Position</th>
                      <th scope="col" className="num">Win rate</th>
                      <th scope="col">Last bar</th>
                      <th scope="col">Last signal</th>
                      <th scope="col"><span className="sr-only">Approvals</span></th>
                    </tr>
                  </thead>
                  {groups.map(([pair, members]) => {
                    const held = members.filter((r) => r.agent.owned_qty !== null && Number(r.agent.owned_qty) > 0);
                    return (
                      <tbody key={pair} data-pair={pair} aria-label={`${pairLabel(pair)} agents`}>
                        <tr className="agent-pair">
                          <th scope="rowgroup" colSpan={7}>
                            <span className="agent-pair__name">{pairLabel(pair)}</span>
                            <span className="agent-pair__meta">
                              {members.length} {members.length === 1 ? "agent" : "agents"}
                              {" · "}
                              {held.length ? `held by ${held.map((r) => r.agent.strategy_id).join(", ")}` : "no position"}
                            </span>
                          </th>
                        </tr>
                        {members.map(({ agent, status }) => {
                          const who = describe(agent);
                          const badge = STATE_BADGE[status.state];
                          return (
                            <tr key={agent.strategy_id} data-agent={agent.strategy_id} className={status.state === "fault" ? "agent-row agent-row--fault" : "agent-row"}>
                              <td data-label="Agent">
                                <span className="agent-name">{who.name}</span>
                                <span className="agent-id">
                                  <code>{agent.strategy_id}</code>
                                  <span className="agent-kind" title="Analysis stack">{agent.kind === "UNKNOWN" ? "stack unknown" : agent.kind.replaceAll("+", " + ")}</span>
                                  {who.model && <span className="agent-kind">veto {who.model}</span>}
                                </span>
                              </td>
                              <td data-label="State">
                                <StatusBadge tone={badge.tone} icon={badge.icon}>{badge.label || status.raw}</StatusBadge>
                                {status.state === "fault" && status.reason && <code className="agent-fault">{status.reason}</code>}
                                {status.state !== "fault" && status.reason && <span className="agent-note">{plainReason(status.reason)}</span>}
                                {status.lastSkip && (
                                  <span className="agent-note" title={status.lastSkip.reason}>
                                    Skipped {status.lastSkip.at.slice(5)} UTC: {plainReason(status.lastSkip.reason)}
                                  </span>
                                )}
                              </td>
                              <td data-label="Position" className="num">{position(agent)}</td>
                              <td data-label="Win rate" className="num">{winRate(agent, ledger, ledgerLoading)}</td>
                              <td data-label="Last bar">{lastBar(agent, now)}</td>
                              <td data-label="Last signal">{lastSignal(agent, now)}</td>
                              <td className="agent-action">
                                {agent.pending_approvals > 0 && (
                                  <Button variant="secondary" size="sm" onClick={() => onNavigate("/production/approvals")}>
                                    {agent.pending_approvals} pending <ArrowRight size={13} aria-hidden />
                                  </Button>
                                )}
                              </td>
                            </tr>
                          );
                        })}
                      </tbody>
                    );
                  })}
                </table>
              </>
            )}
          </Evidence>
        </>
      )}
    </PageLayout>
  );
}
