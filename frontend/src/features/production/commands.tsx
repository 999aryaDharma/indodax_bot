import { useCallback, useEffect, useRef, useState, type ReactNode } from "react";
import { Notice } from "../../components/Notice";
import { Input, InputArea, Table } from "@cloudflare/kumo";
import { HandPalm, Pause, Play, ShieldWarning } from "@phosphor-icons/react";
import { Button } from "../../components/Button";
import {
  ControlPlaneError,
  postKillSwitch,
  postKillSwitchReset,
  postPauseEntry,
  postResume,
  postStrategyDrain,
} from "../../api/client";
import type {
  AdoptionView,
  BalanceView,
  CommandReceipt,
  CommandStateView,
  DrainCommandRequest,
  KillSwitchRequest,
  PauseEntryRequest,
  ResumeRequest,
} from "../../api/types";
import type { AppContext } from "../../app/context";
import { formatWitaTimestamp } from "../../app/time";
import { AdoptionWorkflow } from "./adoption";
import { AllocationWorkflow } from "./allocation";
import type { RunCommand, WorkflowControls } from "./workflowTypes";

export type OperatorRole = "operator" | "viewer" | "admin";

export type AssetAdoptionItem = {
  currency: string;
  amount: string;
  cost_basis: string | null;
  mark_price: string | null;
  adopted: boolean;
};

export type DrainingStrategyStatus = {
  strategy_id: string;
  pending_positions: Array<{ pair: string; qty: string }>;
  pending_orders: Array<{ order_id: string; side: string; qty: string; state: string }>;
  capital_reservations: string;
  blocked_dust: Array<{ asset: string; qty: string; min_lot: string }>;
};

export type ControlledCloseoutView = {
  residual_positions: Array<{ pair: string; qty: string }>;
  uncertain_orders: Array<{ order_id: string; state: string }>;
  blocked_dust: Array<{ asset: string; qty: string }>;
};

export type GateFailure = {
  gate: string;
  message: string;
};

/** One Resume precondition as the console observes it; ok null = unknown (the backend decides). */
export type ResumeCheck = { label: string; value: string; ok: boolean | null };

// The console kill switch puts Production in HALTED: only a breached protective stop may still sell.
export const KILL_SWITCH_IMPACT = "HALT blocks entries, take-profit and strategy exits. The protective stop-loss still fires: open positions keep their stop and are sold only if it is hit.";
export const PAUSE_ENTRY_IMPACT = "Pauses new entries: no new buy can be approved or submitted. Open positions and their stop/target exits stay active. Nothing is sold. Use this when you only want to stop new entries.";

export type CandidateVersionInfo = {
  candidate_id: string;
  revision: string;
  version: string;
  updated_at: string;
};

export type RiskPeriodSummary = {
  prior_loss: string;
  actual_new_equity: string;
  cumulative_results: string;
  monthly_target_percent: number;
  rolling_90d_active: boolean;
};

export type GuardedCommandPanelProps = {
  context: AppContext;
  role: OperatorRole;
  /** Fallback fence when no command state was loaded; commandState wins when present. */
  currentRevision: number;
  commandState?: CommandStateView;
  /** True while the Production kill switch is engaged; only then can a reset be requested. */
  killSwitchActive?: boolean;
  adoption?: AdoptionView;
  accountBalances?: BalanceView[];
  staleProposal?: boolean;
  unadoptedAssets?: AssetAdoptionItem[];
  drainingStatus?: DrainingStrategyStatus;
  closeoutStatus?: ControlledCloseoutView;
  gateFailures?: GateFailure[];
  /** Shown before the Resume button; a check that is known to fail disables it. */
  resumeChecks?: ResumeCheck[];
  candidateVersion?: CandidateVersionInfo;
  riskPeriodSummary?: RiskPeriodSummary;
  onRefreshProposal?: () => void;
  onReceiptReceived?: (receipt: CommandReceipt) => void;
  /** Called after a command (or a revision conflict) so the page can reload the fences. */
  onStateChanged?: () => void;
};

const MIN_REASON_LENGTH = 8;

