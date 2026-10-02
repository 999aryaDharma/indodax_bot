import { useEffect, useState } from "react";
import { Notice as BannerNotice } from "../../components/Notice";
import { Checkbox, Input, Table } from "@cloudflare/kumo";
import { Button } from "../../components/Button";
import { ExperimentComparePanel } from "./ExperimentCompare";
import { FirstRunGuide } from "./FirstRunGuide";
import {
  cancelExperiment,
  downloadExperimentArtifact,
  exportPromotion,
  getExperimentResults,
  getResearchCollection,
  getResearchCoverage,
  getResearchDetail,
  getTournamentLeaderboard,
  isResearchCollection,
  pauseAgent,
  qualifyTournamentAgent,
  reconcilePortfolioShadow,
  recoverAgent,
  ResearchError,
  researchArtifactFields,
  researchFields,
  researchIdentity,
  retireAgent,
  runExperiment,
  startAgent,
  transitionCandidate,
  validateExperiment,
} from "../../api/research";
import type {
  ExperimentChildResult,
  ExperimentResultArtifact,
  ResearchCollection,
  ResearchCoverage,
  ResearchEnvelope,
  ResearchItem,
  ResearchList,
  TournamentLeaderboardData,
} from "../../api/research";
import "./ReadPages.css";

type Snapshot<T> = { response: ResearchEnvelope<T> | null; error: string | null; loading: boolean };
function useRead<T>(load: (signal: AbortSignal) => Promise<ResearchEnvelope<T>>, identity: unknown[], revision: number, enabled = true): Snapshot<T> {
  const key = JSON.stringify(identity);
  const [state, setState] = useState<Snapshot<T> & { key: string }>({ key, response: null, error: null, loading: true });
  useEffect(() => {
    if (!enabled) { setState({ key, response: null, error: null, loading: false }); return; }
    const controller = new AbortController(); let current = true;
    setState(previous => ({ key, response: previous.key === key ? previous.response : null, error: null, loading: true }));
    load(controller.signal).then(response => { if (current) setState({ key, response, error: null, loading: false }); }, error => {
      if (current) setState(previous => ({ key, response: previous.key === key ? previous.response : null, error: error instanceof ResearchError ? error.message : "Research read failed.", loading: false }));
    });
    return () => { current = false; controller.abort(); };
    // The request identity is supplied explicitly; callbacks intentionally remain inline.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [key, revision, enabled]);
  return enabled && state.key === key ? state : { response: null, error: null, loading: enabled };
}
function Notice<T>({ state, retry }: { state: Snapshot<T>; retry: () => void }) {
  const status = state.response?.status;
  const message = state.error ?? (status === "UNAVAILABLE" ? "Research source unavailable" : status === "UNKNOWN" ? "Research source state UNKNOWN" : status === "EMPTY" ? "No records returned" : null);
  const lastKnown = state.response !== null && (state.loading || state.error !== null);
  return <>{lastKnown && <BannerNotice tone="info" role="status">Last known evidence · STALE. {state.loading ? "Refreshing…" : "Refresh failed."} Values are not current readiness.</BannerNotice>}
    {state.loading ? <BannerNotice tone="info" role="status">Loading Research data…</BannerNotice> : message ? <BannerNotice tone={state.error ? "critical" : "info"} role={state.error ? "alert" : "status"}><p>{message}</p><Button variant="secondary" onClick={retry}>Retry</Button></BannerNotice> : null}</>;
}
function Facts({ item }: { item: ResearchItem }) {
  const metadata = item.metadata as ResearchItem | undefined;
  const metrics = item.metrics as ResearchItem | undefined;
  const keys = researchFields.filter(key => key in item || (metadata && key in metadata) || (metrics && key in metrics));
  const value = (key: string) => key in item ? item[key] : metadata && key in metadata ? metadata[key] : metrics?.[key];
  return <><div>{value("freshness") === "STALE" && <BannerNotice tone="warn" role="alert">STALE · last reported Research evidence.</BannerNotice>}</div><dl className="resource-facts research-facts">{keys.map(key => <div key={key}><dt>{key.replaceAll("_", " ")}</dt><dd>{value(key) === null || value(key) === undefined ? "UNKNOWN" : typeof value(key) === "boolean" ? (value(key) ? "YES" : "NO") : String(value(key))}</dd></div>)}
    {!keys.includes("source") && <div><dt>Source</dt><dd>UNKNOWN · not supplied</dd></div>}
    {!keys.includes("sharpe_ratio") && <div><dt>Sharpe ratio</dt><dd>UNKNOWN · not supplied</dd></div>}
    {researchArtifactFields.map(key => { const ref = value(key) as ResearchItem | undefined; return ref ? <div key={key}><dt>{key.replaceAll("_", " ")}</dt><dd>{["kind", "id", "version", "sha256", "schema_version"].map(field => <div key={field}>{field} · {String(ref[field])}</div>)}</dd></div> : null; })}
  </dl></>;
}
function Coverage({ data }: { data: ResearchCoverage }) {
  return <section className="data-panel"><div className="panel-heading"><h2>Dataset coverage</h2></div>
    <Facts item={{ dataset_id: data.dataset_id, artifact_ref: data.artifact_ref }} />
    <p className="research-period">Requested period · {data.requested_start} — {data.requested_end}</p>
    <div className="table-scroll"><Table className="read-table"><Table.Header><Table.Row>{["Pair", "Requested bars", "Actual bars", "Missing", "Eligible"].map(label => <Table.Head key={label}>{label}</Table.Head>)}</Table.Row></Table.Header><Table.Body>{Object.entries(data.per_pair).map(([pair, row]) => <Table.Row key={pair}><Table.Head>{pair}</Table.Head>{["requested_bars", "actual_bars", "missing", "eligible"].map(key => <Table.Cell key={key}>{row[key] == null ? "UNKNOWN" : typeof row[key] === "boolean" ? row[key] ? "YES" : "NO" : String(row[key])}</Table.Cell>)}</Table.Row>)}</Table.Body></Table></div>
    {!Object.keys(data.per_pair).length && <p className="resource-reason">No pair coverage supplied.</p>}
    {Object.entries(data.per_pair).map(([pair, row]) => <section key={pair} className="research-pair-evidence"><h3 className="subsection-heading">{pair} · actual coverage</h3><Facts item={row} /><dl className="resource-facts">{["actual_start", "actual_end", "bar_count", "duplicate_count"].map(key => <div key={key}><dt>{key.replaceAll("_", " ")}</dt><dd>{row[key] == null ? "UNKNOWN" : String(row[key])}</dd></div>)}</dl><p className="resource-reason">Missing intervals · {row.missing_intervals === undefined ? "UNKNOWN" : (row.missing_intervals as string[][]).length === 0 ? "None reported" : (row.missing_intervals as string[][]).map(interval => interval.join(" — ")).join("; ")}</p></section>)}
    <h3 className="subsection-heading">Top exclusions</h3>{data.top_exclusions?.length ? data.top_exclusions.slice(0, 10).map((row, index) => <Facts key={index} item={row} />) : <p className="resource-reason">{data.top_exclusions === null ? "UNKNOWN · exclusions not computed." : "No exclusions supplied."}</p>}
    <p className="resource-reason">Untracked error rate · {data.untracked_error_rate ?? "UNKNOWN"}</p>
  </section>;
}
function ResultsPanel({ results }: { results: ExperimentResultArtifact }) {
  return (
    <section className="data-panel experiment-results-panel">
      <div className="panel-heading">
        <h2>Experiment execution results · {results.experiment_id}</h2>
      </div>
      <dl className="resource-facts">
        <div>
          <dt>Status</dt>
          <dd>{results.status}</dd>
        </div>
        <div>
          <dt>Result digest</dt>
          <dd>{results.result_digest}</dd>
        </div>
        <div>
          <dt>Runtime plan digest</dt>
          <dd>{results.runtime_plan_digest}</dd>
        </div>
        <div>
          <dt>Artifact sha256</dt>
          <dd>{results.artifact_sha256}</dd>
        </div>
      </dl>
      <p className="resource-reason">
        Execution metrics only. Live trading fees remain UNKNOWN and production authority remains isolated.
      </p>
      <div className="table-scroll">
        <Table className="read-table">
          <Table.Header>
            <Table.Row>
              <Table.Head>Pair</Table.Head>
              <Table.Head>Child ID</Table.Head>
              <Table.Head>Status</Table.Head>
              <Table.Head>Capital</Table.Head>
              <Table.Head>Orders</Table.Head>
              <Table.Head>Error</Table.Head>
            </Table.Row>
          </Table.Header>
          <Table.Body>
            {(results.children ?? []).map((child: ExperimentChildResult) => (
              <Table.Row key={child.child_id || child.pair}>
                <Table.Head>{child.pair}</Table.Head>
                <Table.Cell>{child.child_id}</Table.Cell>
                <Table.Cell>{child.status}</Table.Cell>
                <Table.Cell>{child.capital != null ? String(child.capital) : "—"}</Table.Cell>
                <Table.Cell>{child.order_ids?.length ?? 0}</Table.Cell>
                <Table.Cell>{child.error_message ?? "None"}</Table.Cell>
              </Table.Row>
            ))}
          </Table.Body>
        </Table>
      </div>
      {(!results.children || results.children.length === 0) && (
        <p className="resource-reason">No child execution results reported.</p>
      )}
    </section>
  );
}

function LeaderboardPanel({
  data,
  onQualify,
  actionLoading,
}: {
  data: TournamentLeaderboardData;
  onQualify: (agentId: string) => void;
  actionLoading: boolean;
}) {
  return (
    <section className="data-panel tournament-leaderboard-panel">
      <div className="panel-heading">
        <h2>Tournament Leaderboard · {data.cohort_id}</h2>
      </div>
      <BannerNotice tone="info">
        Rank is not Production qualification. 90-day forward duration, 100 closed trades, and zero incidents are required.
      </BannerNotice>
      <div className="table-scroll">
        <Table className="read-table">
          <Table.Header>
            <Table.Row>
              <Table.Head>Rank</Table.Head>
              <Table.Head>Agent ID</Table.Head>
              <Table.Head>Score</Table.Head>
              <Table.Head>Sharpe</Table.Head>
              <Table.Head>Max DD</Table.Head>
              <Table.Head>Win Rate</Table.Head>
              <Table.Head>Trades</Table.Head>
              <Table.Head>Days</Table.Head>
              <Table.Head>Qualified</Table.Head>
              <Table.Head>Action</Table.Head>
            </Table.Row>
          </Table.Header>
          <Table.Body>
            {(data.leaderboard ?? []).map((row) => (
              <Table.Row key={String(row.agent_id)}>
                <Table.Head>{String(row.rank ?? "—")}</Table.Head>
                <Table.Cell>{String(row.agent_id)}</Table.Cell>
                <Table.Cell>{row.score != null ? String(row.score) : "—"}</Table.Cell>
                <Table.Cell>{row.sharpe_ratio != null ? String(row.sharpe_ratio) : "—"}</Table.Cell>
                <Table.Cell>{row.max_drawdown != null ? String(row.max_drawdown) : "—"}</Table.Cell>
                <Table.Cell>{row.win_rate != null ? String(row.win_rate) : "—"}</Table.Cell>
                <Table.Cell>{row.closed_trades != null ? String(row.closed_trades) : "—"}</Table.Cell>
                <Table.Cell>{row.forward_days != null ? String(row.forward_days) : "—"}</Table.Cell>
                <Table.Cell>{typeof row.is_qualified === "boolean" ? (row.is_qualified ? "YES" : "NO") : "UNKNOWN"}</Table.Cell>
                <Table.Cell>
                  <Button
                    variant="secondary"
                    onClick={() => onQualify(String(row.agent_id))}
                    disabled={actionLoading}
                  >
                    Qualify
                  </Button>
                </Table.Cell>
              </Table.Row>
            ))}
          </Table.Body>
        </Table>
      </div>
      {(!data.leaderboard || data.leaderboard.length === 0) && (
        <p className="resource-reason">No agents ranked in this cohort.</p>
      )}
      {data.exclusions && data.exclusions.length > 0 && (
        <section className="research-pair-evidence">
          <h3 className="subsection-heading">Cohort Exclusions</h3>
          <div className="table-scroll">
            <Table className="read-table">
              <Table.Header>
                <Table.Row>
                  <Table.Head>Agent ID</Table.Head>
                  <Table.Head>Reason</Table.Head>
                  <Table.Head>Excluded At</Table.Head>
                </Table.Row>
              </Table.Header>
              <Table.Body>
                {data.exclusions.map((ex, i) => (
                  <Table.Row key={i}>
                    <Table.Cell>{String(ex.agent_id ?? "—")}</Table.Cell>
                    <Table.Cell>{String(ex.reason ?? "—")}</Table.Cell>
                    <Table.Cell>{String(ex.excluded_at_utc ?? ex.as_of ?? "—")}</Table.Cell>
                  </Table.Row>
                ))}
              </Table.Body>
            </Table>
          </div>
        </section>
      )}
    </section>
  );
}

function ExportPanel({ artifact }: { artifact: Record<string, unknown> }) {
  const handleDownloadExport = () => {
    const blob = new Blob([JSON.stringify(artifact, null, 2)], { type: "application/json" });
    const url = URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = url;
    a.download = `promotion_export_${String(artifact.request_id ?? artifact.candidate_id ?? "artifact")}.json`;
    a.click();
    URL.revokeObjectURL(url);
  };

  return (
    <section className="data-panel promotion-export-panel">
      <div className="panel-heading">
        <h2>Governance export artifact · {String(artifact.request_id ?? artifact.candidate_id)}</h2>
      </div>
      <BannerNotice tone="warn" role="alert">
        NO DEPLOYMENT AUTHORITY: Export generates governance artifact only; Production owns release approval and deployment.
      </BannerNotice>
      <dl className="resource-facts">
        <div>
          <dt>Candidate</dt>
          <dd>{String(artifact.candidate_id ?? (artifact.candidate_ref as Record<string, unknown> | undefined)?.id ?? "UNKNOWN")}</dd>
        </div>
        <div>
          <dt>Export sha256</dt>
          <dd>{String(artifact.artifact_sha256 ?? artifact.export_digest ?? "UNKNOWN")}</dd>
        </div>
        <div>
          <dt>Exported at</dt>
          <dd>{String(artifact.exported_at_utc ?? artifact.created_at_utc ?? "UNKNOWN")}</dd>
        </div>
      </dl>
      <Button variant="secondary" onClick={handleDownloadExport}>
        Download export JSON
      </Button>
    </section>
  );
}

function CollectionPage({ collection }: { collection: ResearchCollection }) {
  const [cursors, setCursors] = useState<(string | null)[]>([null]);
  const [selected, setSelected] = useState<string | null>(() => new URLSearchParams(window.location.search).get("selected"));
  useEffect(() => { setSelected(new URLSearchParams(window.location.search).get("selected")); }, [collection]);
  const [coverageOpen, setCoverageOpen] = useState(false);
  const [resultsOpen, setResultsOpen] = useState(false);
  const [leaderboardOpen, setLeaderboardOpen] = useState(false);
  const [exportData, setExportData] = useState<Record<string, unknown> | null>(null);
  const [filter, setFilter] = useState("");
  const [compareIds, setCompareIds] = useState<string[]>([]);
  const [comparing, setComparing] = useState(false);
  const [listRevision, setListRevision] = useState(0);
  const [detailRevision, setDetailRevision] = useState(0);
  const [coverageRevision, setCoverageRevision] = useState(0);
  const [resultsRevision, setResultsRevision] = useState(0);
  const [leaderboardRevision, setLeaderboardRevision] = useState(0);
  const [actionLoading, setActionLoading] = useState(false);
  const [actionMessage, setActionMessage] = useState<string | null>(null);

  const cursor = cursors[cursors.length - 1];
  const list = useRead<ResearchList>(signal => getResearchCollection(collection, cursor, signal), [collection, cursor], listRevision);
  const detail = useRead<ResearchItem>(signal => getResearchDetail(collection, selected!, signal), [collection, selected], detailRevision, selected !== null);
  const coverage = useRead<ResearchCoverage>(signal => getResearchCoverage(selected!, signal), [collection, selected, "coverage"], coverageRevision, selected !== null && coverageOpen);
  const results = useRead<ExperimentResultArtifact>(
    signal => getExperimentResults(selected!, signal),
    [collection, selected, "results"],
    resultsRevision,
    collection === "experiments" && selected !== null && resultsOpen,
  );
  const leaderboard = useRead<TournamentLeaderboardData>(
    signal => getTournamentLeaderboard(selected!, signal),
    [collection, selected, "leaderboard"],
    leaderboardRevision,
    collection === "tournament" && selected !== null && leaderboardOpen,
  );

  const retry = () =>
    selected === null
      ? setListRevision(v => v + 1)
      : coverageOpen
      ? setCoverageRevision(v => v + 1)
      : resultsOpen
      ? setResultsRevision(v => v + 1)
      : leaderboardOpen
      ? setLeaderboardRevision(v => v + 1)
      : setDetailRevision(v => v + 1);

  const active = coverageOpen ? coverage : resultsOpen ? results : leaderboardOpen ? leaderboard : selected === null ? list : detail;
  const rows = list.response?.data?.items.filter(item => `${researchIdentity(item)} ${item.name ?? ""} ${item.status ?? ""}`.toLowerCase().includes(filter.toLowerCase())) ?? [];
  const next = list.response?.data?.next_cursor;

  const handleValidate = async () => {
    if (!selected) return;
    setActionLoading(true);
    setActionMessage(null);
    try {
      await validateExperiment(selected);
      setActionMessage("Experiment validated.");
      setDetailRevision(v => v + 1);
    } catch (error) {
      setActionMessage(error instanceof Error ? error.message : "Validation failed.");
    } finally {
      setActionLoading(false);
    }
  };

  const handleRun = async () => {
    if (!selected) return;
    setActionLoading(true);
    setActionMessage(null);
    try {
      await runExperiment(selected);
      setActionMessage("Backtest run completed.");
      setDetailRevision(v => v + 1);
      setResultsRevision(v => v + 1);
      setResultsOpen(true);
    } catch (error) {
      setActionMessage(error instanceof Error ? error.message : "Run failed.");
    } finally {
      setActionLoading(false);
    }
  };

  const handleCancel = async () => {
    if (!selected) return;
    setActionLoading(true);
    setActionMessage(null);
    try {
      await cancelExperiment(selected);
      setActionMessage("Experiment cancelled.");
      setDetailRevision(v => v + 1);
    } catch (error) {
      setActionMessage(error instanceof Error ? error.message : "Cancel failed.");
    } finally {
      setActionLoading(false);
    }
  };

  const handleDownload = async () => {
    if (!selected) return;
    setActionLoading(true);
    try {
      const data = await downloadExperimentArtifact(selected);
      const blob = new Blob([JSON.stringify(data, null, 2)], { type: "application/json" });
      const url = URL.createObjectURL(blob);
      const a = document.createElement("a");
      a.href = url;
      a.download = `experiment_${selected}_artifact.json`;
      a.click();
      URL.revokeObjectURL(url);
      setActionMessage("Artifact downloaded.");
    } catch (error) {
      setActionMessage(error instanceof Error ? error.message : "Download failed.");
    } finally {
      setActionLoading(false);
    }
  };

  const handleCandidateTransition = async (event: string) => {
    if (!selected) return;
    setActionLoading(true);
    setActionMessage(null);
    try {
      await transitionCandidate(selected, event);
      setActionMessage(`Candidate transitioned: ${event}.`);
      setDetailRevision(v => v + 1);
    } catch (error) {
      setActionMessage(error instanceof Error ? error.message : "Transition failed.");
    } finally {
      setActionLoading(false);
    }
  };

  const handleAgentAction = async (action: "start" | "pause" | "recover" | "retire") => {
    if (!selected) return;
    setActionLoading(true);
    setActionMessage(null);
    try {
      if (action === "start") await startAgent(selected);
      else if (action === "pause") await pauseAgent(selected);
      else if (action === "recover") await recoverAgent(selected);
      else if (action === "retire") await retireAgent(selected);
      setActionMessage(`Agent ${action} completed.`);
      setDetailRevision(v => v + 1);
    } catch (error) {
      setActionMessage(error instanceof Error ? error.message : `${action} failed.`);
    } finally {
      setActionLoading(false);
    }
  };

  const handleQualifyAgent = async (agentId: string) => {
    setActionLoading(true);
    setActionMessage(null);
    try {
      const res = await qualifyTournamentAgent(agentId);
      const q = res.data?.qualified;
      const reasons = res.data?.rejection_reasons?.length ? res.data.rejection_reasons.join(", ") : "criteria not met";
      setActionMessage(`Agent ${agentId}: ${q ? "QUALIFIED" : "NOT QUALIFIED (" + reasons + ")"}.`);
      setLeaderboardRevision(v => v + 1);
      setDetailRevision(v => v + 1);
    } catch (error) {
      setActionMessage(error instanceof Error ? error.message : "Qualify check failed.");
    } finally {
      setActionLoading(false);
    }
  };

  const handleReconcileShadow = async () => {
    if (!selected) return;
    setActionLoading(true);
    setActionMessage(null);
    try {
      await reconcilePortfolioShadow(selected);
      setActionMessage("Portfolio shadow reconciled.");
      setDetailRevision(v => v + 1);
    } catch (error) {
      setActionMessage(error instanceof Error ? error.message : "Reconciliation failed.");
    } finally {
      setActionLoading(false);
    }
  };

  const handleExportPromotion = async () => {
    if (!selected) return;
    setActionLoading(true);
    setActionMessage(null);
    try {
      const res = await exportPromotion(selected);
      setExportData(res.data);
      setActionMessage("Governance export artifact generated.");
      setDetailRevision(v => v + 1);
    } catch (error) {
      setActionMessage(error instanceof Error ? error.message : "Export failed.");
    } finally {
      setActionLoading(false);
    }
  };

  return (
    <main className="workspace research-read-page">
      <header className="page-heading">
        <div>
          <h1>{collection.replaceAll("-", " ")}</h1>
          <p>Research Workbench · isolated read-only evidence</p>
        </div>
        <Button variant="secondary" onClick={retry} disabled={active.loading}>
          Refresh
        </Button>
      </header>
      {collection === "tournament" && <BannerNotice tone="info">Rank is not Production qualification. 90-day forward duration, 100 closed trades, and zero incidents are required.</BannerNotice>}
      {collection === "portfolio-shadow" && <BannerNotice tone="info">Shared simulated capital · separate from isolated tournament portfolios.</BannerNotice>}
      {collection === "promotions" && <BannerNotice tone="warn" role="alert">NO DEPLOYMENT AUTHORITY: Promotion exports governance artifact only; Production owns release approval and deployment.</BannerNotice>}
      {selected !== null && (
        <div className="research-controls">
          <Button
            variant="secondary"
            onClick={() => {
              setSelected(null);
              setCoverageOpen(false);
              setResultsOpen(false);
              setLeaderboardOpen(false);
              setExportData(null);
              setActionMessage(null);
            }}
          >
            Back to results
          </Button>
          {collection === "datasets" && !coverageOpen && (
            <Button variant="secondary" onClick={() => setCoverageOpen(true)}>
              Dataset coverage
            </Button>
          )}
          {coverageOpen && (
            <Button variant="secondary" onClick={() => setCoverageOpen(false)}>
              Back to detail
            </Button>
          )}
          {collection === "experiments" && detail.response?.data && (
            <>
              {(detail.response.data.status === "DRAFT" || detail.response.data.status === "FAILED") && (
                <Button variant="secondary" onClick={handleValidate} disabled={actionLoading}>
                  Validate experiment
                </Button>
              )}
              {(detail.response.data.status === "VALIDATED" || detail.response.data.status === "DRAFT") && (
                <Button variant="primary" onClick={handleRun} disabled={actionLoading}>
                  Run backtest
                </Button>
              )}
              {(detail.response.data.status === "RUNNING" || detail.response.data.status === "QUEUED") && (
                <Button variant="secondary" onClick={handleCancel} disabled={actionLoading}>
                  Cancel experiment
                </Button>
              )}
              {(detail.response.data.status === "SUCCESS" || resultsOpen) && (
                <Button variant="secondary" onClick={() => setResultsOpen(v => !v)}>
                  {resultsOpen ? "Back to detail" : "View results"}
                </Button>
              )}
              {detail.response.data.status === "SUCCESS" && (
                <Button variant="secondary" onClick={handleDownload} disabled={actionLoading}>
                  Download artifact
                </Button>
              )}
            </>
          )}
          {collection === "candidates" && detail.response?.data && (
            <>
              <Button variant="secondary" onClick={() => handleCandidateTransition("ADMIT_TO_SHADOW")} disabled={actionLoading}>
                Admit to Shadow
              </Button>
              <Button variant="secondary" onClick={() => handleCandidateTransition("GRADUATE_TO_TOURNAMENT")} disabled={actionLoading}>
                Graduate to Tournament
              </Button>
              <Button variant="secondary" onClick={() => handleCandidateTransition("RETIRE")} disabled={actionLoading}>
                Retire candidate
              </Button>
            </>
          )}
          {collection === "agents" && detail.response?.data && (
            <>
              <Button variant="primary" onClick={() => handleAgentAction("start")} disabled={actionLoading}>
                Start agent
              </Button>
              <Button variant="secondary" onClick={() => handleAgentAction("pause")} disabled={actionLoading}>
                Pause agent
              </Button>
              <Button variant="secondary" onClick={() => handleAgentAction("recover")} disabled={actionLoading}>
                Recover agent
              </Button>
              <Button variant="secondary" onClick={() => handleAgentAction("retire")} disabled={actionLoading}>
                Retire agent
              </Button>
            </>
          )}
          {collection === "tournament" && detail.response?.data && (
            <Button variant="secondary" onClick={() => setLeaderboardOpen(v => !v)}>
              {leaderboardOpen ? "Back to detail" : "View Leaderboard"}
            </Button>
          )}
          {collection === "portfolio-shadow" && detail.response?.data && (
            <Button variant="primary" onClick={handleReconcileShadow} disabled={actionLoading}>
              Reconcile shadow
            </Button>
          )}
          {collection === "promotions" && detail.response?.data && (
            <Button variant="primary" onClick={handleExportPromotion} disabled={actionLoading}>
              Export governance artifact
            </Button>
          )}
        </div>
      )}
      {actionMessage && (
        <BannerNotice tone="info" role="status">
          <p>{actionMessage}</p>
        </BannerNotice>
      )}
      <Notice state={active as Snapshot<unknown>} retry={retry} />
      {active.response?.status === "PARTIAL" && <BannerNotice tone="info" role="status">PARTIAL · evidence may be incomplete.</BannerNotice>}
      {collection === "experiments" && selected === null && !list.loading && list.error === null && list.response?.status === "EMPTY" && <FirstRunGuide />}
      {selected === null && list.response?.data && (
        <section className="data-panel">
          <div className="panel-heading">
            <h2>Results</h2>
            <label className="research-filter">
              Filter current page
              <Input aria-label="Filter current page" type="search" value={filter} onChange={event => setFilter(event.target.value)} />
            </label>
          </div>
          <p className="resource-reason">Current page filter · {list.response.data.total_count} records reported by source</p>
          <div className="table-scroll">
            <Table className="read-table">
              <Table.Header>
                <Table.Row>
                  {collection === "experiments" && <Table.Head>Compare</Table.Head>}
                  <Table.Head>Identity</Table.Head>
                  <Table.Head>Name</Table.Head>
                  <Table.Head>Status</Table.Head>
                </Table.Row>
              </Table.Header>
              <Table.Body>
                {rows.map(item => (
                  <Table.Row key={researchIdentity(item)}>
                    {collection === "experiments" && (
                      <Table.Cell>
                        <span title={["SUCCESS", "FAILED"].includes(String(item.status)) ? undefined : "Only finished experiments can be compared"}>
                        <Checkbox
                          aria-label={`Select ${researchIdentity(item)} for comparison`}
                          checked={compareIds.includes(researchIdentity(item))}
                          disabled={
                            !["SUCCESS", "FAILED"].includes(String(item.status)) ||
                            (!compareIds.includes(researchIdentity(item)) && compareIds.length >= 4)
                          }
                          onCheckedChange={(checked) => {
                            const id = researchIdentity(item);
                            setComparing(false);
                            setCompareIds((current) =>
                              checked ? [...current, id] : current.filter((entry) => entry !== id),
                            );
                          }}
                        />
                        </span>
                      </Table.Cell>
                    )}
                    <Table.Cell>
                      <Button
                        variant="secondary"
                        onClick={() => {
                          setSelected(researchIdentity(item));
                          setCoverageOpen(false);
                          setResultsOpen(false);
                          setLeaderboardOpen(false);
                          setExportData(null);
                          setActionMessage(null);
                        }}
                      >
                        {researchIdentity(item)}
                      </Button>
                    </Table.Cell>
                    <Table.Cell>{String(item.name ?? "UNKNOWN")}</Table.Cell>
                    <Table.Cell>{String(item.status ?? "UNKNOWN")}</Table.Cell>
                  </Table.Row>
                ))}
              </Table.Body>
            </Table>
          </div>
          {!rows.length && <p className="resource-reason">{list.response.data.items.length ? "No records match current page filter." : "No records in this collection."}</p>}
          {collection === "experiments" && (
            <div className="table-footer">
              <span>Select two to four finished experiments to compare reproducibility; no winner is chosen.</span>
              <Button variant="secondary" size="sm" disabled={compareIds.length < 2} onClick={() => setComparing(true)}>
                Compare selected ({compareIds.length})
              </Button>
            </div>
          )}
          {collection === "experiments" && comparing && compareIds.length >= 2 && (
            <ExperimentComparePanel ids={compareIds} onClose={() => setComparing(false)} />
          )}
          <div className="table-footer">
            <Button
              variant="secondary"
              disabled={cursors.length === 1 || list.loading}
              onClick={() => {
                setCursors(v => v.slice(0, -1));
                setFilter("");
              }}
            >
              Previous page
            </Button>
            <span>Page {cursors.length}</span>
            <Button
              variant="secondary"
              disabled={!next || cursors.includes(next) || list.loading}
              onClick={() => {
                if (next) setCursors(v => [...v, next]);
                setFilter("");
              }}
            >
              Next page
            </Button>
          </div>
        </section>
      )}
      {selected !== null && !coverageOpen && !resultsOpen && !leaderboardOpen && detail.response?.data && (
        <section className="data-panel">
          <div className="panel-heading">
            <h2>{researchIdentity(detail.response.data)}</h2>
          </div>
          <Facts item={detail.response.data} />
          <p className="resource-reason">
            Production eligibility · {typeof detail.response.data.is_qualified === "boolean" ? (detail.response.data.is_qualified ? "QUALIFIED as reported" : "NOT QUALIFIED") : "UNKNOWN · no qualification evidence supplied"}
          </p>
        </section>
      )}
      {coverageOpen && coverage.response?.data && <Coverage data={coverage.response.data} />}
      {resultsOpen && results.response?.data && <ResultsPanel results={results.response.data} />}
      {leaderboardOpen && leaderboard.response?.data && (
        <LeaderboardPanel
          data={leaderboard.response.data}
          onQualify={handleQualifyAgent}
          actionLoading={actionLoading}
        />
      )}
      {exportData && <ExportPanel artifact={exportData} />}
      <footer className="workspace-foot">Research evidence only. Production authority remains isolated.</footer>
    </main>
  );
}
export function ResearchReadPage({ collection }: { collection: ResearchCollection }) {
  return isResearchCollection(collection) ? <CollectionPage key={collection} collection={collection} /> : <main className="workspace"><h1>Unknown Research collection</h1><p>No read was requested.</p></main>;
}
