import { useEffect, useMemo, useState, type ReactNode } from "react";
import { Checkbox } from "@cloudflare/kumo";
import { Notice } from "../../components/Notice";
import {
  cancelExperiment,
  exportPromotion,
  getExperimentResults,
  pauseAgent,
  reconcilePortfolioShadow,
  recoverAgent,
  researchIdentity,
  retireAgent,
  recoverExperiment,
  registerAgent,
  runExperiment,
  startAgent,
  transitionCandidate,
  validateExperiment,
  type ResearchItem,
} from "../../api/research";
import { Button } from "../../components/Button";
import { FilterSelect, GridTable, MetricStrip, Panel, StatusBadge } from "../../components/primitives";
import { ExperimentComparePanel } from "./ExperimentCompare";
import { FirstRunGuide } from "./FirstRunGuide";
import { PromotionRequestPanel } from "./PromotionRequest";
import { Empty, Facts, Shell, day, initialSelected, list, obj, short, statusBadge, str, useCollection, useDetail } from "./Registries";

/** Runs one research action and reports its outcome in text, then reloads the lists. */
function useAction(reload: () => void) {
  const [message, setMessage] = useState<string | null>(initialSelected);
  const [busy, setBusy] = useState(false);
  const run = async (label: string, action: () => Promise<unknown>, describe?: (result: unknown) => string | null) => {
    setBusy(true);
    setMessage(null);
    try {
      const result = await action();
      setMessage(describe?.(result) ?? `${label}: done.`);
      reload();
    } catch (error) {
      setMessage(`${label} failed: ${error instanceof Error ? error.message : "unknown error"}`);
    } finally {
      setBusy(false);
    }
  };
  return { message, busy, run };
}

// Recovery only takes over an expired lease: a RUNNING record after the call means a live worker owns it.
function resumeOutcome(result: unknown): string | null {
  const status = str(obj(obj(result).data).status);
  return status === "RUNNING" ? "Resume: a worker still holds the lease, nothing was resumed." : null;
}

function ActionBar({ children, message }: { children: ReactNode; message: string | null }) {
  return (
    <>
      <div className="action-bar">{children}</div>
      {message && (
        <Notice tone="info" role="status">
          <p>{message}</p>
        </Notice>
      )}
    </>
  );
}

const forwardOf = (item: ResearchItem | undefined, key: "forward_days" | "closed_trades") =>
  item && item[key] != null ? String(item[key]) : "—";

