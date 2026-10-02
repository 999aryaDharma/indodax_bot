import { useEffect, useState } from "react";
import { Meter } from "@cloudflare/kumo";
import { getResearchArenas, getResearchDetail, type ArenasData, type ResearchItem, type ShadowEntry } from "../../api/research";
import { Button } from "../../components/Button";
import { Notice } from "../../components/Notice";
import { GridTable, MetricStrip, Panel, SelectField, StatusBadge } from "../../components/primitives";
import { Empty, Shell, short } from "./Registries";
import { MIN_CLOSED_TRADES, MIN_FORWARD_DAYS, submissionBlockers } from "./PromotionRequest";

type Row = { entry: ShadowEntry; pair: string; cohort: string };

type Evidence = { item: string; status: string; note: string };

const asList = (value: unknown): unknown[] => (Array.isArray(value) ? value : []);
const asObject = (value: unknown): Record<string, unknown> => (typeof value === "object" && value !== null && !Array.isArray(value) ? (value as Record<string, unknown>) : {});

/** Incident and recovery proof come from the agent's own durable record; absent record means UNAVAILABLE. */
function agentEvidence(agent: ResearchItem | null): Evidence[] {
  if (agent === null) {
    return [
      { item: "Unresolved risk / ledger incidents", status: "UNAVAILABLE", note: "the agent record could not be read" },
      { item: "Restart and recovery", status: "UNAVAILABLE", note: "the agent record could not be read" },
    ];
  }
  const incidents = asList(agent.incident_refs);
  const recoveries = Number(agent.recoveries ?? 0);
  const last = asObject(agent.last_recovery);
  return [
    incidents.length === 0
      ? { item: "Unresolved risk / ledger incidents", status: "STABLE", note: "no incident is recorded on the agent" }
      : { item: "Unresolved risk / ledger incidents", status: "BLOCKED", note: `${incidents.length} recorded: ${incidents.slice(0, 2).map(String).join("; ")}` },
    recoveries > 0
      ? { item: "Restart and recovery", status: "PROVEN", note: `${recoveries} recoveries · last ${String(last.status ?? "—")} at ${String(last.recovered_at ?? "—").slice(0, 19)} UTC${last.cursor ? ` · cursor ${String(last.cursor)}` : ""}` }
      : { item: "Restart and recovery", status: "UNAVAILABLE", note: "no recovery has been run for this agent, so there is no restart proof" },
  ];
}

const rowsOf = (data: ArenasData | null): Row[] =>
  data?.shadow.status === "AVAILABLE"
    ? data.shadow.pairs.flatMap((pair) => pair.cohorts.flatMap((cohort) => cohort.entries.map((entry) => ({ entry, pair: pair.pair, cohort: cohort.cohort_id }))))
    : [];

function Progress({ label, value, max, unit }: { label: string; value: number | null; max: number; unit: string }) {
  return (
    <div className="qualification-progress">
      <div className="qualification-progress__head">
        <span>{label}</span>
        <strong>{value === null ? "UNAVAILABLE" : `${value} ${unit}`}</strong>
        <span className="muted">/ {max} {unit} · both required</span>
      </div>
      <Meter label={label} value={Math.min(value ?? 0, max)} max={max} />
    </div>
  );
}

