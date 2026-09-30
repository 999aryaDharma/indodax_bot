import { useCallback, useEffect, useRef, useState, type ReactNode } from "react";
import { CheckCircle, ArrowCounterClockwise, Play, Pause, HandPalm, ShieldWarning, PlusCircle } from "@phosphor-icons/react";
import { Button } from "@cloudflare/kumo";
import {
  postAllocationDecide,
  postAllocationPropose,
  postKillSwitch,
  postPauseEntry,
  postResume,
  postStrategyDrain,
} from "../../api/client";
import type {
  AllocationDecideRequest,
  AllocationProposeRequest,
  CommandReceipt,
  DrainCommandRequest,
  KillSwitchRequest,
  PauseEntryRequest,
  ResumeRequest,
} from "../../api/types";
import type { AppContext } from "../../app/context";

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
  currentRevision: number;
  staleProposal?: boolean;
  unadoptedAssets?: AssetAdoptionItem[];
  drainingStatus?: DrainingStrategyStatus;
  closeoutStatus?: ControlledCloseoutView;
  gateFailures?: GateFailure[];
  candidateVersion?: CandidateVersionInfo;
  riskPeriodSummary?: RiskPeriodSummary;
  onRefreshProposal?: () => void;
  onReceiptReceived?: (receipt: CommandReceipt) => void;
};