// ---------------------------------------------------------------------------------------------
// Candidates
// ---------------------------------------------------------------------------------------------
export function CandidatesPage() {
  const candidates = useCollection("candidates");
  const agents = useCollection("agents");
  const pipelines = useCollection("pipelines");
  const strategies = useCollection("strategies");
  const [selectedId, setSelectedId] = useState<string | null>(initialSelected);
  const reload = () => [candidates, agents, pipelines, strategies].forEach((state) => state.reload());
  const action = useAction(reload);
  const rows = candidates.data?.data.items ?? [];
  const found = rows.find((row) => researchIdentity(row) === selectedId);
  const fetched = useDetail("candidates", selectedId, found !== undefined);
  const selected = found ?? fetched ?? rows[0];
  const manifest = obj(selected?.manifest);

  const familyOf = useMemo(() => {
    const strategyFamily = new Map(
      (strategies.data?.data.items ?? []).map((s) => [str(obj(s.manifest).strategy_id), str(obj(s.manifest).family)]),
    );
    const pipelineFamily = new Map(
      (pipelines.data?.data.items ?? []).map((p) => [
        str(obj(p.manifest).pipeline_id),
        list(obj(p.manifest).component_refs)
          .map((ref) => strategyFamily.get(str(obj(ref).id)) ?? "")
          .filter(Boolean)
          .join(" + "),
      ]),
    );
    return (candidate: ResearchItem) => (pipelineFamily.get(str(obj(candidate.pipeline_ref).id)) ?? "").replaceAll("_", " ") || "—";
  }, [pipelines.data, strategies.data]);
  const agentFor = (candidate: ResearchItem | undefined) =>
    (agents.data?.data.items ?? []).find((agent) => str(agent.candidate_id) === str(candidate?.candidate_id));

  return (
    <Shell title="Candidates" subtitle="Freeze reviewed evidence into an immutable candidate; Research cannot authorize live execution." onRefresh={reload} error={candidates.error}>
      <MetricStrip
        label="Selected candidate"
        items={[
          { label: "Selected", value: str(selected?.candidate_id) || "—" },
          { label: "State", value: str(selected?.status).replaceAll("_", " ") || "—" },
          { label: "Source run", value: str(obj(manifest.completed_experiment_ref).id) || "—" },
          { label: "Version", value: selected ? `Immutable ${str(selected.version)}` : "—" },
        ]}
      />
      <Panel title="Candidate registry" meta={`${rows.length} shown`}>
        {rows.length === 0 ? (
          <Empty title="No candidates" text="A candidate is frozen from a completed experiment. Nothing has been frozen in this Research registry yet." />
        ) : (
          <GridTable
            rows={rows}
            rowKey={researchIdentity}
            empty=""
            onRowClick={(row) => setSelectedId(researchIdentity(row))}
            rowClass={(row) => (researchIdentity(row) === researchIdentity(selected) ? "is-current" : undefined)}
            columns={[
              { label: "Candidate", align: "mono", cell: (row) => str(row.candidate_id) },
              { label: "Family", cell: (row) => familyOf(row) },
              { label: "Source experiment", align: "mono", cell: (row) => str(obj(obj(row.manifest).completed_experiment_ref).id) },
              { label: "State", cell: (row) => statusBadge(str(row.status)) },
              { label: "Forward age", align: "num", cell: (row) => forwardOf(agentFor(row), "forward_days") },
              { label: "Closed trades", align: "num", cell: (row) => forwardOf(agentFor(row), "closed_trades") },
              {
                label: "Qualification",
                cell: (row) => {
                  const agent = agentFor(row);
                  return agent ? (agent.is_qualified ? <StatusBadge tone="good">QUALIFIED</StatusBadge> : <StatusBadge tone="warn">NOT QUALIFIED</StatusBadge>) : <span className="muted">NOT STARTED</span>;
                },
              },
            ]}
          />
        )}
      </Panel>
      {selected && (
        <>
          <div className="risk-mid">
            <Panel title={str(selected.candidate_id)} meta="Frozen · immutable snapshot · writes blocked">
              <Facts
                rows={[
                  ["Candidate digest", short(selected.candidate_digest)],
                  ["Pipeline", `${str(obj(selected.pipeline_ref).id)} · ${short(obj(selected.pipeline_ref).sha256, 4)}`],
                  ["Runtime plan", `${str(obj(selected.runtime_plan_ref).id)} · ${short(obj(selected.runtime_plan_ref).sha256, 4)}`],
                  ["Strategy / model hashes", `${list(manifest.strategy_hashes).length} / ${list(manifest.model_hashes).length}`],
                  ["Feature schema", short(manifest.ordered_feature_schema_hash)],
                  ["Universe", list(manifest.universe).join(", ").toUpperCase()],
                  ["Timeframe", str(manifest.timeframe).toUpperCase()],
                  ["Risk policy", `${str(obj(manifest.risk_policy_ref).id)} ${str(obj(manifest.risk_policy_ref).version)}`],
                ]}
              />
            </Panel>
            <Panel title="Review evidence">
              <Facts
                rows={[
                  ["Backtest", `${str(obj(manifest.completed_experiment_ref).id)} · ${short(obj(manifest.completed_experiment_ref).sha256, 4)}`],
                  ["Agent", agentFor(selected) ? `${str(agentFor(selected)?.agent_id)} · isolated wallet` : "none registered"],
                  ["Qualification", agentFor(selected)?.is_qualified ? "QUALIFIED" : "NOT QUALIFIED"],
                ]}
              />
              <p className="panel-note panel-note--pad">
                Retraining or parameter changes create a new candidate version and a new forward agent. Prior evidence stays attached to this identity. Qualification is decided by the backend, never by this page.
              </p>
            </Panel>
          </div>
          <ActionBar message={action.message}>
            <span className="muted">Allowed: inspect evidence, register an isolated shadow agent, request promotion after qualification.</span>
            <Button variant="secondary" size="sm" disabled={action.busy} onClick={() => void action.run("Admit to shadow", () => transitionCandidate(str(selected.candidate_id), "ADMIT_TO_SHADOW"))}>Admit to shadow</Button>
            {!agentFor(selected) && str(selected.status) === "SHADOW_REGISTER" && (
              <Button variant="secondary" size="sm" disabled={action.busy} onClick={() => void action.run("Run as shadow agent", async () => {
                const pair = String(list(manifest.universe)[0] ?? "");
                const agentId = `agent-${str(selected.candidate_id).replace(/^cand_/, "")}`;
                await registerAgent({
                  agent_id: agentId, candidate_id: str(selected.candidate_id), candidate_version: str(selected.version),
                  pair, interval: str(manifest.timeframe), initial_virtual_cash: "500000", cohort_id: `cohort-console-${pair}`,
                });
                return startAgent(agentId);
              })}>Run as shadow agent</Button>
            )}
            <Button variant="secondary" size="sm" disabled={action.busy} onClick={() => void action.run("Graduate to tournament", () => transitionCandidate(str(selected.candidate_id), "GRADUATE_TO_TOURNAMENT"))}>Graduate to tournament</Button>
            <Button variant="secondary" size="sm" disabled={action.busy} onClick={() => void action.run("Retire candidate", () => transitionCandidate(str(selected.candidate_id), "RETIRE"))}>Retire</Button>
          </ActionBar>
        </>
      )}
    </Shell>
  );
}