export function ConfirmationModal({
  isOpen,
  title,
  commandType,
  expectedRevision,
  requestId,
  reason,
  impactDetails,
  confirmPhrase,
  scopeNotice,
  confirmDisabled = false,
  onConfirm,
  onCancel,
  isSubmitting,
}: {
  isOpen: boolean;
  title: string;
  commandType: string;
  expectedRevision: number;
  requestId: string;
  reason: string;
  impactDetails: ReactNode;
  confirmPhrase?: string;
  scopeNotice?: string;
  /** e.g. the proposal expired while the dialog was open. */
  confirmDisabled?: boolean;
  onConfirm: () => void;
  onCancel: () => void;
  isSubmitting: boolean;
}) {
  const cancelBtnRef = useRef<HTMLButtonElement | null>(null);
  const [typed, setTyped] = useState("");

  useEffect(() => {
    if (!isOpen) {
      setTyped("");
      return;
    }
    cancelBtnRef.current?.focus();
    const handleKeyDown = (e: KeyboardEvent) => {
      if (e.key === "Escape" && !isSubmitting) {
        onCancel();
      }
    };
    window.addEventListener("keydown", handleKeyDown);
    return () => window.removeEventListener("keydown", handleKeyDown);
  }, [isOpen, isSubmitting, onCancel]);

  if (!isOpen) return null;

  const phraseMissing = confirmPhrase !== undefined && typed !== confirmPhrase;

  return (
    <div className="modal-backdrop" role="presentation">
      <div
        className="modal-dialog"
        role="alertdialog"
        aria-modal="true"
        aria-labelledby="confirm-heading"
        aria-describedby="confirm-description"
      >
        <h2 id="confirm-heading" className="modal-title">
          {title}
        </h2>
        <div id="confirm-description">
          <div className="modal-impact">{impactDetails}</div>
          <p className="modal-line">
            <strong>Operator Reason:</strong> {reason}
          </p>
          {scopeNotice && <p className="modal-line sandbox-line">{scopeNotice}</p>}
          <details className="modal-details">
            <summary>Details</summary>
            <p className="modal-line">
              <strong>Command:</strong> {commandType} · <strong>Expected Revision:</strong> {expectedRevision}
            </p>
            <p className="modal-line">
              <strong>Request ID:</strong> {requestId}
            </p>
          </details>
        </div>
        {confirmPhrase !== undefined && (
          <label className="field">
            <span>
              Type <strong>{confirmPhrase}</strong> to confirm
            </span>
            <Input
              aria-label={`Type ${confirmPhrase} to confirm`}
              autoComplete="off"
              value={typed}
              onChange={(event) => setTyped(event.target.value)}
            />
          </label>
        )}
        <div className="modal-actions">
          <Button ref={cancelBtnRef} variant="secondary" onClick={onCancel} disabled={isSubmitting}>
            Cancel
          </Button>
          <Button variant="primary" onClick={onConfirm} disabled={isSubmitting || phraseMissing || confirmDisabled}>
            {isSubmitting ? "Submitting…" : "Confirm & Execute"}
          </Button>
        </div>
      </div>
    </div>
  );
}

type Pending = {
  type: string;
  action: () => Promise<CommandReceipt>;
  reason: string;
  impact: ReactNode;
  confirmPhrase?: string;
};

