import { useCallback, useEffect, useRef, useState } from "react";
import { Button } from "../../components/Button";
import { getResearchArenas, type ArenasData, type ExperimentBoard, type MetricValueData, type ShadowCohort } from "../../api/research";
import { formatIdr, formatPct } from "../production/format";

type ArenaTab = "shadow" | "experiment";
const UNAVAILABLE = "UNAVAILABLE";
const words = (code: string) => code.replaceAll("_", " ");

function metric(value: MetricValueData | null | undefined): { text: string; reason: string | null } {
  if (!value || value.value === null || value.validity !== "VALID") {
    return { text: UNAVAILABLE, reason: value?.reason ? words(value.reason) : null };
  }
  const ratio = /ratio|fraction/i.test(value.unit);
  return { text: ratio ? formatPct(String(Number(value.value) * 100)).replace(/^\+/, "") : `${value.value} ${value.unit}`, reason: null };
}

function Unavailable({ reason }: { reason: string | undefined }) {
  return (
    <p className="resource-reason" role="status">
      {reason ? words(reason) : "The source did not provide authoritative values."}
    </p>
  );
}

function CohortBoard({ cohort, onOpenCohort }: { cohort: ShadowCohort; onOpenCohort: (id: string) => void }) {
  return (
    <div className="arena-cohort" data-cohort={cohort.cohort_id}>
      <header>
        <strong>{cohort.cohort_id}</strong>
        <span className="muted">{cohort.agent_ids.length} agents · virtual cash {formatIdr(cohort.initial_virtual_cash ?? null)} each</span>
        <Button variant="secondary" size="sm" onClick={() => onOpenCohort(cohort.cohort_id)}>
          Open {cohort.cohort_id}
        </Button>
      </header>
      {cohort.status !== "AVAILABLE" ? (
        <p className="resource-reason">Leaderboard unavailable · the cohort exists but its evidence could not be read.</p>
      ) : (
        <>
          <div className="table-scroll">
            <table className="read-table">
              <thead>
                <tr>
                  <th scope="col">Rank</th><th scope="col">Agent</th><th scope="col" className="numeric">Net return</th>
                  <th scope="col" className="numeric">Max drawdown</th><th scope="col" className="numeric">Trades</th>
                  <th scope="col" className="numeric">Forward days</th>
                </tr>
              </thead>
              <tbody>
                {cohort.entries.length === 0 && <tr className="empty-row"><td colSpan={6}>No agent is ranked yet.</td></tr>}
                {cohort.entries.map((row) => {
                  const net = metric(row.net_return);
                  const drawdown = metric(row.max_drawdown);
                  return (
                    <tr key={row.agent_id} data-agent={row.agent_id}>
                      <th scope="row">{row.rank}</th>
                      <td>{row.agent_id}</td>
                      <td className="numeric">{net.text}{net.reason && <small className="muted"> · {net.reason}</small>}</td>
                      <td className="numeric">{drawdown.text}{drawdown.reason && <small className="muted"> · {drawdown.reason}</small>}</td>
                      <td className="numeric">{row.closed_trades_count}</td>
                      <td className="numeric">{row.forward_days}</td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
          {cohort.excluded_entries.length > 0 && (
            <ul className="arena-excluded" aria-label="Excluded agents">
              {cohort.excluded_entries.map((row) => (
                <li key={row.agent_id}><code>{row.agent_id}</code> excluded · {words(row.reason)}</li>
              ))}
            </ul>
          )}
        </>
      )}
    </div>
  );
}

function ExperimentBoardView({ board }: { board: ExperimentBoard }) {
  return (
    <section className="arena-pair" data-pair={board.pair} aria-label={`${board.pair.toUpperCase()} experiments`}>
      <header>
        <h2>{board.pair.toUpperCase()}</h2>
        <span className="muted">dataset {board.dataset_ref?.id ?? "unknown"}@{board.dataset_ref?.version ?? "?"} · same data, same pair</span>
      </header>
      <div className="table-scroll">
        <table className="read-table">
          <thead>
            <tr>
              <th scope="col">Rank</th><th scope="col">Experiment</th><th scope="col" className="numeric">Return on capital</th>
              <th scope="col" className="numeric">Gross realized PnL</th><th scope="col" className="numeric">Closed trades</th>
              <th scope="col" className="numeric">Win rate</th>
            </tr>
          </thead>
          <tbody>
            {board.entries.map((entry) => (
              <tr key={entry.experiment_id} data-experiment={entry.experiment_id}>
                <th scope="row">{entry.rank}</th>
                <td>{entry.name ?? entry.experiment_id}<small className="muted"> · {entry.experiment_id}</small></td>
                <td className="numeric">{formatPct(entry.return_pct)}</td>
                <td className="numeric">{formatIdr(entry.realized_pnl)}</td>
                <td className="numeric">{entry.closed_trades}{entry.open_remnants > 0 && <small className="muted"> · {entry.open_remnants} open</small>}</td>
                <td className="numeric">{entry.win_rate === null ? UNAVAILABLE : formatPct(String(Number(entry.win_rate) * 100)).replace(/^\+/, "")}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </section>
  );
}

/** Per-pair tournament boards. Rank is evidence for review, never a promotion decision. */
export function TournamentArena({ onOpenCohort, onOpenRegistry }: { onOpenCohort: (id: string) => void; onOpenRegistry: () => void }) {
  const [tab, setTab] = useState<ArenaTab>("shadow");
  const [data, setData] = useState<ArenasData | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);
  const generation = useRef(0);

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
  return (
    <main className="workspace">
      <header className="page-heading">
        <div>
          <h1>Tournament</h1>
          <p>Fair boards: one pair at a time. Live shadow agents race on real market data with virtual wallets; experiments race on the same historical dataset.</p>
        </div>
        <div className="heading-actions">
          <Button variant="secondary" size="sm" onClick={onOpenRegistry}>Cohort registry</Button>
          <Button variant="secondary" size="sm" onClick={() => void load()} disabled={loading}>Refresh</Button>
        </div>
      </header>
      <div role="tablist" aria-label="Tournament arena" className="arena-tabs">
        <button type="button" role="tab" aria-selected={tab === "shadow"} onClick={() => setTab("shadow")}>Live shadow</button>
        <button type="button" role="tab" aria-selected={tab === "experiment"} onClick={() => setTab("experiment")}>Experiments</button>
      </div>
      <p className="read-notice" role="note">Rank is not Production qualification. Promotion needs 90 days forward, 100 closed trades and clean operations, and goes through the Promotions workflow.</p>
      {loading && !data && <div className="read-notice" role="status">Loading tournament boards…</div>}
      {error && (
        <div className="read-notice is-critical" role="alert">
          <strong>Could not load the tournament arenas</strong>
          <p>{error}</p>
          <Button variant="secondary" onClick={() => void load()}>Try again</Button>
        </div>
      )}
      {data && tab === "shadow" && shadow && (shadow.status !== "AVAILABLE" ? <Unavailable reason={shadow.reason} /> : (
        <>
          {shadow.pairs.length === 0 && shadow.unpaired.length === 0 && <p className="muted">No cohorts exist yet.</p>}
          {shadow.pairs.map((group) => (
            <section className="arena-pair" key={group.pair} data-pair={group.pair} aria-label={`${group.pair.toUpperCase()} cohorts`}>
              <header><h2>{group.pair.toUpperCase()}</h2><span className="muted">{group.cohorts.length} {group.cohorts.length === 1 ? "cohort" : "cohorts"}</span></header>
              {group.cohorts.map((cohort) => <CohortBoard key={cohort.cohort_id} cohort={cohort} onOpenCohort={onOpenCohort} />)}
            </section>
          ))}
          {shadow.unpaired.length > 0 && (
            <section className="arena-pair" aria-label="Cohorts without a pair">
              <header><h2>No pair set</h2></header>
              <ul className="arena-excluded">
                {shadow.unpaired.map((cohort) => <li key={cohort.cohort_id}><code>{cohort.cohort_id}</code> · {cohort.agent_count} agents · {cohort.reason}</li>)}
              </ul>
            </section>
          )}
        </>
      ))}
      {data && tab === "experiment" && experiment && (experiment.status !== "AVAILABLE" ? <Unavailable reason={experiment.reason} /> : (
        <>
          <p className="read-notice" role="note">{experiment.notice} <strong>{words(experiment.fee_status)}</strong></p>
          {experiment.boards.length === 0 && <p className="muted">No finished single-pair experiment has a readable result yet.</p>}
          {experiment.boards.map((board) => <ExperimentBoardView key={`${board.pair}-${board.dataset_ref?.sha256}`} board={board} />)}
          {experiment.excluded.length > 0 && (
            <ul className="arena-excluded" aria-label="Excluded experiments">
              {experiment.excluded.map((row) => <li key={row.experiment_id}><code>{row.experiment_id}</code> excluded · {words(row.reason)}</li>)}
            </ul>
          )}
        </>
      ))}
    </main>
  );
}