// ---------------------------------------------------------------------------------------------
// Agents
// ---------------------------------------------------------------------------------------------
export function AgentsResearchPage() {
  const agents = useCollection("agents");
  const [selectedId, setSelectedId] = useState<string | null>(initialSelected);
  const action = useAction(agents.reload);
  const rows = agents.data?.data.items ?? [];
  const currentId = selectedId ?? (rows[0] ? researchIdentity(rows[0]) : null);
  const found = rows.find((row) => researchIdentity(row) === currentId);
  // Always fetched: only the detail carries the agent's performance, fills and gate calls.
  const fetched = useDetail("agents", currentId, false);
  const selected = fetched ?? found;
  const id = str(selected?.agent_id);
  const performance = obj(selected?.performance);
  const activity = obj(selected?.activity);
  const fills = list(activity.fills).map(obj);
  const gates = list(activity.gate_decisions).map(obj);
  const pct = (value: unknown) => (value == null || value === "" ? "—" : `${(Number(value) * 100).toFixed(2)}%`);

  return (
    <Shell title="Agents" subtitle="Isolated forward-shadow agents: each owns its own virtual wallet, orders, ledger and risk state. No venue order authority." onRefresh={agents.reload} error={agents.error}>
      <MetricStrip
        label="Selected agent"
        items={[
          { label: "Agent", value: id || "—" },
          { label: "State", value: str(selected?.status) || "—", tone: selected?.status === "RUNNING" ? "good" : undefined },
          { label: "Virtual capital", value: selected ? `Rp ${Number(str(selected.initial_cash)).toLocaleString("en-US")}` : "—" },
          { label: "Cohort", value: str(selected?.cohort_id) || "—" },
          { label: "Venue", value: str(selected?.venue_name) || "—", note: "simulated" },
        ]}
      />
      <Panel title="Shadow agents" meta={`${rows.length} shown`}>
        {rows.length === 0 ? (
          <Empty title="No agents registered" text="Register a shadow agent from a candidate to start forward evidence." />
        ) : (
          <GridTable
            rows={rows}
            rowKey={researchIdentity}
            empty=""
            onRowClick={(row) => setSelectedId(researchIdentity(row))}
            rowClass={(row) => (researchIdentity(row) === currentId ? "is-current" : undefined)}
            columns={[
              { label: "Agent", align: "mono", cell: (row) => str(row.agent_id) },
              { label: "Candidate", align: "mono", cell: (row) => str(row.candidate_id) },
              { label: "Cohort", cell: (row) => str(row.cohort_id) || "—" },
              { label: "Namespace", align: "mono", cell: (row) => str(row.namespace) },
              { label: "State", cell: (row) => statusBadge(str(row.status)) },
              { label: "Qualified", cell: (row) => (row.is_qualified ? <StatusBadge tone="good">YES</StatusBadge> : <StatusBadge tone="warn">NO</StatusBadge>) },
            ]}
          />
        )}
      </Panel>
      {selected && (
        <>
          <div className="risk-mid">
            <Panel title="Virtual wallet & ledger">
              <Facts
                rows={[
                  ["Initial virtual cash", `Rp ${Number(str(selected.initial_cash)).toLocaleString("en-US")}`],
                  ["Namespace", str(selected.namespace)],
                  ["Ledger / orders / risk", "isolated per agent"],
                  ["Venue", str(selected.venue_name)],
                ]}
              />
              <p className="panel-note panel-note--pad">This wallet, its positions, orders, fills and risk state belong only to {id}.</p>
            </Panel>
            <Panel title="Feed, cursor & recovery">
              <Facts
                rows={[
                  ["Candidate", str(selected.candidate_id)],
                  ["Candidate digest", short(selected.candidate_digest)],
                  ["Event cursor", str(selected.cursor) || "none yet"],
                  ["Coverage gap", str(selected.coverage_gap) || "none reported"],
                  ["Incidents", `${list(selected.incident_refs).length} unresolved`],
                ]}
              />
              <p className="panel-note panel-note--pad">Restart keeps the same immutable candidate and resumes from the durable market-event cursor.</p>
            </Panel>
          </div>
          <Panel title="Forward performance" meta="warmup replay excluded · taker fees since 2026-12-08 12:07 UTC · no slippage">
            {Object.keys(performance).length === 0 ? (
              <div className="panel-body"><p>{selected.performance === undefined ? "Loading…" : "No forward bar yet: nothing to measure."}</p></div>
            ) : (
              <Facts
                rows={[
                  ["Return since start", pct(performance.net_return)],
                  ["Max drawdown", pct(performance.max_drawdown)],
                  ["Closed forward trades", str(performance.closed_trades_count)],
                  ["Win rate", performance.win_rate == null ? "— (no closed trade)" : pct(performance.win_rate)],
                  ["Forward days", str(performance.forward_days)],
                  ["Held now", `${str(activity.held_qty) || "0"} (base units)`],
                ]}
              />
            )}
          </Panel>
          <Panel title="Virtual fills" meta={`${fills.length} newest of ${str(activity.fills_total) || 0}`}>
            {fills.length === 0 ? (
              <Empty title="No fill yet" text="The agent has not bought or sold. Entries appear here when its strategy (and gate) says so." />
            ) : (
              <GridTable
                rows={fills}
                rowKey={(row) => `${str(row.at)}-${str(row.side)}-${str(row.qty)}`}
                empty=""
                columns={[
                  { label: "Bar (UTC)", align: "mono", cell: (row) => str(row.at).slice(0, 16).replace("T", " ") },
                  { label: "Side", cell: (row) => statusBadge(str(row.side)) },
                  { label: "Qty", align: "mono", cell: (row) => str(row.qty) },
                  { label: "Price", align: "mono", cell: (row) => `Rp ${Number(str(row.price)).toLocaleString("en-US", { maximumFractionDigits: 0 })}` },
                  { label: "Fee", align: "mono", cell: (row) => `Rp ${Number(str(row.fee)).toLocaleString("en-US")}` },
                  { label: "Gross PnL", align: "mono", cell: (row) => (row.gross_pnl == null ? "—" : `Rp ${Number(str(row.gross_pnl)).toLocaleString("en-US", { maximumFractionDigits: 0 })}`) },
                  { label: "Phase", cell: (row) => (row.phase === "WARMUP" ? <StatusBadge tone="warn">WARMUP (not counted)</StatusBadge> : <StatusBadge tone="good">FORWARD</StatusBadge>) },
                ]}
              />
            )}
          </Panel>
          {gates.length > 0 && (
            <Panel title="Model gate decisions" meta={`${gates.length} newest`}>
              <GridTable
                rows={gates}
                rowKey={(row) => `${str(row.event_id)}-${str(row.gate)}`}
                empty=""
                columns={[
                  { label: "Bar (UTC)", align: "mono", cell: (row) => str(row.decision_ts).slice(0, 16).replace("T", " ") },
                  { label: "Result", cell: (row) => (row.passed ? <StatusBadge tone="good">PASSED</StatusBadge> : <StatusBadge tone="warn">VETOED</StatusBadge>) },
                  { label: "Probability", align: "mono", cell: (row) => (row.probability == null ? "—" : Number(row.probability).toFixed(3)) },
                  { label: "Threshold", align: "mono", cell: (row) => (row.threshold == null ? "—" : Number(row.threshold).toFixed(3)) },
                  { label: "Reason", cell: (row) => str(row.reason) },
                ]}
              />
            </Panel>
          )}
          <Panel title="Qualification evidence" actions={selected.is_qualified ? <StatusBadge tone="good">QUALIFIED</StatusBadge> : <StatusBadge tone="warn">NOT QUALIFIED</StatusBadge>}>
            <div className="panel-body">
              <p>Qualification is decided by the backend from forward age, closed trades and clean operations. Rank and production eligibility are different things.</p>
            </div>
          </Panel>
          <ActionBar message={action.message}>
            <Button variant="primary" size="sm" disabled={action.busy} onClick={() => void action.run("Start agent", () => startAgent(id))}>Start agent</Button>
            <Button variant="secondary" size="sm" disabled={action.busy} onClick={() => void action.run("Pause agent", () => pauseAgent(id))}>Pause agent</Button>
            <Button variant="secondary" size="sm" disabled={action.busy} onClick={() => void action.run("Recover agent", () => recoverAgent(id))}>Recover</Button>
            <Button variant="secondary" size="sm" disabled={action.busy} onClick={() => void action.run("Retire agent", () => retireAgent(id))}>Retire</Button>
          </ActionBar>
        </>
      )}
    </Shell>
  );
}

