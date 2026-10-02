import { useState } from "react";
import { Notice } from "../../components/Notice";
import { Input } from "@cloudflare/kumo";
import { ArrowCounterClockwise, CheckCircle, PlusCircle, XCircle } from "@phosphor-icons/react";
import { Button } from "../../components/Button";
import { postAllocationDecide, postAllocationPropose } from "../../api/client";
import type {
  AllocationDecideRequest,
  AllocationProposeRequest,
  CommandReceipt,
} from "../../api/types";
import type { WorkflowControls } from "./workflowTypes";

type Purpose = "ALLOCATION_UPDATE" | "NEW_RISK_PERIOD";
type Proposal = {
  id: string;
  hash: string;
  revision: number;
  issues: string[];
  defaults: Record<string, unknown>;
};

const POLICY_FIELDS = [
  ["max_risk_per_trade", "Max risk per trade"],
  ["max_daily_loss", "Max daily loss"],
  ["absolute_drawdown_allowance", "Absolute drawdown allowance"],
  ["capital_ceiling", "Capital ceiling"],
] as const;

function proposalFrom(receipt: CommandReceipt): Proposal | null {
  const data = receipt.data;
  if (
    receipt.status !== "ACCEPTED" ||
    data === null ||
    typeof data.proposal_id !== "string" ||
    typeof data.proposal_hash !== "string" ||
    typeof data.revision !== "number"
  ) {
    return null;
  }
  return {
    id: data.proposal_id,
    hash: data.proposal_hash,
    revision: data.revision,
    issues: Array.isArray(data.validation_issues) ? data.validation_issues.map(String) : [],
    defaults:
      typeof data.defaults === "object" && data.defaults !== null
        ? (data.defaults as Record<string, unknown>)
        : {},
  };
}

const show = (value: unknown) =>
  value === null || value === undefined || value === "" ? "UNAVAILABLE" : String(value);

