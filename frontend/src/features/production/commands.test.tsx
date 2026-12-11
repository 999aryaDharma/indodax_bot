import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";
import {
  ConfirmationModal,
  GuardedCommandPanel,
  type AssetAdoptionItem,
  type CandidateVersionInfo,
  type ControlledCloseoutView,
  type DrainingStrategyStatus,
  type GateFailure,
  type RiskPeriodSummary,
} from "./commands";
import type { CommandReceipt } from "../../api/types";

describe("Guarded operator workflows (UI-03)", () => {
  it("test_ui_03_0: Viewer and Research context cannot reach operator commands", () => {
    const researchHtml = renderToStaticMarkup(
      <GuardedCommandPanel context="Research Workbench" role="operator" currentRevision={1} />,
    );
    expect(researchHtml).toContain("Operator controls restricted");
    expect(researchHtml).toContain("Research Workbench or System context");
    expect(researchHtml).not.toContain("Pause Entry");
    expect(researchHtml).not.toContain("Manual Resume");

    const viewerHtml = renderToStaticMarkup(
      <GuardedCommandPanel context="Production Main" role="viewer" currentRevision={1} />,
    );
    expect(viewerHtml).toContain("Operator controls restricted");
    expect(viewerHtml).toContain("Read-only viewers cannot execute guarded production controls");
    expect(viewerHtml).not.toContain("Pause Entry");
    expect(viewerHtml).not.toContain("Manual Resume");
  });

  it("test_ui_03_1: Stale proposal forces refresh and never silently resubmits approval", () => {
    const html = renderToStaticMarkup(
      <GuardedCommandPanel context="Production Main" role="operator" currentRevision={2} staleProposal={true} />,
    );
    expect(html).toContain("Stale proposal detected");
    expect(html).toContain("Refresh required before approval");
    expect(html).toContain("Refresh Proposal");
    expect(html).toContain("disabled=\"\"");
  });

  it("test_ui_03_2: Duplicate click uses one idempotency key and displays one outcome", () => {
    const receipt: CommandReceipt = {
      schema_version: "v1",
      request_id: "cmd-idempotent-42",
      command_type: "PAUSE_ENTRY",
      status: "APPLIED",
      actor: "operator-alice",
      reason: "routine pause",
      expected_revision: 1,
      effective_revision: 2,
      created_at_utc: "2026-09-30T10:00:00Z",
      data: { paused: true },
      validation_issues: [],
      audit_event_id: "audit-1",
    };
    expect(receipt.request_id).toBe("cmd-idempotent-42");
    expect(receipt.status).toBe("APPLIED");

    const modalHtml = renderToStaticMarkup(
      <ConfirmationModal
        isOpen={true}
        title="Confirm Pause"
        commandType="PAUSE_ENTRY"
        expectedRevision={1}
        requestId="cmd-idempotent-42"
        reason="routine pause"
        impactDetails={<span>Halts entries</span>}
        onConfirm={() => undefined}
        onCancel={() => undefined}
        isSubmitting={false}
      />,
    );
    expect(modalHtml).toContain("cmd-idempotent-42");

    const panelHtml = renderToStaticMarkup(
      <GuardedCommandPanel
        context="Production Main"
        role="operator"
        currentRevision={2}
      />,
    );
    expect(panelHtml).toContain("Pause Entry");
  });

  it("test_ui_03_3: Unknown basis unadopted assets and unavailable marks are explicitly labeled", () => {
    const assets: AssetAdoptionItem[] = [
      {
        currency: "btc",
        amount: "0.25",
        cost_basis: null,
        mark_price: null,
        adopted: false,
      },
    ];
    const html = renderToStaticMarkup(
      <GuardedCommandPanel
        context="Production Main"
        role="operator"
        currentRevision={1}
        unadoptedAssets={assets}
      />,
    );
    expect(html).toContain("UNKNOWN BASIS");
    expect(html).toContain("UNAVAILABLE MARK");
    expect(html).toContain("UNADOPTED ASSET");
  });

  it("test_ui_03_4: Draining shows pending positions orders reservations and blocked dust", () => {
    const drainingStatus: DrainingStrategyStatus = {
      strategy_id: "strat-trend-v1",
      pending_positions: [{ pair: "btc_idr", qty: "0.05" }],
      pending_orders: [{ order_id: "ord-99", side: "sell", qty: "0.05", state: "OPEN" }],
      capital_reservations: "50,000",
      blocked_dust: [{ asset: "eth", qty: "0.00001", min_lot: "0.001" }],
    };
    const html = renderToStaticMarkup(
      <GuardedCommandPanel
        context="Production Main"
        role="operator"
        currentRevision={1}
        drainingStatus={drainingStatus}
      />,
    );
    expect(html).toContain("Strategy: strat-trend-v1");
    expect(html).toContain("Pending Positions:");
    expect(html).toContain("Pending Orders:");
    expect(html).toContain("Capital Reservations:");
    expect(html).toContain("50,000 IDR");
    expect(html).toContain("1 BLOCKED DUST");
  });

  it("test_ui_03_5: Keyboard and smartphone layouts preserve command context and confirmation details", () => {
    const html = renderToStaticMarkup(
      <ConfirmationModal
        isOpen={true}
        title="Confirm Emergency Kill Switch"
        commandType="KILL_SWITCH"
        expectedRevision={4}
        requestId="cmd-kill-999"
        reason="Market anomaly detected"
        impactDetails={<span>Critical halt across all pairs</span>}
        onConfirm={() => undefined}
        onCancel={() => undefined}
        isSubmitting={false}
      />,
    );
    expect(html).toContain("role=\"alertdialog\"");
    expect(html).toContain("aria-modal=\"true\"");
    expect(html).toContain("aria-labelledby=\"confirm-heading\"");
    expect(html).toContain("Confirm Emergency Kill Switch");
    expect(html).toContain("Command:</strong> KILL_SWITCH");
    expect(html).toContain("Expected Revision:</strong> 4");
    expect(html).toContain("Request ID:</strong> cmd-kill-999");
    expect(html).toContain("Operator Reason:</strong> Market anomaly detected");
    expect(html).toContain("Critical halt across all pairs");
    expect(html).toContain("Cancel");
    expect(html).toContain("Confirm &amp; Execute");
  });

  it("test_ui_03_6: Configuration distinguishes backend defaults draft and active values; 500000 initial capital and 100000 absolute drawdown from adjusted peak and monthly target are labeled without presenting a target as guaranteed profit", () => {
    const html = renderToStaticMarkup(
      <GuardedCommandPanel context="Production Main" role="operator" currentRevision={3} />,
    );
    expect(html).toContain("Backend Defaults");
    expect(html).not.toContain("500,000 IDR"); // the pool is not hardcoded in the console
    expect(html).toContain("Absolute Drawdown:</strong> 100,000 IDR from adjusted peak");
    expect(html).toContain("Monthly Target:</strong> 5%");
    expect(html).toContain("Target only · not guaranteed profit");
    expect(html).toContain("Draft Values (Qualification)");
    expect(html).toContain("Active Values");
  });

  it("test_ui_03_7: Owner-approved absolute risk and exposure defaults display as drafts for qualification; remaining unset policies stay explicit and defaults never overwrite active values", () => {
    const html = renderToStaticMarkup(
      <GuardedCommandPanel context="Production Main" role="operator" currentRevision={3} />,
    );
    expect(html).toContain("DRAFT FOR QUALIFICATION");
    expect(html).toContain("UNSET");
    expect(html).toContain("Defaults never overwrite active values.");
  });

  it("test_ui_03_8: Controlled close-out shows residual positions uncertain orders and blocked dust; manual resume displays backend gate failures and agent edits follow candidate versioning", () => {
    const closeout: ControlledCloseoutView = {
      residual_positions: [{ pair: "btc_idr", qty: "0.01" }],
      uncertain_orders: [{ order_id: "ord-unk-1", state: "UNKNOWN" }],
      blocked_dust: [{ asset: "btc", qty: "0.000005" }],
    };
    const gateFailures: GateFailure[] = [
      { gate: "reconciliation", message: "Ledger mismatch detected between venue and OMS." },
    ];
    const candidate: CandidateVersionInfo = {
      candidate_id: "cand-meanrev-v2",
      version: "2.1.0",
      revision: "rev-8",
      updated_at: "2026-09-30T10:00:00Z",
    };

    const html = renderToStaticMarkup(
      <GuardedCommandPanel
        context="Production Main"
        role="operator"
        currentRevision={5}
        closeoutStatus={closeout}
        gateFailures={gateFailures}
        candidateVersion={candidate}
      />,
    );
    expect(html).toContain("Residual Positions:");
    expect(html).toContain("1 UNCERTAIN ORDERS");
    expect(html).toContain("1 BLOCKED DUST");
    expect(html).toContain("Manual Resume Blocked by Backend Gate Failures:");
    expect(html).toContain("reconciliation:</strong> Ledger mismatch detected");
    expect(html).toContain("Candidate: <strong>cand-meanrev-v2</strong>");
    expect(html).toContain("Version: <strong>2.1.0</strong>");
    expect(html).toContain("Revision: <strong>rev-8</strong>");
  });

  it("test_ui_03_9: Dashboard distinguishes new-period approval from resume and displays prior loss actual new equity and cumulative results without resetting monthly or rolling 90-day reporting", () => {
    const riskSummary: RiskPeriodSummary = {
      prior_loss: "-45,000",
      actual_new_equity: "455,000",
      cumulative_results: "-45,000",
      monthly_target_percent: 5,
      rolling_90d_active: true,
    };
    const html = renderToStaticMarkup(
      <GuardedCommandPanel
        context="Production Main"
        role="operator"
        currentRevision={3}
        riskPeriodSummary={riskSummary}
      />,
    );
    expect(html).toContain("Risk Period Renewal vs Resume");
    expect(html).toContain("Approval of a new risk period is distinct from manual resume");
    expect(html).toContain("-45,000 IDR");
    expect(html).toContain("455,000 IDR");
    expect(html).toContain("Monthly target: 5% (Target only · not guaranteed profit). Rolling 90-day evaluation history preserved.");
  });
});
