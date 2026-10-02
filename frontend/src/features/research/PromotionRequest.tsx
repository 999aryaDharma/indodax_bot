import { useState } from "react";
import { submitPromotion, type ResearchItem } from "../../api/research";
import { Button } from "../../components/Button";
import { Panel } from "../../components/primitives";
import { Empty, Facts, list, obj, short, str, useCollection } from "./Registries";

/** Forward evidence a candidate needs before Research may ask Production governance to review it. */
export const MIN_FORWARD_DAYS = 90;
export const MIN_CLOSED_TRADES = 100;

const num = (value: unknown): number | null => (typeof value === "number" && Number.isFinite(value) ? value : null);

export function submissionBlockers(forwardDays: number | null, closedTrades: number | null): string[] {
  const blockers: string[] = [];
  if (forwardDays === null) blockers.push("Forward days are UNAVAILABLE for this candidate.");
  else if (forwardDays < MIN_FORWARD_DAYS) blockers.push(`Forward evidence is ${forwardDays} of ${MIN_FORWARD_DAYS} days.`);
  if (closedTrades === null) blockers.push("Closed forward trades are UNAVAILABLE for this candidate.");
  else if (closedTrades < MIN_CLOSED_TRADES) blockers.push(`${closedTrades} of ${MIN_CLOSED_TRADES} closed forward trades.`);
  return blockers;
}

const GATES = [
  ["G0", "Scope and authority frozen"],
  ["G1", "Data and feature integrity"],
  ["G2", "Backtest reproducibility"],
  ["G3", "Forward shadow evidence"],
  ["G4", "Risk and cost review"],
  ["G5", "Independent review"],
  ["G6", "Operator approval"],
  ["G7", "Controlled production enablement"],
];

export function PromotionRequestPanel({ onSubmitted }: { onSubmitted: () => void }) {
  const candidates = useCollection("candidates");
  const rows = candidates.data?.data.items ?? [];
  const [pick, setPick] = useState("");
  const [reason, setReason] = useState("");
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState<string | null>(null);
  const candidate: ResearchItem | undefined = rows.find((row) => str(row.id) === pick) ?? rows[0];

  if (rows.length === 0) {
    return (
      <Panel title="New promotion request" meta="No candidates">
        <Empty title="No candidate to promote" text="Register a candidate from a completed experiment, then collect forward evidence in a shadow agent." />
      </Panel>
    );
  }

  const manifest = obj(candidate?.manifest);
  const evidence = [manifest.completed_experiment_ref, manifest.pipeline_ref, manifest.runtime_plan_ref].filter(
    (ref) => ref && typeof ref === "object",
  ) as Record<string, unknown>[];
  const blockers = submissionBlockers(num(candidate?.forward_days), num(candidate?.closed_trades));
  const ready = blockers.length === 0 && reason.trim().length > 0;
  const candidateRef = {
    kind: "candidate",
    id: str(candidate?.candidate_id),
    version: str(candidate?.version),
    sha256: str(candidate?.candidate_digest ?? candidate?.digest),
    schema_version: "v1",
  };

  const submit = async () => {
    setBusy(true);
    setMessage(null);
    try {
      await submitPromotion({ candidate_ref: candidateRef, evidence_refs: evidence, reason: reason.trim() });
      setMessage("Promotion request recorded. It is a request, not an authorization.");
      setReason("");
      onSubmitted();
    } catch (error) {
      setMessage(`Submit failed: ${error instanceof Error ? error.message : "unknown error"}`);
    } finally {
      setBusy(false);
    }
  };

  return (
    <Panel title="New promotion request" meta="Immutable bundle">
      <label className="composer-field">
        <span>Candidate</span>
        <select value={str(candidate?.id)} onChange={(event) => setPick(event.target.value)}>
          {rows.map((row) => (
            <option key={str(row.id)} value={str(row.id)}>
              {`${str(row.candidate_id)} ${str(row.version)} — ${str(row.status).replaceAll("_", " ")}`}
            </option>
          ))}
        </select>
      </label>
      {blockers.length > 0 && (
        <div className="read-notice stale-evidence" role="alert">
          <strong>NOT SUBMITTABLE</strong>
          <ul>
            {blockers.map((text) => (
              <li key={text}>{text}</li>
            ))}
          </ul>
        </div>
      )}
      <Facts
        rows={[
          ["Candidate digest", short(candidateRef.sha256)],
          ["Evidence in bundle", `${evidence.length} artifact references (experiment result, pipeline, runtime plan)`],
          ["Forward days", candidate?.forward_days != null ? String(candidate.forward_days) : "UNAVAILABLE"],
          ["Closed forward trades", candidate?.closed_trades != null ? String(candidate.closed_trades) : "UNAVAILABLE"],
          ["Policies", list(manifest.policy_refs).length ? `${list(manifest.policy_refs).length} bound` : "Bound through the runtime plan"],
        ]}
      />
      <ol className="gate-handoff" aria-label="Governance handoff G0 to G7">
        {GATES.map(([id, label]) => (
          <li key={id}>
            <span className="mono">{id}</span> {label}
          </li>
        ))}
      </ol>
      <label className="composer-field">
        <span>Reason for request</span>
        <textarea value={reason} rows={3} onChange={(event) => setReason(event.target.value)} placeholder="What evidence supports promotion review?" />
      </label>
      <div className="action-bar">
        <Button variant="primary" size="sm" disabled={!ready || busy} onClick={() => void submit()}>
          Submit promotion request
        </Button>
      </div>
      {message && (
        <div className="read-notice" role="status">
          <p>{message}</p>
        </div>
      )}
    </Panel>
  );
}
