import { useCallback, useEffect, useRef, useState } from "react";
import { HourglassMedium } from "@phosphor-icons/react";
import { Notice } from "../../components/Notice";
import { Input } from "@cloudflare/kumo";
import { Button } from "../../components/Button";
import { GridTable, ORDER_STATES, OrderStateBadge, StatusBadge } from "../../components/primitives";
import { ControlPlaneError, getProductionApprovals, getProductionCommandState, postApprovalDecide } from "../../api/client";
import type { ApprovalItemView, ApprovalsView, CommandReceipt, CommandStateView } from "../../api/types";
import { formatWitaTimestamp } from "../../app/time";
import { ConfirmationModal } from "./commands";
import { NightPermission } from "./NightPermission";
import { formatCountdown, formatIdr, formatPct, formatPlain, formatRatio } from "../../lib/format";
import { Evidence, PageLayout, type ReadState } from "./pages";

const MIN_REASON_LENGTH = 8;
const POLL_MS = 15_000;
const UNAVAILABLE = "UNAVAILABLE";
const DENIED_CODES = ["FORBIDDEN", "CAPABILITY_REQUIRED", "IDENTITY_REQUIRED", "PRODUCTION_READ_FORBIDDEN"];
/** One click fills the reason; it can still be edited before deciding. */
export const REASON_PRESETS = ["Plan and risk reviewed", "Setup matches the agent plan", "Spread or price moved too far", "Market too volatile now", "Not convinced by the setup"];

type Decision = "APPROVE" | "REJECT";
type Pending = { proposal: ApprovalItemView; decision: Decision; requestId: string };

const describe = (error: unknown, fallback: string) =>
  error instanceof ControlPlaneError ? `${error.message} Request ${error.requestId ?? "unknown"}.` : fallback;

/** HH:MM in WITA (formatWitaTimestamp ends with HH:MM:SS). */
const witaTime = (iso: string) => formatWitaTimestamp(iso).slice(-8, -3);

const pairLabel = (pair: string) => pair.toUpperCase().replaceAll("_", "/");

function Fact({ label, value, note, tone }: { label: string; value: string; note?: string; tone?: "risk" | "gain" }) {
  return (
    <div className={`approval-fact ${value === UNAVAILABLE ? "is-unavailable" : tone ?? ""}`}>
      <dt>{label}</dt>
      <dd>
        {value}
        {note && <small>{note}</small>}
      </dd>
    </div>
  );
}

const rounded = (value: string | null) => (value === null ? null : String(Math.round(Number(value))));
// Truncates the decimal string: a price ceiling is never shown above the true limit.
const floorIdr = (value: string) => value.split(".")[0];
const percent = (value: string | null) => (value === null ? UNAVAILABLE : `${Number(value).toFixed(2).replace(".", ",")}%`);

/** "Runs only if ask ≤ Rp X (entry +0,3%) before HH:MM WITA" — the trader's submit rule. */
export function driftRule(proposal: ApprovalItemView): string {
  if (proposal.max_entry_price === null) return "Submit price rule unavailable";
  const tolerance = proposal.entry_tolerance_pct === null ? "" : ` (entry +${Number(proposal.entry_tolerance_pct).toString().replace(".", ",")}%)`;
  return `Runs only if ask ≤ ${formatIdr(floorIdr(proposal.max_entry_price))}${tolerance} before ${witaTime(proposal.expires_at)} WITA`;
}

/** What became of a decision: APPROVED → SUBMITTED / FILLED / BLOCKED (reason) / EXPIRED. */
export function decisionLabel(row: ApprovalItemView): string {
  if (row.status !== "APPROVED" || row.execution_state === null) return row.status;
  const state = row.execution_state === "AWAITING_EXECUTION" ? "WAITING FOR TRADER" : row.execution_state;
  return `APPROVED → ${state}${row.execution_reason ? ` (${row.execution_reason.replaceAll("_", " ")})` : ""}`;
}

/** Where a decision ended up, as a badge; what led there as plain text beside it. */
function Outcome({ row }: { row: ApprovalItemView }) {
  const decided = row.status === "APPROVED" && row.execution_state !== null;
  const state = !decided ? row.status : row.execution_state === "AWAITING_EXECUTION" ? "WAITING FOR TRADER" : row.execution_state!;
  return (
    <span className="decision-outcome" title={decisionLabel(row)}>
      {state in ORDER_STATES ? <OrderStateBadge state={state} /> : <StatusBadge tone={state === "BLOCKED" ? "warn" : "neutral"} icon={<HourglassMedium size={12} weight="bold" />}>{state}</StatusBadge>}
      {decided && <span className="muted">after APPROVED{row.execution_reason ? ` · ${row.execution_reason.replaceAll("_", " ")}` : ""}</span>}
    </span>
  );
}