// ---------------------------------------------------------------------------------------------
// Portfolio shadow
// ---------------------------------------------------------------------------------------------
export function PortfolioShadowPage() {
  const runs = useCollection("portfolio-shadow");
  const [selectedId, setSelectedId] = useState<string | null>(initialSelected);
  const action = useAction(runs.reload);
  const rows = runs.data?.data.items ?? [];
  const found = rows.find((row) => researchIdentity(row) === selectedId);
  const fetched = useDetail("portfolio-shadow", selectedId, found !== undefined);
  const selected = found ?? fetched ?? rows[0];
  const money = (value: unknown) => (value == null ? "—" : `Rp ${Number(str(value)).toLocaleString("en-US")}`);

  return (
    <Shell title="Portfolio Shadow" subtitle="Selected candidates share one simulated portfolio and one capital pool. This is different from the Tournament, where each agent owns its own wallet." onRefresh={runs.reload} error={runs.error}>
      <div className="contrast-note" role="note">
        <div>
          <strong>Tournament</strong>
          <p>Agent A → Wallet A · Agent B → Wallet B. Compares agents.</p>
        </div>
        <div>
          <strong>Portfolio Shadow</strong>
          <p>Selected candidates → one allocator → shared capital. Tests combining candidates.</p>
        </div>
      </div>
      <Panel title="Portfolio shadow runs" meta={`${rows.length} shown`}>
        {rows.length === 0 ? (
          <Empty title="No portfolio shadow runs" text="Start a run from a set of candidates to simulate shared-capital allocation." />
        ) : (
          <GridTable
            rows={rows}
            rowKey={researchIdentity}
            empty=""
            onRowClick={(row) => setSelectedId(researchIdentity(row))}
            rowClass={(row) => (researchIdentity(row) === researchIdentity(selected) ? "is-current" : undefined)}
            columns={[
              { label: "Run", align: "mono", cell: (row) => str(row.run_id) },
              { label: "Manifest", align: "mono", cell: (row) => str(row.manifest_id) },
              { label: "Candidates", align: "num", cell: (row) => list(row.candidate_set).length },
              { label: "Cash", align: "num", cell: (row) => money(row.cash_balance) },
              { label: "Reserved", align: "num", cell: (row) => money(row.reserved_cash) },
              { label: "Realized P&L", align: "num", cell: (row) => money(row.realized_pnl) },
              { label: "State", cell: (row) => statusBadge(str(row.status)) },
            ]}
          />
        )}
      </Panel>
      {selected && (
        <>
          <Panel title={str(selected.run_id)} meta="Shared simulated portfolio">
            <Facts
              rows={[
                ["Namespace", str(selected.namespace_id)],
                ["Candidate set", list(selected.candidate_set).map(String).join(", ")],
                ["Available cash", money(selected.available_cash)],
                ["Reserved cash", money(selected.reserved_cash)],
                ["Revision", str(selected.revision)],
                ["Qualified", selected.is_qualified ? "YES" : "NO"],
              ]}
            />
          </Panel>
          <ActionBar message={action.message}>
            <Button variant="primary" size="sm" disabled={action.busy} onClick={() => void action.run("Reconcile shadow", () => reconcilePortfolioShadow(str(selected.run_id)))}>Reconcile shadow</Button>
          </ActionBar>
        </>
      )}
    </Shell>
  );
}