export function ConfirmationModal({
  isOpen,
  title,
  commandType,
  expectedRevision,
  requestId,
  reason,
  impactDetails,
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
  onConfirm: () => void;
  onCancel: () => void;
  isSubmitting: boolean;
}) {
  const cancelBtnRef = useRef<HTMLButtonElement | null>(null);

  useEffect(() => {
    if (!isOpen) return;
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

  return (
    <div className="modal-backdrop" role="presentation">
      <div
        className="modal-dialog"
        role="alertdialog"
        aria-modal="true"
        aria-labelledby="confirm-heading"
        aria-describedby="confirm-description"
      >
        <h2 id="confirm-heading" style={{ margin: "0 0 12px", fontSize: "16px", color: "var(--text-primary)" }}>
          {title}
        </h2>
        <div id="confirm-description">
          <p style={{ margin: "0 0 8px", fontSize: "12px", color: "var(--text-secondary)" }}>
            <strong>Command:</strong> {commandType} · <strong>Expected Revision:</strong> {expectedRevision}
          </p>
          <p style={{ margin: "0 0 8px", fontSize: "12px", color: "var(--text-secondary)" }}>
            <strong>Request ID:</strong> {requestId}
          </p>
          <p style={{ margin: "0 0 12px", fontSize: "12px", color: "var(--text-secondary)" }}>
            <strong>Operator Reason:</strong> {reason}
          </p>
          <div style={{ margin: "12px 0", padding: "10px", background: "var(--surface)", borderRadius: "4px" }}>
            {impactDetails}
          </div>
        </div>
        <div className="modal-actions">
          <Button
            ref={cancelBtnRef}
            variant="secondary"
            onClick={onCancel}
            disabled={isSubmitting}
          >
            Cancel
          </Button>
          <Button
            variant="primary"
            onClick={onConfirm}
            disabled={isSubmitting}
          >
            {isSubmitting ? "Submitting…" : "Confirm & Execute"}
          </Button>
        </div>
      </div>
    </div>
  );
}

export function GuardedCommandPanel({
  context,
  role,
  currentRevision,
  staleProposal = false,
  unadoptedAssets = [],
  drainingStatus,
  closeoutStatus,
  gateFailures = [],
  candidateVersion,
  riskPeriodSummary,
  onRefreshProposal,
  onReceiptReceived,
}: GuardedCommandPanelProps) {
  // AC0: Viewer and Research context cannot reach operator commands
  if (context !== "Production Main" || role === "viewer") {
    return (
      <section className="read-notice is-critical" role="alert">
        <strong>Operator controls restricted</strong>
        <p>
          {context !== "Production Main"
            ? "Operator commands are not available in Research Workbench or System context."
            : "Read-only viewers cannot execute guarded production controls."}
        </p>
      </section>
    );
  }

  const [inFlight, setInFlight] = useState(false);
  const [activeRequestId, setActiveRequestId] = useState<string | null>(null);
  const [receipt, setReceipt] = useState<CommandReceipt | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [modalOpen, setModalOpen] = useState(false);
  const [pendingCommand, setPendingCommand] = useState<{
    type: string;
    action: () => Promise<CommandReceipt>;
    reason: string;
    impact: ReactNode;
  } | null>(null);

  // AC2: Duplicate click uses one idempotency key and displays one outcome
  const executeCommand = useCallback(
    async (
      type: string,
      cmdAction: (reqId: string) => Promise<CommandReceipt>,
      reason: string,
      impact: ReactNode,
    ) => {
      if (inFlight) return;
      const reqId = `cmd-${Date.now()}-${Math.random().toString(16).slice(2, 8)}`;
      setActiveRequestId(reqId);
      setPendingCommand({
        type,
        action: () => cmdAction(reqId),
        reason,
        impact,
      });
      setModalOpen(true);
    },
    [inFlight],
  );

  const confirmPendingCommand = async () => {
    if (!pendingCommand || inFlight) return;
    setInFlight(true);
    setError(null);
    try {
      const res = await pendingCommand.action();
      setReceipt(res);
      onReceiptReceived?.(res);
      setModalOpen(false);
      setPendingCommand(null);
    } catch (err: unknown) {
      const msg = err instanceof Error ? err.message : "Command execution failed";
      setError(msg);
      setModalOpen(false);
    } finally {
      setInFlight(false);
      setActiveRequestId(null);
    }
  };

  const handlePauseEntry = () => {
    const reason = "Operator initiated entry pause";
    void executeCommand(
      "PAUSE_ENTRY",
      (reqId) => {
        const payload: PauseEntryRequest = {
          request_id: reqId,
          reason,
          expected_revision: currentRevision,
        };
        return postPauseEntry(payload);
      },
      reason,
      <p style={{ margin: 0, fontSize: "12px", color: "var(--warning)" }}>
        Halts new order entries immediately. Existing positions and working exit orders will remain active.
      </p>,
    );
  };

  const handleResume = () => {
    const reason = "Operator resume request following qualification";
    void executeCommand(
      "RESUME",
      (reqId) => {
        const payload: ResumeRequest = {
          request_id: reqId,
          reason,
          expected_revision: currentRevision,
          target_mode: "MANUAL_APPROVAL",
        };
        return postResume(payload);
      },
      reason,
      <p style={{ margin: 0, fontSize: "12px", color: "var(--healthy)" }}>
        Resumes trading into MANUAL_APPROVAL mode. Requires all backend gate checks to pass.
      </p>,
    );
  };

  const handleKillSwitch = () => {
    const reason = "Operator emergency kill-switch trigger";
    void executeCommand(
      "KILL_SWITCH",
      (reqId) => {
        const payload: KillSwitchRequest = {
          request_id: reqId,
          reason,
          expected_revision: currentRevision,
        };
        return postKillSwitch(payload);
      },
      reason,
      <p style={{ margin: 0, fontSize: "12px", color: "var(--critical)" }}>
        CRITICAL: Emergency kill switch activates immediate risk halt and blocks all new orders across all pairs.
      </p>,
    );
  };

  const handleApproveProposal = (proposalId: string) => {
    // AC1: Stale proposal forces refresh and never silently resubmits approval
    if (staleProposal) {
      setError("Stale proposal detected. Refresh required before approval. Silent resubmission is blocked.");
      return;
    }
    const reason = "Operator approved allocation proposal";
    void executeCommand(
      "ALLOCATION_DECIDE",
      (reqId) => {
        const payload: AllocationDecideRequest = {
          request_id: reqId,
          reason,
          expected_revision: currentRevision,
          proposal_id: proposalId,
          decision: "APPROVE",
        };
        return postAllocationDecide(payload);
      },
      reason,
      <p style={{ margin: 0, fontSize: "12px" }}>
        Commits the draft policy to active state and bumps the portfolio revision.
      </p>,
    );
  };

  const handleProposeAllocation = () => {
    const reason = "Operator initiated allocation proposal update";
    void executeCommand(
      "ALLOCATION_PROPOSE",
      (reqId) => {
        const payload: AllocationProposeRequest = {
          request_id: reqId,
          reason,
          expected_revision: currentRevision,
          purpose: "ALLOCATION_UPDATE",
        };
        return postAllocationPropose(payload);
      },
      reason,
      <p style={{ margin: 0, fontSize: "12px" }}>
        Submits draft allocation policy for qualification review.
      </p>,
    );
  };

  const handleDrainStrategy = (strategyId: string) => {
    const reason = `Operator initiated drain for strategy ${strategyId}`;
    void executeCommand(
      "STRATEGY_DRAIN",
      (reqId) => {
        const payload: DrainCommandRequest = {
          request_id: reqId,
          reason,
          expected_revision: currentRevision,
          strategy_id: strategyId,
        };
        return postStrategyDrain(strategyId, payload);
      },
      reason,
      <p style={{ margin: 0, fontSize: "12px", color: "var(--warning)" }}>
        Transitions strategy to DRAINING: cancels open entry orders and manages controlled close-out of positions.
      </p>,
    );
  };

  return (
    <div className="command-section">
      <header className="panel-heading" style={{ marginBottom: "14px" }}>
        <div>
          <h2>Guarded Operator Workflows</h2>
          <p style={{ margin: "4px 0 0", fontSize: "11px", color: "var(--text-muted)" }}>
            Current Revision: {currentRevision} · Operator: {role}
          </p>
        </div>
      </header>

      {/* Error / Alert banner */}
      {error && (
        <div className="read-notice is-critical" role="alert" style={{ marginBottom: "14px" }}>
          <strong>Action Blocked:</strong> {error}
        </div>
      )}

      {/* AC1: Stale Proposal Notification */}
      {staleProposal && (
        <div className="read-notice stale-evidence" role="alert" style={{ marginBottom: "14px" }}>
          <strong>Stale proposal detected</strong>
          <p>The allocation proposal revision no longer matches current state. Refresh required before approval.</p>
          <div style={{ marginTop: "10px" }}>
            <Button variant="secondary" size="sm" onClick={onRefreshProposal}>
              <ArrowCounterClockwise size={14} style={{ marginRight: "4px" }} /> Refresh Proposal
            </Button>
          </div>
        </div>
      )}

      {/* AC6 & AC7: Strategy & Portfolio Configuration */}
      <section className="command-card">
        <h3>Portfolio & Strategy Risk Configuration</h3>
        <p style={{ fontSize: "12px", color: "var(--text-secondary)", margin: "0 0 10px" }}>
          Distinguishes backend defaults, draft qualification values, and active policy rules. Defaults never overwrite active values.
        </p>
        <div className="config-grid">
          <div className="config-col">
            <h4>Backend Defaults</h4>
            <div style={{ fontSize: "12px", lineHeight: "1.6" }}>
              <div><strong>Initial Capital:</strong> 500,000 IDR</div>
              <div><strong>Absolute Drawdown:</strong> 100,000 IDR from adjusted peak</div>
              <div><strong>Monthly Target:</strong> 5%</div>
              <p className="metric-warning">Target only · not guaranteed profit</p>
            </div>
          </div>

          <div className="config-col">
            <h4>Draft Values (Qualification)</h4>
            <div style={{ fontSize: "12px", lineHeight: "1.6" }}>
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
            <div style={{ fontSize: "12px", lineHeight: "1.6" }}>
              <div><strong>Active Revision:</strong> rev-{currentRevision}</div>
              <div><strong>Status:</strong> <span className="badge-chip badge-active">ACTIVE ENFORCED</span></div>
              <p style={{ fontSize: "10px", color: "var(--text-muted)", marginTop: "8px" }}>
                Active rules require explicit proposal and dual approval to change.
              </p>
            </div>
          </div>
        </div>
      </section>

      {/* AC3: Asset Adoption Review */}
      {unadoptedAssets.length > 0 && (
        <section className="command-card">
          <h3>Asset Adoption Review</h3>
          <p style={{ fontSize: "12px", color: "var(--text-secondary)", margin: "0 0 10px" }}>
            Unadopted account holdings detected. Explicitly labels unadopted status, missing basis, and unavailable marks.
          </p>
          <div className="table-scroll">
            <table className="read-table">
              <thead>
                <tr>
                  <th>Currency</th>
                  <th className="numeric">Amount</th>
                  <th className="numeric">Cost Basis</th>
                  <th className="numeric">Mark Price</th>
                  <th>Adoption Status</th>
                </tr>
              </thead>
              <tbody>
                {unadoptedAssets.map((asset) => (
                  <tr key={asset.currency}>
                    <td>{asset.currency.toUpperCase()}</td>
                    <td className="numeric">{asset.amount}</td>
                    <td className="numeric">
                      {asset.cost_basis !== null ? (
                        asset.cost_basis
                      ) : (
                        <span className="badge-chip badge-unknown">UNKNOWN BASIS</span>
                      )}
                    </td>
                    <td className="numeric">
                      {asset.mark_price !== null ? (
                        asset.mark_price
                      ) : (
                        <span className="badge-chip badge-unknown">UNAVAILABLE MARK</span>
                      )}
                    </td>
                    <td>
                      {!asset.adopted ? (
                        <span className="badge-chip badge-warning">UNADOPTED ASSET</span>
                      ) : (
                        <span className="badge-chip badge-active">ADOPTED</span>
                      )}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </section>
      )}

      {/* AC9: Risk Period Renewal & Performance vs Resume */}
      {riskPeriodSummary && (
        <section className="command-card">
          <h3>Risk Period Renewal vs Resume</h3>
          <p style={{ fontSize: "12px", color: "var(--text-secondary)", margin: "0 0 10px" }}>
            Approval of a new risk period is distinct from manual resume. Monthly target and rolling 90-day evaluation are not reset.
          </p>
          <div className="resource-facts" style={{ marginTop: "10px" }}>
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
          <p className="metric-warning" style={{ marginTop: "8px" }}>
            Monthly target: {riskPeriodSummary.monthly_target_percent}% (Target only · not guaranteed profit). Rolling 90-day evaluation history preserved.
          </p>
        </section>
      )}

      {/* AC4 & AC8: Controlled Close-Out & Strategy Draining */}
      {(drainingStatus || closeoutStatus) && (
        <section className="command-card">
          <h3>Controlled Close-Out & Draining Status</h3>
          <p style={{ fontSize: "12px", color: "var(--text-secondary)", margin: "0 0 10px" }}>
            Controlled close-out displays pending positions, open orders, capital reservations, and blocked dust.
          </p>

          {drainingStatus && (
            <div style={{ marginTop: "10px" }}>
              <h4 style={{ fontSize: "11px", color: "var(--text-muted)", textTransform: "uppercase" }}>
                Strategy: {drainingStatus.strategy_id}
              </h4>
              <div style={{ fontSize: "12px", marginTop: "6px" }}>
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
            <div style={{ marginTop: "10px" }}>
              <div style={{ fontSize: "12px" }}>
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
      {gateFailures.length > 0 && (
        <section className="read-notice is-critical" role="alert">
          <strong>Manual Resume Blocked by Backend Gate Failures:</strong>
          <ul style={{ margin: "6px 0 0", paddingLeft: "18px" }}>
            {gateFailures.map((failure, idx) => (
              <li key={idx}>
                <strong>{failure.gate}:</strong> {failure.message}
              </li>
            ))}
          </ul>
        </section>
      )}

      {candidateVersion && (
        <div style={{ marginTop: "12px", fontSize: "11px", color: "var(--text-muted)" }}>
          <span>Candidate: <strong>{candidateVersion.candidate_id}</strong> · </span>
          <span>Version: <strong>{candidateVersion.version}</strong> · </span>
          <span>Revision: <strong>{candidateVersion.revision}</strong></span>
        </div>
      )}

      {/* Operator Action Buttons */}
      <section className="command-card">
        <h3>Execute Guarded Operations</h3>
        <div className="command-actions">
          <Button
            variant="secondary"
            onClick={handlePauseEntry}
            disabled={inFlight}
          >
            <Pause size={15} style={{ marginRight: "6px" }} />
            Pause Entry
          </Button>

          <Button
            variant="primary"
            onClick={handleResume}
            disabled={inFlight || gateFailures.length > 0}
          >
            <Play size={15} style={{ marginRight: "6px" }} />
            Manual Resume
          </Button>

          <Button
            variant="destructive"
            onClick={handleKillSwitch}
            disabled={inFlight}
          >
            <ShieldWarning size={15} style={{ marginRight: "6px" }} />
            Emergency Kill Switch
          </Button>

          <Button
            variant="secondary"
            onClick={handleProposeAllocation}
            disabled={inFlight}
          >
            <PlusCircle size={15} style={{ marginRight: "6px" }} />
            Propose Allocation Update
          </Button>

          <Button
            variant="secondary"
            onClick={() => handleApproveProposal("prop-active")}
            disabled={inFlight || staleProposal}
          >
            <CheckCircle size={15} style={{ marginRight: "6px" }} />
            Approve Allocation Proposal
          </Button>

          <Button
            variant="secondary"
            onClick={() => handleDrainStrategy("strat-candidate-1")}
            disabled={inFlight}
          >
            <HandPalm size={15} style={{ marginRight: "6px" }} />
            Drain Strategy
          </Button>
        </div>
      </section>

      {/* Single Outcome / Receipt Display (AC2) */}
      {receipt && (
        <section className="data-panel" style={{ marginTop: "14px" }}>
          <div className="panel-heading">
            <h2>Command Execution Receipt</h2>
            <div className="status-cell">
              <span className={`status-value ${receipt.status === "APPLIED" || receipt.status === "ACCEPTED" ? "good" : "critical"}`}>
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
            <dt>Expected Revision</dt>
            <dd>{receipt.expected_revision}</dd>
            <dt>Effective Revision</dt>
            <dd>{receipt.effective_revision ?? "N/A"}</dd>
            <dt>Executed At</dt>
            <dd>{receipt.created_at_utc}</dd>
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
      {pendingCommand && (
        <ConfirmationModal
          isOpen={modalOpen}
          title={`Confirm ${pendingCommand.type}`}
          commandType={pendingCommand.type}
          expectedRevision={currentRevision}
          requestId={activeRequestId ?? ""}
          reason={pendingCommand.reason}
          impactDetails={pendingCommand.impact}
          onConfirm={confirmPendingCommand}
          onCancel={() => {
            setModalOpen(false);
            setPendingCommand(null);
            setActiveRequestId(null);
          }}
          isSubmitting={inFlight}
        />
      )}
    </div>
  );
}
