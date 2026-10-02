import { useEffect, useState } from "react";
import { Meter } from "@cloudflare/kumo";
import { getResearchArenas, type ArenasData, type ShadowEntry } from "../../api/research";
import { Button } from "../../components/Button";
import { Notice } from "../../components/Notice";
import { GridTable, MetricStrip, Panel, SelectField, StatusBadge } from "../../components/primitives";
import { Empty, Shell, short } from "./Registries";
import { MIN_CLOSED_TRADES, MIN_FORWARD_DAYS, submissionBlockers } from "./PromotionRequest";

type Row = { entry: ShadowEntry; pair: string; cohort: string };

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
                { item: "Unresolved risk / ledger incidents", status: "UNAVAILABLE", note: "no per-candidate incident source in Research" },
                { item: "Candidate identity", status: "STABLE", note: `digest ${short(entry.candidate_digest.replace("sha256:", ""), 6)} · no hot retraining` },
                { item: "Restart and recovery", status: "UNAVAILABLE", note: "no recovery proof is recorded for shadow agents" },
                { item: "Fee / slippage sample", status: "UNAVAILABLE", note: "fees are not bound to results (FEES UNKNOWN)" },
                { item: "Regime coverage", status: "UNAVAILABLE", note: "no regime coverage report is produced" },
              ]}
              rowKey={(row) => row.item}
              empty=""
              columns={[
                { label: "Evidence", cell: (row) => row.item },
                { label: "State", cell: (row) => <StatusBadge tone={row.status === "STABLE" ? "good" : "warn"}>{row.status}</StatusBadge> },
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