// ---------------------------------------------------------------------------------------------
// Promotions
// ---------------------------------------------------------------------------------------------
export function PromotionsPage() {
  const requests = useCollection("promotions");
  const [selectedId, setSelectedId] = useState<string | null>(initialSelected);
  const action = useAction(requests.reload);
  const rows = requests.data?.data.items ?? [];
  const found = rows.find((row) => researchIdentity(row) === selectedId);
  const fetched = useDetail("promotions", selectedId, found !== undefined);
  const selected = found ?? fetched ?? rows[0];

  return (
    <Shell title="Promotion Requests" subtitle="Research can only request promotion. Production governance decides; this page cannot deploy anything." onRefresh={requests.reload} error={requests.error}>
      <Notice tone="warn" role="note">
        <strong>A request is not an authorization.</strong>
        <p>Qualification gates G0 to G7 and an independent review sit between a request and Production. Exporting the governance artifact does not bypass them.</p>
      </Notice>
      <PromotionRequestPanel onSubmitted={requests.reload} />
      <Panel title="Requests" meta={`${rows.length} shown`}>
        {rows.length === 0 ? (
          <Empty title="No promotion requests" text="A request is created for a qualified candidate and then reviewed outside Research." />
        ) : (
          <GridTable
            rows={rows}
            rowKey={researchIdentity}
            empty=""
            onRowClick={(row) => setSelectedId(researchIdentity(row))}
            rowClass={(row) => (researchIdentity(row) === researchIdentity(selected) ? "is-current" : undefined)}
            columns={[
              { label: "Request", align: "mono", cell: (row) => str(row.request_id) },
              { label: "Candidate", align: "mono", cell: (row) => `${str(row.candidate_id)} ${str(row.candidate_version)}` },
              { label: "Requested by", cell: (row) => str(row.actor) },
              { label: "Created (UTC)", align: "mono", cell: (row) => str(row.created_at_utc).slice(0, 16).replace("T", " ") },
              { label: "Status", cell: (row) => statusBadge(str(row.status)) },
            ]}
          />
        )}
      </Panel>
      {selected && (
        <>
          <Panel title={str(selected.request_id)} meta="Evidence bound to this request">
            <Facts
              rows={[
                ["Candidate digest", short(selected.candidate_digest)],
                ["Request digest", short(selected.request_digest)],
                ["Evidence references", `${list(selected.evidence_refs).length} attached`],
                ["Status", str(selected.status).replaceAll("_", " ")],
              ]}
            />
          </Panel>
          <ActionBar message={action.message}>
            <Button variant="primary" size="sm" disabled={action.busy} onClick={() => void action.run("Export governance artifact", () => exportPromotion(str(selected.request_id)))}>
              Export governance artifact
            </Button>
          </ActionBar>
        </>
      )}
    </Shell>
  );
}