export function GuardedCommandPanel({
  context,
  role,
  currentRevision,
  commandState,
  killSwitchActive = false,
  adoption,
  accountBalances = [],
  staleProposal = false,
  unadoptedAssets = [],
  drainingStatus,
  closeoutStatus,
  gateFailures = [],
  resumeChecks = [],
  candidateVersion,
  riskPeriodSummary,
  onRefreshProposal,
  onReceiptReceived,
  onStateChanged,
}: GuardedCommandPanelProps) {
  const [inFlight, setInFlight] = useState(false);
  const [activeRequestId, setActiveRequestId] = useState<string | null>(null);
  const [receipt, setReceipt] = useState<CommandReceipt | null>(null);
  const [resumeBlock, setResumeBlock] = useState<string[]>([]);
  const [resetBlock, setResetBlock] = useState<string[]>([]);
  const [error, setError] = useState<string | null>(null);
  const [modalOpen, setModalOpen] = useState(false);
  const [pending, setPending] = useState<Pending | null>(null);
  const [reason, setReason] = useState("");
  const [drainStrategy, setDrainStrategy] = useState("");

  const stateKnown = commandState !== undefined;
  const commandsAvailable = !stateKnown || commandState.evidence.status === "AVAILABLE";
  const canControl = !stateKnown || (commandsAvailable && commandState.can_control);
  const revision = commandState?.command_revision ?? currentRevision;
  const reasonReady = reason.trim().length >= MIN_REASON_LENGTH;
  const sandbox = commandState?.command_scope === "LOCAL_SANDBOX";

  // AC2: Duplicate click uses one idempotency key and displays one outcome
  const run: RunCommand = useCallback(
    (type, action, impact, options) => {
      if (inFlight) return;
      const requestId = `cmd-${Date.now()}-${Math.random().toString(16).slice(2, 8)}`;
      const snapshotReason = reason.trim();
      setActiveRequestId(requestId);
      setPending({
        type,
        action: () => action(requestId, snapshotReason),
        reason: snapshotReason,
        impact,
        confirmPhrase: options?.confirmPhrase,
      });
      setModalOpen(true);
    },
    [inFlight, reason],
  );

  // AC0: Viewer and Research context cannot reach operator commands
  if (context !== "Production Main" || role === "viewer") {
    return (
      <Notice tone="critical" role="alert">
        <strong>Operator controls restricted</strong>
        <p>
          {context !== "Production Main"
            ? "Operator commands are not available in Research Workbench or System context."
            : "Read-only viewers cannot execute guarded production controls."}
        </p>
      </Notice>
    );
  }
  if (!commandsAvailable) {
    return (
      <Notice tone="info" role="status">
        <strong>Guarded commands are not enabled on this Production API</strong>
        <p>This console is read-only here; the API must be started with its command surface enabled.</p>
      </Notice>
    );
  }
  if (!canControl) {
    return (
      <Notice tone="info" role="status">
        <strong>Operator controls unavailable for this identity</strong>
        <p>The backend did not grant production.control to this identity. Reads remain available.</p>
      </Notice>
    );
  }

  const confirmPendingCommand = async () => {
    if (!pending || inFlight) return;
    setInFlight(true);
    setError(null);
    try {
      const res = await pending.action();
      setReceipt(res);
      if (res.command_type === "resume") {
        setResumeBlock(res.status === "BLOCKED" ? res.validation_issues : []);
      }
      if (res.command_type === "kill-switch/reset") {
        setResetBlock(res.status === "BLOCKED" ? res.validation_issues : []);
      }
      onReceiptReceived?.(res);
      onStateChanged?.();
      setModalOpen(false);
      setPending(null);
    } catch (err: unknown) {
      setError(err instanceof Error ? err.message : "Command execution failed");
      if (err instanceof ControlPlaneError && err.code === "STALE_REVISION") onStateChanged?.();
      setModalOpen(false);
    } finally {
      setInFlight(false);
      setActiveRequestId(null);
    }
  };

  const controls: WorkflowControls = { run, reasonReady, busy: inFlight };
  const killActive = commandState?.kill_switch_active ?? killSwitchActive;
  const checksFailing = resumeChecks.some((check) => check.ok === false);
  const blocked = [
    ...gateFailures,
    ...resumeBlock.map((message) => ({ gate: "Resume gate", message })),
  ];

  const handlePauseEntry = () =>
    run(
      "PAUSE_ENTRY",
      (requestId, text) => {
        const payload: PauseEntryRequest = {
          request_id: requestId,
          reason: text,
          expected_revision: revision,
        };
        return postPauseEntry(payload);
      },
      <p className="impact warn">{PAUSE_ENTRY_IMPACT}</p>,
    );

  const handleResume = () =>
    run(
      "RESUME",
      (requestId, text) => {
        const payload: ResumeRequest = {
          request_id: requestId,
          reason: text,
          expected_revision: revision,
          target_mode: "MANUAL_APPROVAL",
        };
        return postResume(payload);
      },
      <p className="impact good">
        Resumes trading into MANUAL_APPROVAL mode. Requires all backend gate checks to pass; blocked gates are listed afterwards.
      </p>,
    );

  const handleKillSwitch = () =>
    run(
      "KILL_SWITCH",
      (requestId, text) => {
        const payload: KillSwitchRequest = {
          request_id: requestId,
          reason: text,
          expected_revision: revision,
        };
        return postKillSwitch(payload);
      },
      <p className="impact critical">{KILL_SWITCH_IMPACT}</p>,
      { confirmPhrase: "HALT" },
    );

  const handleKillSwitchReset = () =>
    run(
      "KILL_SWITCH_RESET",
      (requestId, text) => {
        const payload: KillSwitchRequest = {
          request_id: requestId,
          reason: text,
          expected_revision: revision,
        };
        return postKillSwitchReset(payload);
      },
      <p className="impact warn">
        Disarms the kill switch only if reconciliation is fresh and healthy, no order is UNKNOWN and the mode journal verifies. It does not resume trading: entries stay paused until Resume passes its own gates.
      </p>,
      { confirmPhrase: "RESET" },
    );

  const handleDrain = () => {
    const strategyId = drainStrategy.trim();
    run(
      "STRATEGY_DRAIN",
      (requestId, text) => {
        const payload: DrainCommandRequest = {
          request_id: requestId,
          reason: text,
          expected_revision: revision,
          strategy_id: strategyId,
        };
        return postStrategyDrain(strategyId, payload);
      },
      <p className="impact warn">
        Transitions strategy {strategyId} to DRAINING: cancels open entry orders and manages controlled close-out of positions.
      </p>,
    );
  };

  return (
    <div className="command-section">
      <header className="panel-heading">
        <div>
          <h2>Guarded Operator Workflows</h2>
          <p className="muted">
            Command revision {revision}
            {commandState && commandState.adoption_revision !== null
              ? ` · Adoption revision ${commandState.adoption_revision}`
              : ""}
            {` · Operator: ${role}`}
          </p>
          {sandbox && (
            <div className="sandbox-banner" role="note" aria-label="Local sandbox">
              <strong>Local sandbox</strong>
              <span>
                Pause, resume, kill switch, allocation and adoption change local state only and do
                not reach the exchange or the live trading system. Displayed balances may be real;
                the controls are not.
              </span>
            </div>
          )}
          {commandState && !commandState.command_store_durable && (
            <p className="metric-warning">
              Command store is not durable: its revision and idempotency memory reset when the API restarts. Re-read the revision before every command.
            </p>
          )}
        </div>
      </header>

      {error && (
        <Notice tone="critical" role="alert">
          <strong>Action Blocked:</strong> {error}
        </Notice>
      )}

      <section className="command-card">
        <label className="field">
          <span>Operator reason (required, at least {MIN_REASON_LENGTH} characters; recorded in the audit receipt)</span>
          <InputArea
            aria-label="Operator reason"
            rows={2}
            value={reason}
            onChange={(event) => setReason(event.target.value)}
          />
        </label>
      </section>

      {/* Operator Action Buttons */}
      <section className="command-card safety-controls" aria-label="Kill switch and entry controls">
        <h3>Kill switch · Pause entry · Resume</h3>
        {!reasonReady && (
          <p className="muted">Write an operator reason above to enable commands.</p>
        )}
        <div className="command-actions">
          <Button variant="destructive" onClick={handleKillSwitch} disabled={inFlight || !reasonReady}>
            <ShieldWarning size={15} />
            Emergency Kill Switch
          </Button>

          <Button variant="secondary" onClick={handlePauseEntry} disabled={inFlight || !reasonReady}>
            <Pause size={15} />
            Pause Entry
          </Button>

          <Button
            variant="primary"
            onClick={handleResume}
            disabled={inFlight || !reasonReady || gateFailures.length > 0 || checksFailing}
          >
            <Play size={15} />
            Manual Resume
          </Button>
          {killActive && (
            <Button variant="secondary" onClick={handleKillSwitchReset} disabled={inFlight || !reasonReady}>
              <ShieldWarning size={15} />
              Reset Kill Switch
            </Button>
          )}
        </div>
        <ul className="control-impacts">
          <li><strong>Emergency Kill Switch:</strong> {KILL_SWITCH_IMPACT}</li>
          <li><strong>Pause Entry:</strong> {PAUSE_ENTRY_IMPACT}</li>
        </ul>
        {resumeChecks.length > 0 && (
          <ul className="resume-checklist" aria-label="Resume preconditions">
            {resumeChecks.map((check) => (
              <li key={check.label} data-ok={check.ok === null ? "unknown" : String(check.ok)}>
                <span aria-hidden="true">{check.ok === true ? "✓" : check.ok === false ? "✗" : "?"}</span>
                <strong>{check.label}</strong> {check.value}
                <span className="visually-hidden">{check.ok === true ? " passes" : check.ok === false ? " fails" : " unknown"}</span>
              </li>
            ))}
          </ul>
        )}
        <div className="drain-row">
          <label className="field">
            <span>Strategy to drain</span>
            <Input
              aria-label="Strategy ID to drain"
              autoComplete="off"
              value={drainStrategy}
              onChange={(event) => setDrainStrategy(event.target.value)}
            />
          </label>
          <Button
            variant="secondary"
            onClick={handleDrain}
            disabled={inFlight || !reasonReady || drainStrategy.trim() === ""}
          >
            <HandPalm size={15} />
            Drain Strategy
          </Button>
        </div>
      </section>

      {/* AC6 & AC7: Strategy & Portfolio Configuration */}
      <section className="command-card">
        <h3>Portfolio & Strategy Risk Configuration</h3>
        <p className="muted">
          Distinguishes backend defaults, draft qualification values, and active policy rules. Defaults never overwrite active values.
        </p>
        <div className="config-grid">
          <div className="config-col">
            <h4>Backend Defaults</h4>
            <div className="config-body">
              <div><strong>Absolute Drawdown:</strong> 100,000 IDR from adjusted peak</div>
              <div><strong>Monthly Target:</strong> 5%</div>
              <p className="metric-warning">Target only · not guaranteed profit</p>
            </div>
          </div>

          <div className="config-col">
            <h4>Draft Values (Qualification)</h4>
            <div className="config-body">
              <div>
                <strong>Absolute Risk:</strong> <span className="badge-chip badge-draft">DRAFT FOR QUALIFICATION</span>
              </div>
              <div>
                <strong>Max Exposure:</strong> <span className="badge-chip badge-draft">DRAFT FOR QUALIFICATION</span>
              </div>
              <div>
                <strong>Volatility Limit:</strong> <span className="badge-chip badge-unset">UNSET</span>
              </div>
              <div>
                <strong>Correlation Cap:</strong> <span className="badge-chip badge-unset">UNSET</span>
              </div>
            </div>
          </div>

          <div className="config-col">
            <h4>Active Values</h4>
            <div className="config-body">
              <div><strong>Command fence revision:</strong> {revision}</div>
              <div>
                <strong>Active policy:</strong>{" "}
                <span className="badge-chip badge-unknown">UNAVAILABLE</span>
              </div>
              <p className="muted">
                The Production API exposes no active-policy read model yet, so active limits are not shown rather than assumed.
              </p>
            </div>
          </div>
        </div>
      </section>

      {/* AC3: Asset Adoption Review (holdings reported without a proposal) */}
      {unadoptedAssets.length > 0 && (
        <section className="command-card">
          <h3>Asset Adoption Review</h3>
          <p className="muted">
            Unadopted account holdings detected. Explicitly labels unadopted status, missing basis, and unavailable marks.
          </p>
          <div className="table-scroll">
            <Table className="read-table">
              <Table.Header>
                <Table.Row>
                  <Table.Head>Currency</Table.Head>
                  <Table.Head className="numeric">Amount</Table.Head>
                  <Table.Head className="numeric">Cost Basis</Table.Head>
                  <Table.Head className="numeric">Mark Price</Table.Head>
                  <Table.Head>Adoption Status</Table.Head>
                </Table.Row>
              </Table.Header>
              <Table.Body>
                {unadoptedAssets.map((asset) => (
                  <Table.Row key={asset.currency}>
                    <Table.Cell>{asset.currency.toUpperCase()}</Table.Cell>
                    <Table.Cell className="numeric">{asset.amount}</Table.Cell>
                    <Table.Cell className="numeric">
                      {asset.cost_basis !== null ? (
                        asset.cost_basis
                      ) : (
                        <span className="badge-chip badge-unknown">UNKNOWN BASIS</span>
                      )}
                    </Table.Cell>
                    <Table.Cell className="numeric">
                      {asset.mark_price !== null ? (
                        asset.mark_price
                      ) : (
                        <span className="badge-chip badge-unknown">UNAVAILABLE MARK</span>
                      )}
                    </Table.Cell>
                    <Table.Cell>
                      {!asset.adopted ? (
                        <span className="badge-chip badge-warning">UNADOPTED ASSET</span>
                      ) : (
                        <span className="badge-chip badge-active">ADOPTED</span>
                      )}
                    </Table.Cell>
                  </Table.Row>
                ))}
              </Table.Body>
            </Table>
          </div>
        </section>
      )}

      {adoption && <AdoptionWorkflow adoption={adoption} balances={accountBalances} controls={controls} />}

      <AllocationWorkflow
        controls={controls}
        revision={revision}
        stale={staleProposal}
        onRefreshProposal={onRefreshProposal}
      />

      {/* AC9: Risk Period Renewal & Performance vs Resume */}
      {riskPeriodSummary ? (
        <section className="command-card">
          <h3>Risk Period Renewal vs Resume</h3>
          <p className="muted">
            Approval of a new risk period is distinct from manual resume. Monthly target and rolling 90-day evaluation are not reset.
          </p>
          <div className="resource-facts">
            <div>
              <dt>Prior Loss</dt>
              <dd>{riskPeriodSummary.prior_loss} IDR</dd>
            </div>
            <div>
              <dt>Actual New Equity</dt>
              <dd>{riskPeriodSummary.actual_new_equity} IDR</dd>
            </div>
            <div>
              <dt>Cumulative Results</dt>
              <dd>{riskPeriodSummary.cumulative_results} IDR</dd>
            </div>
          </div>
          <p className="metric-warning">
            Monthly target: {riskPeriodSummary.monthly_target_percent}% (Target only · not guaranteed profit). Rolling 90-day evaluation history preserved.
          </p>
        </section>
      ) : (
        <section className="command-card" aria-label="Performance evaluation">
          <h3>Performance evaluation unavailable</h3>
          <p className="muted">
            Active-period and cumulative results against the monthly target and the rolling 90-day window need a Production performance read model that is not exposed yet. No result is shown rather than estimated.
          </p>
          <p className="metric-warning">Monthly target: 5% · Target only · not guaranteed profit</p>
        </section>
      )}

      {/* AC4 & AC8: Controlled Close-Out & Strategy Draining */}
      {(drainingStatus || closeoutStatus) && (
        <section className="command-card">
          <h3>Controlled Close-Out & Draining Status</h3>
          <p className="muted">
            Controlled close-out displays pending positions, open orders, capital reservations, and blocked dust.
          </p>

          {drainingStatus && (
            <div className="close-out">
              <h4>Strategy: {drainingStatus.strategy_id}</h4>
              <div className="config-body">
                <div><strong>Pending Positions:</strong> {drainingStatus.pending_positions.length}</div>
                <div><strong>Pending Orders:</strong> {drainingStatus.pending_orders.length}</div>
                <div><strong>Capital Reservations:</strong> {drainingStatus.capital_reservations} IDR</div>
                <div>
                  <strong>Blocked Dust:</strong>{" "}
                  {drainingStatus.blocked_dust.length > 0 ? (
                    <span className="badge-chip badge-warning">
                      {drainingStatus.blocked_dust.length} BLOCKED DUST
                    </span>
                  ) : (
                    "None"
                  )}
                </div>
              </div>
            </div>
          )}

          {closeoutStatus && (
            <div className="close-out">
              <div className="config-body">
                <div><strong>Residual Positions:</strong> {closeoutStatus.residual_positions.length}</div>
                <div>
                  <strong>Uncertain Orders:</strong>{" "}
                  {closeoutStatus.uncertain_orders.length > 0 ? (
                    <span className="badge-chip badge-warning">
                      {closeoutStatus.uncertain_orders.length} UNCERTAIN ORDERS
                    </span>
                  ) : (
                    "0"
                  )}
                </div>
                <div>
                  <strong>Blocked Dust:</strong>{" "}
                  {closeoutStatus.blocked_dust.length > 0 ? (
                    <span className="badge-chip badge-warning">
                      {closeoutStatus.blocked_dust.length} BLOCKED DUST
                    </span>
                  ) : (
                    "0"
                  )}
                </div>
              </div>
            </div>
          )}
        </section>
      )}

      {/* AC8: Gate Failures & Candidate Versioning */}
      {blocked.length > 0 && (
        <Notice tone="critical" role="alert">
          <strong>Manual Resume Blocked by Backend Gate Failures:</strong>
          <ul className="issue-list">
            {blocked.map((failure, idx) => (
              <li key={idx}>
                <strong>{failure.gate}:</strong> {failure.message}
              </li>
            ))}
          </ul>
        </Notice>
      )}

      {resetBlock.length > 0 && (
        <Notice tone="critical" role="alert">
          <strong>Kill-switch reset blocked by evidence gates:</strong>
          <ul className="issue-list">
            {resetBlock.map((issue) => (
              <li key={issue}>{issue}</li>
            ))}
          </ul>
        </Notice>
      )}
      {receipt?.command_type === "kill-switch/reset" && receipt.status === "APPLIED" && (
        <Notice tone="info" role="status">
          <strong>Kill switch disarmed.</strong> This does not resume trading: entries stay paused until Resume passes its own gates.
        </Notice>
      )}

      {candidateVersion && (
        <div className="muted candidate-line">
          <span>Candidate: <strong>{candidateVersion.candidate_id}</strong> · </span>
          <span>Version: <strong>{candidateVersion.version}</strong> · </span>
          <span>Revision: <strong>{candidateVersion.revision}</strong></span>
        </div>
      )}

      {/* Single Outcome / Receipt Display (AC2) */}
      {receipt && (
        <section className="data-panel">
          <div className="panel-heading">
            <h2>Command Execution Receipt</h2>
            <div className="status-cell">
              <span
                className={`status-value ${receipt.status === "APPLIED" || receipt.status === "ACCEPTED" ? "good" : "critical"}`}
              >
                <i aria-hidden="true" />
                {receipt.status}
              </span>
            </div>
          </div>
          <dl className="evidence-details">
            <dt>Command</dt>
            <dd>{receipt.command_type}</dd>
            <dt>Request ID</dt>
            <dd>{receipt.request_id}</dd>
            <dt>Actor</dt>
            <dd>{receipt.actor}</dd>
            <dt>Reason</dt>
            <dd>{receipt.reason}</dd>
            <dt>Expected Revision</dt>
            <dd>{receipt.expected_revision}</dd>
            <dt>Effective Revision</dt>
            <dd>{receipt.effective_revision ?? "N/A"}</dd>
            <dt>Executed At · WITA</dt>
            <dd>{formatWitaTimestamp(receipt.created_at_utc)}</dd>
            {receipt.audit_event_id && (
              <>
                <dt>Audit event</dt>
                <dd>{receipt.audit_event_id}</dd>
              </>
            )}
            {receipt.validation_issues.length > 0 && (
              <>
                <dt>Issues</dt>
                <dd>{receipt.validation_issues.join("; ")}</dd>
              </>
            )}
          </dl>
        </section>
      )}

      {/* Accessible Confirmation Modal (AC5) */}
      {pending && (
        <ConfirmationModal
          isOpen={modalOpen}
          title={`Confirm ${pending.type}`}
          commandType={pending.type}
          expectedRevision={revision}
          requestId={activeRequestId ?? ""}
          reason={pending.reason}
          impactDetails={pending.impact}
          confirmPhrase={pending.confirmPhrase}
          scopeNotice={
            sandbox
              ? "Local sandbox: this changes local state only and does not reach the exchange or live trading."
              : undefined
          }
          onConfirm={confirmPendingCommand}
          onCancel={() => {
            setModalOpen(false);
            setPending(null);
            setActiveRequestId(null);
          }}
          isSubmitting={inFlight}
        />
      )}
    </div>
  );
}