export function AllocationWorkflow({
  controls,
  revision,
  stale: staleFromPage,
  onRefreshProposal,
}: {
  controls: WorkflowControls;
  revision: number;
  stale: boolean;
  onRefreshProposal?: () => void;
}) {
  const { run, reasonReady, busy } = controls;
  const [purpose, setPurpose] = useState<Purpose>("ALLOCATION_UPDATE");
  const [policy, setPolicy] = useState<Record<string, string>>({});
  const [incident, setIncident] = useState("");
  const [release, setRelease] = useState("");
  const [equity, setEquity] = useState("");
  const [proposal, setProposal] = useState<Proposal | null>(null);

  const stale = staleFromPage || (proposal !== null && proposal.revision !== revision);
  const newPeriod = purpose === "NEW_RISK_PERIOD";

  function propose() {
    const draft = Object.fromEntries(
      Object.entries(policy)
        .map(([key, value]) => [key, value.trim()] as const)
        .filter(([, value]) => value !== ""),
    );
    run(
      "ALLOCATION_PROPOSE",
      async (requestId, reason) => {
        const payload: AllocationProposeRequest = {
          request_id: requestId,
          reason,
          expected_revision: revision,
          purpose,
          policy_draft: draft,
          ...(newPeriod
            ? {
                incident_review_ref: incident.trim() || null,
                release_ref: release.trim() || null,
                new_initial_equity: equity.trim() || null,
              }
            : {}),
        };
        const receipt = await postAllocationPropose(payload);
        const next = proposalFrom(receipt);
        if (next) setProposal(next);
        return receipt;
      },
      <p className="impact">
        {newPeriod
          ? "Submits a new risk period for qualification. The backend binds the incident review, qualified release and reconciled equity."
          : "Submits the draft allocation policy for qualification review. Nothing becomes active until a hash-bound approval."}
      </p>,
    );
  }

  function decide(decision: "APPROVE" | "REJECT") {
    if (!proposal) return;
    const bound = proposal;
    run(
      decision === "APPROVE" ? "ALLOCATION_DECIDE" : "ALLOCATION_REJECT",
      async (requestId, reason) => {
        const payload: AllocationDecideRequest = {
          request_id: requestId,
          reason,
          expected_revision: bound.revision,
          proposal_id: bound.id,
          decision,
          proposal_hash: bound.hash,
        };
        const receipt = await postAllocationDecide(payload);
        if (receipt.status === "APPLIED" || receipt.status === "REJECTED") setProposal(null);
        return receipt;
      },
      <p className="impact">
        {decision === "APPROVE"
          ? `Commits proposal ${bound.id} exactly as reviewed (hash ${bound.hash.slice(0, 12)}…) and advances the revision.`
          : `Rejects proposal ${bound.id}. Active policy is unchanged.`}
      </p>,
    );
  }

  const issues = proposal?.issues ?? [];
  return (
    <section className="command-card" aria-label="Allocation policy workflow">
      <h3>Allocation policy proposal</h3>
      <p className="muted">
        Propose, review and approve against the exact proposal hash. Active policy is changed only by an approved proposal.
      </p>
      <div className="field-grid">
        <label className="field">
          <span>Purpose</span>
          <select
            aria-label="Allocation purpose"
            value={purpose}
            onChange={(event) => setPurpose(event.target.value as Purpose)}
          >
            <option value="ALLOCATION_UPDATE">Allocation update</option>
            <option value="NEW_RISK_PERIOD">New risk period</option>
          </select>
        </label>
        {POLICY_FIELDS.map(([key, label]) => (
          <label className="field" key={key}>
            <span>{label}</span>
            <Input
              aria-label={label}
              inputMode="decimal"
              value={policy[key] ?? ""}
              onChange={(event) => setPolicy({ ...policy, [key]: event.target.value })}
            />
          </label>
        ))}
        {newPeriod && (
          <>
            <label className="field">
              <span>Incident review reference</span>
              <Input
                aria-label="Incident review reference"
                value={incident}
                onChange={(event) => setIncident(event.target.value)}
              />
            </label>
            <label className="field">
              <span>Release reference</span>
              <Input
                aria-label="Release reference"
                value={release}
                onChange={(event) => setRelease(event.target.value)}
              />
            </label>
            <label className="field">
              <span>New initial equity (IDR)</span>
              <Input
                aria-label="New initial equity"
                inputMode="decimal"
                value={equity}
                onChange={(event) => setEquity(event.target.value)}
              />
            </label>
          </>
        )}
      </div>
      {newPeriod && (
        <p className="muted">
          Approval of a new risk period is distinct from manual resume and needs incident review plus a qualified release.
        </p>
      )}
      <div className="command-actions">
        <Button variant="secondary" onClick={propose} disabled={busy || !reasonReady}>
          <PlusCircle size={15} /> Propose Allocation Update
        </Button>
      </div>

      {stale && (
        <Notice tone="warn" role="alert">
          <strong>Stale proposal detected</strong>
          <p>The allocation proposal revision no longer matches current state. Refresh required before approval.</p>
          <Button
            variant="secondary"
            size="sm"
            onClick={() => {
              setProposal(null);
              onRefreshProposal?.();
            }}
          >
            <ArrowCounterClockwise size={14} /> Refresh Proposal
          </Button>
        </Notice>
      )}

      {proposal && (
        <div className="proposal-block">
          <dl className="kv">
            <dt>Proposal</dt>
            <dd>{proposal.id}</dd>
            <dt>Binding hash</dt>
            <dd><code>{proposal.hash}</code></dd>
            <dt>Proposal revision</dt>
            <dd>{proposal.revision}</dd>
            <dt>Allowance default</dt>
            <dd>
              {show(proposal.defaults.absolute_drawdown_allowance)} IDR ·{" "}
              {show(proposal.defaults.absolute_drawdown_allowance_source)}
            </dd>
            <dt>Adjusted peak / floor</dt>
            <dd>
              {show(proposal.defaults.adjusted_peak_equity)} / {show(proposal.defaults.active_floor)}
            </dd>
          </dl>
          {issues.length > 0 && (
            <ul className="issue-list" aria-label="Proposal validation issues">
              {issues.map((issue) => (
                <li key={issue}>{issue}</li>
              ))}
            </ul>
          )}
        </div>
      )}
      <div className="command-actions">
        <Button
          variant="secondary"
          onClick={() => decide("APPROVE")}
          disabled={busy || !reasonReady || stale || proposal === null || issues.length > 0}
        >
          <CheckCircle size={15} /> Approve Allocation Proposal
        </Button>
        <Button
          variant="secondary"
          onClick={() => decide("REJECT")}
          disabled={busy || !reasonReady || proposal === null}
        >
          <XCircle size={15} /> Reject Allocation Proposal
        </Button>
      </div>
    </section>
  );
}