// ---------------------------------------------------------------------------------------------
// Experiments
// ---------------------------------------------------------------------------------------------
const EXPERIMENT_FILTERS = ["ALL", "SUCCESS", "FAILED", "CANCELLED", "RUNNING", "DRAFT"];

export function ExperimentsPage() {
  const experiments = useCollection("experiments");
  const [selectedId, setSelectedId] = useState<string | null>(initialSelected);
  const [filter, setFilter] = useState("ALL");
  const [compareIds, setCompareIds] = useState<string[]>([]);
  const [comparing, setComparing] = useState(false);
  const action = useAction(experiments.reload);
  const all = experiments.data?.data.items ?? [];
  const rows = all.filter((row) => filter === "ALL" || str(row.status) === filter);
  const inFlight = all.some((row) => ["QUEUED", "RUNNING"].includes(str(row.status)));
  useEffect(() => {
    if (!inFlight) return undefined;
    // A replay takes minutes and finishes on the server on its own: follow it without a manual refresh.
    const timer = window.setInterval(experiments.reload, 5000);
    return () => window.clearInterval(timer);
  }, [inFlight, experiments.reload]);
  const found = all.find((row) => researchIdentity(row) === selectedId);
  const fetched = useDetail("experiments", selectedId, found !== undefined);
  const selected = found ?? fetched ?? rows[0];
  const manifest = obj(selected?.manifest);
  const result = obj(selected?.result);
  const history = list(selected?.history).map(obj);
  const id = str(selected?.experiment_id);
  const trades = (item: ResearchItem) => list(obj(item.result).children).reduce<number>((n, child) => n + list(obj(child).order_ids).length, 0);

  return (
    <Shell title="Experiments" subtitle="Immutable runs connect one dataset, pipeline, cost policy and result artifact." onRefresh={experiments.reload} error={experiments.error}>
      <MetricStrip
        label="Selected experiment"
        items={[
          { label: "Selected", value: id || "—" },
          { label: "Lifecycle", value: str(selected?.status) || "—", tone: selected?.status === "SUCCESS" ? "good" : selected?.status === "FAILED" ? "crit" : undefined },
          { label: "Dataset", value: str(obj(manifest.dataset_ref).id) || "—" },
          { label: "Result", value: result.result_digest ? "Immutable artifact" : "No result yet" },
        ]}
      />
      <Panel
        title="Recent experiments"
        meta={`${rows.length} of ${all.length}`}
        actions={<FilterSelect label="State" value={filter} options={EXPERIMENT_FILTERS} onChange={setFilter} />}
      >
        {all.length === 0 ? (
          <>
            <Empty title="No experiments yet" text="Create an experiment from the Workbench or clone an existing one." />
            <FirstRunGuide />
          </>
        ) : (
          <GridTable
            rows={rows}
            rowKey={researchIdentity}
            empty="No experiments in this state."
            onRowClick={(row) => setSelectedId(researchIdentity(row))}
            rowClass={(row) => (researchIdentity(row) === researchIdentity(selected) ? "is-current" : undefined)}
            columns={[
              {
                label: "Compare",
                cell: (row) => (
                  <span onClick={(event) => event.stopPropagation()}>
                  <Checkbox
                    aria-label={`Compare ${str(row.experiment_id)}`}
                    disabled={row.status !== "SUCCESS" || (!compareIds.includes(str(row.experiment_id)) && compareIds.length >= 4)}
                    checked={compareIds.includes(str(row.experiment_id))}
                    onCheckedChange={(checked) => {
                      const key = str(row.experiment_id);
                      setComparing(false);
                      setCompareIds((current) => (checked ? [...current, key] : current.filter((value) => value !== key)));
                    }}
                  />
                  </span>
                ),
              },
              { label: "Experiment", align: "mono", cell: (row) => str(row.experiment_id) },
              { label: "Pipeline", align: "mono", cell: (row) => str(obj(obj(row.manifest).pipeline_ref).id) },
              { label: "Dataset", align: "mono", cell: (row) => str(obj(obj(row.manifest).dataset_ref).id) },
              { label: "State", cell: (row) => statusBadge(str(row.status)) },
              { label: "Started (UTC)", align: "mono", cell: (row) => str(obj(list(row.history)[0]).at).slice(0, 16).replace("T", " ") || "—" },
              { label: "Trades", align: "num", cell: (row) => (row.result ? trades(row) : "—") },
            ]}
          />
        )}
      </Panel>
      <div className="action-bar">
        <span className="muted">Select two to four finished experiments to compare reproducibility; no winner is chosen.</span>
        <Button variant="secondary" size="sm" disabled={compareIds.length < 2} onClick={() => setComparing(true)}>
          Compare selected ({compareIds.length})
        </Button>
      </div>
      {comparing && compareIds.length >= 2 && <ExperimentComparePanel ids={compareIds} onClose={() => setComparing(false)} />}
      {selected && (
        <>
          <div className="risk-mid">
            <Panel title={id}>
              <Facts
                rows={[
                  ["Pipeline", `${str(obj(manifest.pipeline_ref).id)} ${str(obj(manifest.pipeline_ref).version)}`],
                  ["Dataset", `${str(obj(manifest.dataset_ref).id)} ${str(obj(manifest.dataset_ref).version)}`],
                  ["Cost / fill policy", `policy ${str(manifest.policy_version)}`],
                  ["Seed", str(manifest.seed)],
                  ["Pairs", list(manifest.pairs).join(", ").toUpperCase()],
                  ["Virtual cash", `Rp ${Number(str(manifest.capital)).toLocaleString("en-US")}`],
                  ["Plan digest", short(selected.plan_digest)],
                ]}
              />
            </Panel>
            <Panel title="Job timeline & evidence">
              <ol className="timeline">
                {history.map((entry, index) => (
                  <li key={`${str(entry.at)}-${index}`}>
                    <i aria-hidden="true" />
                    <span className="mono">{str(entry.at).slice(11, 19)} UTC</span>
                    <strong>{str(entry.status)}</strong>
                    <small>{str(entry.reason).replaceAll("_", " ")}</small>
                  </li>
                ))}
              </ol>
              <Facts
                rows={[
                  ["Result digest", short(result.result_digest)],
                  ["Artifact", short(result.artifact_sha256)],
                  ["Job", str(selected.job_id) || "—"],
                  ...(selected.error_message ? ([["Error", str(selected.error_message)]] as [string, ReactNode][]) : []),
                ]}
              />
            </Panel>
          </div>
          <ActionBar message={action.message}>
            <span className="muted">Completed configuration cannot be edited. Changing it means a new experiment.</span>
            <Button variant="secondary" size="sm" disabled={action.busy} onClick={() => void action.run("Validate", () => validateExperiment(id))}>Validate</Button>
            <Button variant="primary" size="sm" disabled={action.busy} onClick={() => void action.run("Run", () => runExperiment(id))}>Run</Button>
            {str(selected.status) === "RUNNING" && (
              <Button variant="secondary" size="sm" disabled={action.busy} onClick={() => void action.run("Resume", () => recoverExperiment(id), resumeOutcome)}>Resume</Button>
            )}
            <Button variant="secondary" size="sm" disabled={action.busy} onClick={() => void action.run("Cancel", () => cancelExperiment(id))}>Cancel</Button>
            <Button variant="secondary" size="sm" disabled={action.busy} onClick={() => void action.run("Load results", () => getExperimentResults(id))}>Reload results</Button>
          </ActionBar>
        </>
      )}
    </Shell>
  );
}