/** Qualification (frame 25): forward evidence decides who may request promotion; rank has no authority. */
export function QualificationPage({ onNavigate }: { onNavigate?: (path: string) => void }) {
  const [data, setData] = useState<ArenasData | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [agent, setAgent] = useState("");
  const [agentRecord, setAgentRecord] = useState<ResearchItem | null>(null);
  const [tick, setTick] = useState(0);

  useEffect(() => {
    const controller = new AbortController();
    getResearchArenas(controller.signal)
      .then((result) => {
        setData(result);
        setError(null);
      })
      .catch((failure: unknown) => {
        if (!controller.signal.aborted) setError(failure instanceof Error ? failure.message : "Tournament source is unreachable.");
      });
    return () => controller.abort();
  }, [tick]);

  const rows = rowsOf(data);
  const current = rows.find((row) => row.entry.agent_id === agent) ?? rows[0];
  const entry = current?.entry;
  const selectedAgentId = entry?.agent_id;

  useEffect(() => {
    if (!selectedAgentId) return;
    const controller = new AbortController();
    setAgentRecord(null);
    getResearchDetail("agents", selectedAgentId, controller.signal)
      .then((result) => setAgentRecord(result.data))
      .catch(() => setAgentRecord(null));
    return () => controller.abort();
  }, [selectedAgentId, tick]);
  const blockers = entry ? submissionBlockers(entry.forward_days ?? null, entry.closed_trades_count ?? null) : [];
  const eligible = entry !== undefined && blockers.length === 0;

  return (
    <Shell title="Qualification" subtitle="Forward evidence determines eligibility to request promotion; leaderboard rank has no authority." onRefresh={() => setTick((value) => value + 1)} error={error}>
      {data?.shadow.status === "UNAVAILABLE" && (
        <Panel title="Forward evidence">
          <Empty title="Tournament source unavailable" text={data.shadow.reason} />
        </Panel>
      )}
      {data?.shadow.status === "AVAILABLE" && rows.length === 0 && (
        <Panel title="Forward evidence">
          <Empty title="No shadow agent has forward evidence yet" text="Register a candidate and start a shadow agent; evidence accrues per calendar day and per closed trade." />
        </Panel>
      )}
      {entry && current && (
        <>
          <Panel
            title={`${entry.candidate_id} ${entry.candidate_version}`}
            meta={eligible ? "ELIGIBLE TO REQUEST" : "NOT QUALIFIED"}
            actions={<SelectField hideLabel size="sm" label="Shadow agent" value={entry.agent_id} onChange={setAgent} options={rows.map((row) => ({ value: row.entry.agent_id, label: `${row.entry.agent_id} · ${row.pair.toUpperCase().replace("_", "/")}` }))} />}
          >
            <Notice tone={eligible ? "info" : "warn"} role="status">
              <strong>{eligible ? "REQUEST ALLOWED" : "REQUEST BLOCKED"}</strong>
              {eligible ? (
                <p>Both forward minimums are met. Operational evidence below is still reviewed at G0 to G7; qualification here does not activate anything.</p>
              ) : (
                <ul>
                  {blockers.map((text) => (
                    <li key={text}>{text}</li>
                  ))}
                </ul>
              )}
            </Notice>
            <Progress label="Calendar age" value={entry.forward_days ?? null} max={MIN_FORWARD_DAYS} unit="days" />
            <Progress label="Closed trades" value={entry.closed_trades_count ?? null} max={MIN_CLOSED_TRADES} unit="trades" />
          </Panel>
          <Panel title="Operational evidence" meta="Sources that do not exist are UNAVAILABLE, never assumed">
            <GridTable
              rows={[
                agentEvidence(agentRecord)[0],
                { item: "Candidate identity", status: "STABLE", note: `digest ${short(entry.candidate_digest.replace("sha256:", ""), 6)} · no hot retraining` },
                agentEvidence(agentRecord)[1],
                { item: "Fee / slippage sample", status: "UNAVAILABLE", note: "fees are not bound to results (FEES UNKNOWN)" },
                { item: "Regime coverage", status: "UNAVAILABLE", note: "no regime coverage report is produced: no regime producer exists" },
              ]}
              rowKey={(row) => row.item}
              empty=""
              columns={[
                { label: "Evidence", cell: (row) => row.item },
                { label: "State", cell: (row) => <StatusBadge tone={row.status === "STABLE" || row.status === "PROVEN" ? "good" : row.status === "BLOCKED" ? "crit" : "warn"}>{row.status}</StatusBadge> },
                { label: "Note", align: "muted", cell: (row) => row.note },
              ]}
            />
          </Panel>
          <MetricStrip
            label="Tournament standing"
            items={[
              { label: "Cohort rank", value: `#${entry.rank}`, note: `${current.cohort} · ${current.pair.toUpperCase().replace("_", "/")}` },
              { label: "Rank authority", value: "NONE", note: "rank is separate from qualification" },
              { label: "Production eligible", value: "NO", tone: "crit", note: "only Production Main authorizes a release" },
            ]}
          />
          <div className="action-bar">
            <Button variant="primary" size="sm" disabled={!eligible} onClick={() => onNavigate?.("/research/promotions")}>
              Request promotion{eligible ? "" : " · unavailable"}
            </Button>
          </div>
        </>
      )}
    </Shell>
  );
}
