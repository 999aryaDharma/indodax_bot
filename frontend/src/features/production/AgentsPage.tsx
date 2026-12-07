import { useCallback, useEffect, useRef, useState } from "react";
import { Button } from "../../components/Button";
import { ControlPlaneError, getProductionAgents } from "../../api/client";
import type { AgentView, AgentsView } from "../../api/types";
import { formatAge } from "../../app/time";
import { formatPlain } from "./format";
import { Evidence, PageLayout, type ReadState } from "./pages";

const UNAVAILABLE = "UNAVAILABLE";

function groupByPair(agents: AgentView[]): [string, AgentView[]][] {
  const groups = new Map<string, AgentView[]>();
  for (const agent of agents) groups.set(agent.pair, [...(groups.get(agent.pair) ?? []), agent]);
  return [...groups.entries()].sort(([a], [b]) => a.localeCompare(b));
}

/** The strategy agents running on Production Main, grouped by the pair they trade. */
export function AgentsPage({ now, onNavigate }: { now: Date; onNavigate: (path: string) => void }) {
  const [view, setView] = useState<AgentsView | null>(null);
  const [state, setState] = useState<ReadState>("loading");
  const [message, setMessage] = useState<string | null>(null);
  const generation = useRef(0);

  const load = useCallback(async (signal?: AbortSignal) => {
    const current = ++generation.current;
    setState("loading");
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
    return () => controller.abort();
  }, [load]);

  const groups = view ? groupByPair(view.data) : [];
  return (
    <PageLayout
      title="Agents"
      summary="Strategy agents on Production Main, by pair · kind shows which analysis stack each one uses"
      state={state}
      message={message}
      reload={() => void load()}
    >
      {view && (
        <Evidence evidence={view.evidence} now={now}>
          {groups.length === 0 ? (
            <p className="muted">No agents are registered.</p>
          ) : (
            <div className="agent-groups">
              {groups.map(([pair, agents]) => (
                <section key={pair} className="agent-group" data-pair={pair} aria-label={`${pair.toUpperCase()} agents`}>
                  <header>
                    <h2>{pair.toUpperCase()}</h2>
                    <span className="muted">
                      {agents.length} {agents.length === 1 ? "agent" : "agents"}
                    </span>
                  </header>
                  <ul>
                    {agents.map((agent) => (
                      <li key={agent.strategy_id} data-agent={agent.strategy_id}>
                        <code>{agent.strategy_id}</code>
                        <span className="badge-chip badge-unset">{agent.kind}</span>
                        <span className={`badge-chip ${agent.status === "ACTIVE" ? "badge-active" : "badge-draft"}`}>{agent.status}</span>
                        <span className="agent-meta">Holding {agent.owned_qty === null ? UNAVAILABLE : formatPlain(agent.owned_qty)}</span>
                        <span className="agent-meta">
                          Last bar {agent.last_bar_at ? formatAge(agent.last_bar_at, now) : "NONE PROCESSED YET"}
                        </span>
                        <span className="agent-meta">
                          Last entry signal {agent.last_signal_at === null ? (agent.last_bar_at ? "NONE SINCE START" : UNAVAILABLE) : formatAge(agent.last_signal_at, now)}
                        </span>
                        {agent.pending_approvals > 0 && (
                          <Button variant="secondary" size="sm" onClick={() => onNavigate("/production/approvals")}>
                            {agent.pending_approvals} pending
                          </Button>
                        )}
                      </li>
                    ))}
                  </ul>
                </section>
              ))}
            </div>
          )}
        </Evidence>
      )}
    </PageLayout>
  );
}