// ---------------------------------------------------------------------------------------------
// Backtests
// ---------------------------------------------------------------------------------------------
type Metric = { value: string | null; status: string; reason: string | null };
const metricOf = (row: ResearchItem, key: string): Metric | undefined => {
  const value = obj(row.performance)[key];
  return value && typeof value === "object" ? (value as Metric) : undefined;
};
/** A gross metric as text; when the API could not compute it the reason is the tooltip, never a guess. */
function MetricCell({ row, name, kind }: { row: ResearchItem; name: string; kind: "percent" | "money" | "ratio" }) {
  const metric = metricOf(row, name);
  if (!metric || metric.value === null) {
    const why = metric?.reason ?? (name.startsWith("net") ? metricOf(row, "fees")?.reason : null) ?? str(obj(row.performance).reason);
    return <span title={why ?? "UNAVAILABLE"}>UNAVAILABLE</span>;
  }
  const n = Number(metric.value);
  const mark = metric.status === "ESTIMATED" ? "≈ " : "";
  const text =
    kind === "percent"
      ? `${n >= 0 && name.endsWith("return") ? "+" : ""}${(n * 100).toFixed(2)}%`
      : kind === "ratio"
        ? n.toFixed(2)
        : `${n >= 0 ? "+" : "−"}${Math.abs(n).toLocaleString("en-US", { maximumFractionDigits: 0 })}`;
  return <span title={metric.reason ?? undefined}>{mark}{text}</span>;
}