/** "telegram:123" → "Telegram", "night-permission:2026-12-19" → "Night permission". The full identity stays in the tooltip and the Audit Trail. */
function DecidedBy({ actor }: { actor: string | null }) {
  if (actor === null) return <>—</>;
  const channel = actor.split(":")[0].replaceAll("-", " ");
  return <span title={actor}>{channel.charAt(0).toUpperCase() + channel.slice(1)}</span>;
}

function ProposalCard({
  proposal,
  now,
  canDecide,
  approveReady,
  rejectReady,
  onDecide,
}: {
  proposal: ApprovalItemView;
  now: Date;
  canDecide: boolean;
  approveReady: boolean;
  rejectReady: boolean;
  onDecide: (decision: Decision) => void;
}) {
  const expired = new Date(proposal.expires_at).getTime() <= now.getTime();
  const side = proposal.side.toLowerCase();
  const baseAsset = proposal.pair.split("_")[0].toUpperCase();
  const targetFallback = proposal.plan_available ? "NOT SET" : UNAVAILABLE;
  const hasFees = proposal.risk_with_fees !== null;
  const blockedHint = !canDecide || expired ? null : !rejectReady ? "Pick or type a reason above to decide." : !approveReady ? `Approve needs a reason of at least ${MIN_REASON_LENGTH} characters.` : null;
  return (
    <article className={`approval-card ${expired ? "is-expired" : ""}`} data-proposal-side={side} data-proposal-id={proposal.proposal_id}>
      <header>
        <div>
          <span className={`side-chip side-${side}`}>{side.toUpperCase()}</span>
          <strong>{pairLabel(proposal.pair)}</strong>
        </div>
        <div className="approval-agent">
          <code>{proposal.strategy_id ?? UNAVAILABLE}</code>
          <span className="badge-chip badge-unset">{proposal.agent_kind ?? UNAVAILABLE}</span>
        </div>
        <span className={`approval-clock ${expired ? "critical" : ""}`}>
          <strong>{formatCountdown(proposal.expires_at, now)}</strong> · until {witaTime(proposal.expires_at)} WITA
        </span>
      </header>
      <dl className="approval-facts">
        <Fact label="Entry" value={formatIdr(proposal.limit_price)} note={`${formatPlain(proposal.quantity)} ${baseAsset}`} />
        <Fact label="Stop loss" value={proposal.stop_loss === null ? UNAVAILABLE : formatIdr(proposal.stop_loss)} note={proposal.stop_loss === null ? undefined : `${formatPct(proposal.stop_distance_pct)} from entry`} tone="risk" />
        <Fact label="Take profit" value={proposal.take_profit === null ? targetFallback : formatIdr(proposal.take_profit)} note={proposal.take_profit === null ? undefined : `${formatPct(proposal.target_distance_pct)} from entry`} tone="gain" />
        <Fact
          label="Risk if stopped"
          value={hasFees ? `≈ ${formatIdr(rounded(proposal.risk_with_fees))}` : formatIdr(rounded(proposal.risk_amount))}
          note={proposal.risk_amount === null ? undefined : hasFees ? `incl. fees · ${formatIdr(rounded(proposal.risk_amount))} without` : "fee unavailable"}
          tone="risk"
        />
        <Fact label="Notional" value={formatIdr(rounded(proposal.notional))} note={`${percent(proposal.notional_pool_pct)} of pool`} />
      </dl>
      <dl className="approval-facts approval-facts--minor">
        <Fact label="Est. fees (entry + stop exit)" value={formatIdr(rounded(proposal.estimated_fees))} />
        <Fact label="Reward : Risk" value={formatRatio(proposal.reward_risk)} />
        <Fact label="Bot exposure now (at cost)" value={formatIdr(rounded(proposal.exposure_idr))} />
        <Fact label="Signal bar · WITA" value={proposal.signal_at ? formatWitaTimestamp(proposal.signal_at) : UNAVAILABLE} />
        <Fact label="Mode" value={proposal.current_mode ?? UNAVAILABLE} />
      </dl>
      <p className="approval-rule">{driftRule(proposal)}</p>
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
        {blockedHint && <span className="muted">{blockedHint}</span>}
        <Button variant="secondary" className="touch-target" disabled={!canDecide || !rejectReady || expired} onClick={() => onDecide("REJECT")}>
          Reject
        </Button>
        <Button variant="primary" className="touch-target" disabled={!canDecide || !approveReady || expired} onClick={() => onDecide("APPROVE")}>
          Approve
        </Button>
      </footer>
    </article>
  );
}

