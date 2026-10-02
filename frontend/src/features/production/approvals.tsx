import { useCallback, useEffect, useRef, useState } from "react";
import { Notice } from "../../components/Notice";
import { Input } from "@cloudflare/kumo";
import { Button } from "../../components/Button";
import { ControlPlaneError, getProductionApprovals, getProductionCommandState, postApprovalDecide } from "../../api/client";
import type { ApprovalItemView, ApprovalsView, CommandReceipt, CommandStateView } from "../../api/types";
import { formatWitaTimestamp } from "../../app/time";
import { ConfirmationModal } from "./commands";
import { formatCountdown, formatIdr, formatPct, formatPlain, formatRatio } from "./format";
import { Evidence, PageLayout, Table, type ReadState } from "./pages";

const MIN_REASON_LENGTH = 8;
const POLL_MS = 15_000;
const UNAVAILABLE = "UNAVAILABLE";
const DENIED_CODES = ["FORBIDDEN", "CAPABILITY_REQUIRED", "IDENTITY_REQUIRED", "PRODUCTION_READ_FORBIDDEN"];

type Pending = { proposal: ApprovalItemView; decision: "APPROVE" | "REJECT"; requestId: string };

const describe = (error: unknown, fallback: string) =>
  error instanceof ControlPlaneError ? `${error.message} Request ${error.requestId ?? "unknown"}.` : fallback;

function Fact({ label, value, tone }: { label: string; value: string; tone?: "risk" | "gain" }) {
  return (
    <div className={`approval-fact ${tone ?? ""}`}>
      <dt>{label}</dt>
      <dd>{value}</dd>
    </div>
  );
}

function priceWithDistance(price: string | null, distance: string | null): string {
  return price === null ? UNAVAILABLE : `${formatIdr(price)} (${formatPct(distance)})`;
}

function ProposalCard({
  proposal,
  now,
  canDecide,
  reasonReady,
  onDecide,
}: {
  proposal: ApprovalItemView;
  now: Date;
  canDecide: boolean;
  reasonReady: boolean;
  onDecide: (decision: "APPROVE" | "REJECT") => void;
}) {
  const expired = new Date(proposal.expires_at).getTime() <= now.getTime();
  const side = proposal.side.toLowerCase();
  const baseAsset = proposal.pair.split("_")[0].toUpperCase();
  const targetFallback = proposal.plan_available ? "NOT SET" : UNAVAILABLE;
  return (
    <article className={`approval-card ${expired ? "is-expired" : ""}`} data-proposal-side={side} data-proposal-id={proposal.proposal_id}>
      <header>
        <div>
          <span className={`side-chip side-${side}`}>{side.toUpperCase()}</span>
          <strong>{proposal.pair.toUpperCase()}</strong>
        </div>
        <div className="approval-agent">
          <code>{proposal.strategy_id ?? UNAVAILABLE}</code>
          <span className="badge-chip badge-unset">{proposal.agent_kind ?? UNAVAILABLE}</span>
        </div>
        <span className={`approval-clock ${expired ? "critical" : ""}`}>
          {formatCountdown(proposal.expires_at, now)} · until {formatWitaTimestamp(proposal.expires_at).slice(-8)} WITA
        </span>
      </header>
      <dl className="approval-facts">
        <Fact label="Entry" value={formatIdr(proposal.limit_price)} />
        <Fact label="Quantity" value={`${formatPlain(proposal.quantity)} ${baseAsset}`} />
        <Fact label="Notional" value={formatIdr(proposal.notional)} />
        <Fact label="Stop loss" value={priceWithDistance(proposal.stop_loss, proposal.stop_distance_pct)} tone="risk" />
        <Fact
          label="Take profit"
          value={proposal.take_profit === null ? targetFallback : priceWithDistance(proposal.take_profit, proposal.target_distance_pct)}
          tone="gain"
        />
        <Fact label="Risk if stopped" value={formatIdr(proposal.risk_amount)} tone="risk" />
        <Fact label="Reward : Risk" value={formatRatio(proposal.reward_risk)} />
      </dl>
      {!proposal.plan_available && (
        <Notice tone="critical" role="note">
          This agent attached no trade plan, so stop loss, target and risk are unknown. Approve only if you accept an exit-less order.
        </Notice>
      )}
      {proposal.rationale.length > 0 && (
        <ul className="approval-rationale" aria-label="Signal rationale">
          {proposal.rationale.map((line) => (
            <li key={line}>{line}</li>
          ))}
        </ul>
      )}
      <footer>
        {expired && <span className="muted">Expired · cannot be approved</span>}
        <Button variant="secondary" size="sm" disabled={!canDecide} onClick={() => onDecide("REJECT")}>
          Reject
        </Button>
        <Button variant="primary" size="sm" disabled={!canDecide || !reasonReady || expired} onClick={() => onDecide("APPROVE")}>
          Approve
        </Button>
      </footer>
    </article>
  );
}