export function BacktestsPage() {
  const experiments = useCollection("backtests");
  const rows = experiments.data?.data.items ?? [];

  return (
    <Shell title="Backtest Results" subtitle="Finished experiments and their result artifacts. Metrics are gross, computed from closed trades." onRefresh={experiments.reload} error={experiments.error}>
      <Panel title="Finished runs" meta={`${rows.length} shown`}>
        {rows.length === 0 ? (
          <Empty title="No finished backtests" text="A backtest is a finished experiment with a published result artifact." />
        ) : (
          <GridTable
            rows={rows}
            rowKey={researchIdentity}
            empty=""
            columns={[
              { label: "Experiment", align: "mono", cell: (row) => str(row.experiment_id) },
              { label: "Pipeline", align: "mono", cell: (row) => str(obj(obj(row.manifest).pipeline_ref).id) },
              { label: "Dataset", align: "mono", cell: (row) => str(obj(obj(row.manifest).dataset_ref).id) },
              { label: "Started (UTC)", align: "mono", cell: (row) => day(obj(list(row.history)[0]).at) },
              { label: "Orders", align: "num", cell: (row) => list(obj(row.result).children).reduce<number>((n, child) => n + list(obj(child).order_ids).length, 0) },
              { label: "Closed trades", align: "num", cell: (row) => str(obj(row.performance).closed_trades) },
              { label: "Gross P&L", align: "num", cell: (row) => <MetricCell row={row} name="gross_pnl" kind="money" /> },
              { label: "Gross return", align: "num", cell: (row) => <MetricCell row={row} name="gross_return" kind="percent" /> },
              { label: "Net return", align: "num", cell: (row) => <MetricCell row={row} name="net_return" kind="percent" /> },
              { label: "Max drawdown", align: "num", cell: (row) => <MetricCell row={row} name="max_drawdown" kind="percent" /> },
              { label: "Win rate", align: "num", cell: (row) => <MetricCell row={row} name="win_rate" kind="percent" /> },
              { label: "Profit factor", align: "num", cell: (row) => <MetricCell row={row} name="profit_factor" kind="ratio" /> },
              { label: "Sharpe (gross)", align: "num", cell: (row) => <MetricCell row={row} name="sharpe" kind="ratio" /> },
              { label: "Result", align: "mono", cell: (row) => short(obj(row.result).result_digest, 4) },
              { label: "Status", cell: (row) => statusBadge(str(row.status)) },
            ]}
          />
        )}
        <p className="panel-note panel-note--pad">
          Gross figures are exact. Net return appears only when the fee schedule in force is evidence-verified, and then it is marked ≈ because one fee schedule is applied to every fill; until then it is UNAVAILABLE and the tooltip names the blocker. Sharpe is gross: the annualized ratio of daily realized returns over the experiment window, UNAVAILABLE for a window under 30 days, for runs recorded before bar times were kept, or with no variance. Nothing is estimated here; drawdown is measured on the realized-equity curve of closed trades.
        </p>
      </Panel>
    </Shell>
  );
}