/** Pending proposals with the shared decision flow (reason, confirmation, receipt). */
export function ApprovalInbox({ now, compact = false, onLoaded }: { now: Date; compact?: boolean; onLoaded?: (view: ApprovalsView | null, state: ReadState, message: string | null) => void }) {
  const [view, setView] = useState<ApprovalsView | null>(null);
  const [control, setControl] = useState<CommandStateView | null>(null);
  const [reason, setReason] = useState("");
  const [pending, setPending] = useState<Pending | null>(null);
  const [submitting, setSubmitting] = useState(false);
  const [receipt, setReceipt] = useState<CommandReceipt | null>(null);
  const [actionError, setActionError] = useState<string | null>(null);
  const generation = useRef(0);
  const reported = useRef(onLoaded);
  reported.current = onLoaded;

  const load = useCallback(async (signal?: AbortSignal) => {
    const current = ++generation.current;
    const [approvals, command] = await Promise.allSettled([getProductionApprovals(signal), getProductionCommandState(signal)]);
    if (signal?.aborted || current !== generation.current) return;
    if (approvals.status === "rejected") {
      const code = approvals.reason instanceof ControlPlaneError ? approvals.reason.code : null;
      reported.current?.(null, code !== null && DENIED_CODES.includes(code) ? "denied" : "error", describe(approvals.reason, "Unexpected API error."));
      return;
    }
    setView(approvals.value.data);
    setControl(command.status === "fulfilled" ? command.value.data : null);
    reported.current?.(approvals.value.data, "ready", null);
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
  const trimmed = reason.trim();

  function ask(proposal: ApprovalItemView, decision: Decision) {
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
          reason: trimmed,
          expected_revision: control?.command_revision ?? 0,
          proposal_id: pending.proposal.proposal_id,
          decision: pending.decision,
          proposal_hash: pending.proposal.proposal_hash,
        }),
      );
      setReason(""); // each decision gets its own reason
    } catch (error) {
      setActionError(describe(error, "The decision could not be sent."));
    } finally {
      setSubmitting(false);
      setPending(null);
      void load();
    }
  }

  if (!view) return null;
  const proposal = pending?.proposal;
  const pendingExpired = proposal !== undefined && new Date(proposal.expires_at).getTime() <= now.getTime();
  // The local sandbox executes regardless of mode, so the warning would be false there.
  const blockedMode = sandbox ? null : view.pending.find((item) => item.current_mode !== null && item.current_mode !== "MANUAL_APPROVAL")?.current_mode;
  const list = (
    <div className="approval-board">
      {sandbox && !compact && (
        <div className="sandbox-banner" role="note" aria-label="Local sandbox">
          <strong>Local sandbox</strong>
          <span>Decisions are recorded locally and never reach the exchange.</span>
        </div>
      )}
      {!canDecide && (
        <Notice tone="info" role="note">
          {control === null
            ? "Command state is unavailable, so this console is read-only."
            : "This identity is read-only: it can review proposals but not decide them."}
        </Notice>
      )}
      {blockedMode && (
        <Notice tone="warn" role="note">
          Production is in {blockedMode}: an approval is refused until Resume returns it to MANUAL_APPROVAL.
        </Notice>
      )}
      {!compact && <NightPermission night={view.night_permission ?? null} control={control} onChanged={() => void load()} />}
      {view.pending.length > 0 && (
        <div className="field approval-reason">
          <label>
            <span>
              Operator reason <small>(approve: min {MIN_REASON_LENGTH} characters; reject: any reason · kept in the audit trail)</small>
            </span>
            <Input aria-label="Operator reason" value={reason} autoComplete="off" onChange={(event) => setReason(event.target.value)} />
          </label>
          <div className="reason-chips" role="group" aria-label="Preset reasons">
            {REASON_PRESETS.map((preset) => (
              <button type="button" key={preset} className={`reason-chip ${reason === preset ? "is-active" : ""}`} aria-pressed={reason === preset} onClick={() => setReason(preset)}>
                {preset}
              </button>
            ))}
          </div>
        </div>
      )}
      {receipt && (
        <Notice tone={receipt.status === "BLOCKED" ? "critical" : "info"} role="status">
          <strong>{receipt.status}</strong> · {receipt.command_type}
          {receipt.validation_issues.length > 0 && <> · {receipt.validation_issues.join(", ")}</>}
          {receipt.status === "APPLIED" && <> · Approved is not executed yet: the result appears under Recent decisions.</>}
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
              approveReady={trimmed.length >= MIN_REASON_LENGTH}
              rejectReady={trimmed.length >= 1}
              onDecide={(decision) => ask(item, decision)}
            />
          ))
        )}
      </section>
      <ConfirmationModal
        isOpen={pending !== null}
        title={pending?.decision === "APPROVE" ? "Approve this order?" : "Reject this order?"}
        commandType="approvals/decide"
        expectedRevision={control?.command_revision ?? 0}
        requestId={pending?.requestId ?? ""}
        reason={trimmed}
        scopeNotice={sandbox ? "Local sandbox: this changes local state only and does not reach the exchange or live trading." : undefined}
        confirmDisabled={pendingExpired}
        impactDetails={
          proposal && (
            <>
              <p>
                {proposal.side.toUpperCase()} {formatPlain(proposal.quantity)} {pairLabel(proposal.pair)} at {formatIdr(proposal.limit_price)} · stop loss{" "}
                {formatIdr(proposal.stop_loss)} · take profit {proposal.take_profit === null ? "NOT SET" : formatIdr(proposal.take_profit)} · risk{" "}
                {proposal.risk_with_fees === null ? formatIdr(rounded(proposal.risk_amount)) : `≈ ${formatIdr(rounded(proposal.risk_with_fees))} incl. fees`}
              </p>
              {pending?.decision === "APPROVE" && <p>{driftRule(proposal)}</p>}
              <p className={pendingExpired ? "critical-text" : ""}>
                {pendingExpired ? "Expired · this proposal can no longer be decided." : `Expires in ${formatCountdown(proposal.expires_at, now)} (${witaTime(proposal.expires_at)} WITA)`}
              </p>
            </>
          )
        }
        onConfirm={() => void confirm()}
        onCancel={() => setPending(null)}
        isSubmitting={submitting}
      />
    </div>
  );
  if (compact) return list;
  return (
    <Evidence evidence={view.evidence} now={now} title="Pending proposals" meta={`${view.pending.length} waiting`}>
      {list}
      <section aria-label="Recent decisions" className="panel-split">
        <header className="panel__head">
          <h2>Recent decisions</h2>
        </header>
        <GridTable
          pageSize={10}
          columns={[
            { label: "When · WITA", align: "mono", cell: (row) => formatWitaTimestamp(row.decided_at ?? row.expires_at), sort: (row) => row.decided_at ?? row.expires_at },
            { label: "Pair", cell: (row) => pairLabel(row.pair), sort: (row) => row.pair },
            { label: "Side", cell: (row) => row.side.toUpperCase() },
            { label: "Outcome", cell: (row) => <Outcome row={row} /> },
            { label: "Limit price", align: "num", cell: (row) => formatIdr(row.limit_price) },
            { label: "Quantity", align: "num", cell: (row) => formatPlain(row.quantity) },
            { label: "Agent", cell: (row) => row.strategy_id ?? UNAVAILABLE, sort: (row) => row.strategy_id },
            { label: "Decided by", cell: (row) => <DecidedBy actor={row.decided_by} /> },
          ]}
          rows={view.recent}
          rowKey={(row) => row.proposal_id}
          empty="No decisions yet."
        />
      </section>
    </Evidence>
  );
}

/** Agent order proposals awaiting a human decision. Telegram and this page share one authority. */
export function ApprovalsPage({ now }: { now: Date }) {
  const [state, setState] = useState<ReadState>("loading");
  const [message, setMessage] = useState<string | null>(null);
  const [key, setKey] = useState(0);
  const onLoaded = useCallback((_view: ApprovalsView | null, next: ReadState, text: string | null) => {
    setState(next);
    setMessage(text);
  }, []);
  return (
    <PageLayout
      title="Approvals"
      summary="Agent order proposals awaiting your decision · the same decision authority as the Telegram buttons, first decision wins · approved is not yet executed"
      state={state}
      message={message}
      reload={() => setKey((k) => k + 1)}
      lead={<ApprovalInbox key={key} now={now} onLoaded={onLoaded} />}
    >
      {null}
    </PageLayout>
  );
}