/** Agent order proposals awaiting a human decision. Telegram and this page share one authority. */
export function ApprovalsPage({ now }: { now: Date }) {
  const [view, setView] = useState<ApprovalsView | null>(null);
  const [control, setControl] = useState<CommandStateView | null>(null);
  const [state, setState] = useState<ReadState>("loading");
  const [message, setMessage] = useState<string | null>(null);
  const [reason, setReason] = useState("");
  const [pending, setPending] = useState<Pending | null>(null);
  const [submitting, setSubmitting] = useState(false);
  const [receipt, setReceipt] = useState<CommandReceipt | null>(null);
  const [actionError, setActionError] = useState<string | null>(null);
  const generation = useRef(0);

  const load = useCallback(async (signal?: AbortSignal) => {
    const current = ++generation.current;
    const [approvals, command] = await Promise.allSettled([getProductionApprovals(signal), getProductionCommandState(signal)]);
    if (signal?.aborted || current !== generation.current) return;
    if (approvals.status === "rejected") {
      const code = approvals.reason instanceof ControlPlaneError ? approvals.reason.code : null;
      setState(code !== null && DENIED_CODES.includes(code) ? "denied" : "error");
      setMessage(describe(approvals.reason, "Unexpected API error."));
      return;
    }
    setView(approvals.value.data);
    setControl(command.status === "fulfilled" ? command.value.data : null);
    setMessage(null);
    setState("ready");
  }, []);

  useEffect(() => {
    const controller = new AbortController();
    void load(controller.signal);
    const timer = window.setInterval(() => void load(controller.signal), POLL_MS);
    return () => {
      controller.abort();
      window.clearInterval(timer);
    };
  }, [load]);

  const sandbox = control?.command_scope === "LOCAL_SANDBOX";
  const canDecide = control?.evidence.status === "AVAILABLE" && control.can_control;
  const reasonReady = reason.trim().length >= MIN_REASON_LENGTH;

  function ask(proposal: ApprovalItemView, decision: "APPROVE" | "REJECT") {
    setReceipt(null);
    setActionError(null);
    setPending({ proposal, decision, requestId: `cmd-${Date.now()}-${Math.random().toString(16).slice(2, 8)}` });
  }

  async function confirm() {
    if (!pending) return;
    setSubmitting(true);
    try {
      setReceipt(
        await postApprovalDecide({
          request_id: pending.requestId,
          reason: reason.trim(),
          expected_revision: control?.command_revision ?? 0,
          proposal_id: pending.proposal.proposal_id,
          decision: pending.decision,
          proposal_hash: pending.proposal.proposal_hash,
        }),
      );
    } catch (error) {
      setActionError(describe(error, "The decision could not be sent."));
    } finally {
      setSubmitting(false);
      setPending(null);
      void load();
    }
  }

  const proposal = pending?.proposal;
  return (
    <PageLayout
      title="Approvals"
      summary="Agent order proposals awaiting your decision · the same decision authority as the Telegram buttons, first decision wins"
      state={state}
      message={message}
      reload={() => void load()}
    >
      {sandbox && (
        <div className="sandbox-banner" role="note" aria-label="Local sandbox">
          <strong>Local sandbox</strong>
          <span>Decisions are recorded locally and never reach the exchange.</span>
        </div>
      )}
      {view && (
        <Evidence evidence={view.evidence} now={now}>
          {!canDecide && (
            <Notice tone="info" role="note">
              {control === null
                ? "Command state is unavailable, so this console is read-only."
                : "This identity is read-only: it can review proposals but not decide them."}
            </Notice>
          )}
          <label className="field approval-reason">
            <span>
              Operator reason <small>(min {MIN_REASON_LENGTH} characters, kept in the audit trail)</small>
            </span>
            <Input aria-label="Operator reason" value={reason} autoComplete="off" onChange={(event) => setReason(event.target.value)} />
          </label>
          {receipt && (
            <Notice tone={receipt.status === "BLOCKED" ? "critical" : "info"} role="status">
              <strong>{receipt.status}</strong> · {receipt.command_type}
              {receipt.validation_issues.length > 0 && <> · {receipt.validation_issues.join(", ")}</>}
            </Notice>
          )}
          {actionError && (
            <Notice tone="critical" role="alert">
              {actionError}
            </Notice>
          )}
          <section aria-label="Pending proposals" className="approval-list">
            {view.pending.length === 0 ? (
              <p className="muted">No proposals are waiting. Agents will appear here when they find a setup.</p>
            ) : (
              view.pending.map((item) => (
                <ProposalCard
                  key={item.proposal_id}
                  proposal={item}
                  now={now}
                  canDecide={Boolean(canDecide)}
                  reasonReady={reasonReady}
                  onDecide={(decision) => ask(item, decision)}
                />
              ))
            )}
          </section>
          <section aria-label="Recent decisions">
            <h2>Recent decisions</h2>
            <Table
              columns={[
                { label: "Status", value: (row) => row.status },
                { label: "Pair", value: (row) => row.pair.toUpperCase() },
                { label: "Side", value: (row) => row.side.toUpperCase() },
                { label: "Agent", value: (row) => row.strategy_id ?? UNAVAILABLE },
                { label: "Decided by", value: (row) => row.decided_by ?? "—" },
                { label: "When · WITA", value: (row) => formatWitaTimestamp(row.decided_at ?? row.expires_at) },
              ]}
              rows={view.recent}
              rowKey={(row) => row.proposal_id}
              emptyLabel="No decisions yet."
            />
          </section>
        </Evidence>
      )}
      <ConfirmationModal
        isOpen={pending !== null}
        title={pending?.decision === "APPROVE" ? "Approve this order?" : "Reject this order?"}
        commandType="approvals/decide"
        expectedRevision={control?.command_revision ?? 0}
        requestId={pending?.requestId ?? ""}
        reason={reason.trim()}
        scopeNotice={sandbox ? "Local sandbox: this changes local state only and does not reach the exchange or live trading." : undefined}
        impactDetails={
          proposal && (
            <p>
              {proposal.side.toUpperCase()} {formatPlain(proposal.quantity)} {proposal.pair.toUpperCase()} at {formatIdr(proposal.limit_price)} · stop loss{" "}
              {formatIdr(proposal.stop_loss)} · risk {formatIdr(proposal.risk_amount)}
            </p>
          )
        }
        onConfirm={() => void confirm()}
        onCancel={() => setPending(null)}
        isSubmitting={submitting}
      />
    </PageLayout>
  );
}
