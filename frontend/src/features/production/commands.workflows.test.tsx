// @vitest-environment jsdom
import { chooseOption } from "../../test/kumoSelect";
import { act } from "react";
import { createRoot, type Root } from "react-dom/client";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { GuardedCommandPanel } from "./commands";
import type {
  AdoptionView,
  BalanceView,
  CommandReceipt,
  CommandStateView,
  ResourceEvidence,
} from "../../api/types";

let container: HTMLDivElement;
let root: Root;
let responses: CommandReceipt[];
let fetcher: ReturnType<typeof vi.fn>;

const evidence = (status: ResourceEvidence["status"] = "AVAILABLE"): ResourceEvidence => ({
  status,
  source: "production.command_store",
  source_revision: "command:7/adoption:2",
  as_of: "2026-09-30T10:00:00Z",
  source_updated_at: null,
  freshness: status === "AVAILABLE" ? "FRESH" : "UNKNOWN",
  reason: status === "AVAILABLE" ? null : "COMMANDS_NOT_ENABLED",
});
const state = (over: Partial<CommandStateView> = {}): CommandStateView => ({
  evidence: evidence(),
  command_revision: 7,
  entries_paused: false,
  adoption_revision: 2,
  command_store_durable: false,
  can_control: true,
  command_scope: null,
  ...over,
});
const receipt = (over: Partial<CommandReceipt> = {}): CommandReceipt => ({
  schema_version: "v1",
  request_id: "r",
  command_type: "pause-entry",
  status: "APPLIED",
  actor: "operator",
  reason: "x",
  expected_revision: 7,
  effective_revision: 8,
  created_at_utc: "2026-09-30T10:00:00Z",
  data: null,
  validation_issues: [],
  audit_event_id: "audit-1",
  ...over,
});
const hash = "a".repeat(64);
const adoption = (over: Partial<AdoptionView> = {}): AdoptionView => ({
  evidence: evidence(),
  revision: 2,
  owned_assets: [],
  pending_proposals: [],
  latest_adoption_id: null,
  latest_approved_at: null,
  latest_release_ref: null,
  ...over,
});
const balances: BalanceView[] = [
  { currency: "idr", available: "1000000", hold: "0", total: "1000000" },
  { currency: "btc", available: "0.05", hold: "0", total: "0.05" },
];

beforeEach(() => {
  vi.stubGlobal("IS_REACT_ACT_ENVIRONMENT", true);
  container = document.createElement("div");
  document.body.append(container);
  root = createRoot(container);
  responses = [receipt()];
  fetcher = vi.fn(async () => new Response(JSON.stringify(responses.shift() ?? receipt())));
  vi.stubGlobal("fetch", fetcher);
});
afterEach(async () => {
  await act(async () => root.unmount());
  container.remove();
  vi.unstubAllGlobals();
});

const render = async (props: Partial<React.ComponentProps<typeof GuardedCommandPanel>> = {}) =>
  act(async () =>
    root.render(
      <GuardedCommandPanel
        context="Production Main"
        role="operator"
        currentRevision={1}
        commandState={state()}
        {...props}
      />,
    ),
  );
const byLabel = <T extends HTMLElement>(label: string) =>
  container.querySelector<T>(`[aria-label="${label}"]`) ??
  document.body.querySelector<T>(`[aria-label="${label}"]`);
const button = (name: string) =>
  [...document.body.querySelectorAll<HTMLButtonElement>("button")].find(
    (b) => b.textContent?.trim() === name,
  );
const setValue = async (el: HTMLInputElement | HTMLTextAreaElement | HTMLSelectElement, value: string) =>
  act(async () => {
    const view = el.ownerDocument.defaultView!;
    const Ctor =
      el.tagName === "TEXTAREA"
        ? view.HTMLTextAreaElement
        : el.tagName === "SELECT"
          ? view.HTMLSelectElement
          : view.HTMLInputElement;
    Object.getOwnPropertyDescriptor(Ctor.prototype, "value")!.set!.call(el, value);
    el.dispatchEvent(new view.Event(el.tagName === "SELECT" ? "change" : "input", { bubbles: true }));
  });
const click = async (el: HTMLElement | undefined) => {
  expect(el).toBeDefined();
  await act(async () => el!.click());
};
const lastCall = () => {
  const [url, init] = fetcher.mock.calls.at(-1)!;
  return { url: url as string, body: JSON.parse((init as RequestInit).body as string) };
};
const typeReason = (text = "Operator reviewed incident 42") =>
  setValue(byLabel<HTMLTextAreaElement>("Operator reason")!, text);

describe("capability and fence state", () => {
  it("shows no controls when the caller lacks production.control", async () => {
    await render({ commandState: state({ can_control: false }) });
    expect(container.textContent).toContain("Operator controls unavailable for this identity");
    expect(button("Pause Entry")).toBeUndefined();
    expect(byLabel("Operator reason")).toBeNull();
  });

  it("explains disabled commands instead of showing dead buttons", async () => {
    await render({ commandState: state({ evidence: evidence("UNAVAILABLE"), command_revision: null, can_control: false }) });
    expect(container.textContent).toContain("Guarded commands are not enabled on this Production API");
    expect(button("Pause Entry")).toBeUndefined();
  });

  it("displays the real fences and warns that the command store is not durable", async () => {
    await render();
    expect(container.textContent).toContain("Command revision 7");
    expect(container.textContent).toContain("Adoption revision 2");
    expect(container.textContent).toContain("not durable");
  });

  it("keeps hook order stable when the context switches", async () => {
    await render({ context: "Research Workbench" });
    expect(container.textContent).toContain("Operator controls restricted");
    await render({ context: "Production Main" });
    expect(button("Pause Entry")).toBeDefined();
    await render({ context: "System" });
    expect(container.textContent).toContain("Operator controls restricted");
  });
});

describe("local sandbox scope", () => {
  it("shows an unmissable notice that sandbox commands never reach live trading", async () => {
    await render({ commandState: state({ command_scope: "LOCAL_SANDBOX" }) });
    const notice = container.querySelector('[role="note"][aria-label="Local sandbox"]');
    expect(notice).not.toBeNull();
    expect(notice!.textContent).toContain("Local sandbox");
    expect(notice!.textContent).toContain("do not reach the exchange or the live trading system");
    expect(button("Pause Entry")).toBeDefined();
  });

  it("repeats the sandbox scope in the confirmation dialog", async () => {
    await render({ commandState: state({ command_scope: "LOCAL_SANDBOX" }) });
    await typeReason("Local sandbox rehearsal of a pause");
    await click(button("Pause Entry"));
    const dialog = document.body.querySelector('[role="alertdialog"]');
    expect(dialog!.textContent).toContain("Local sandbox: this changes local state only");
  });

  it("shows no sandbox notice for a real command surface", async () => {
    await render();
    expect(container.querySelector('[aria-label="Local sandbox"]')).toBeNull();
  });
});

describe("operator reason and confirmation", () => {
  it("blocks commands until the operator writes a reason", async () => {
    await render();
    expect(button("Pause Entry")!.disabled).toBe(true);
    await typeReason("short");
    expect(button("Pause Entry")!.disabled).toBe(true);
    await typeReason();
    expect(button("Pause Entry")!.disabled).toBe(false);
  });

  it("sends the typed reason with the real revision and refreshes state afterwards", async () => {
    const onStateChanged = vi.fn();
    await render({ onStateChanged });
    await typeReason("Venue latency spike, pausing entries");
    await click(button("Pause Entry"));
    expect(document.body.textContent).toContain("Venue latency spike, pausing entries");
    await click(button("Confirm & Execute"));

    const { url, body } = lastCall();
    expect(url).toBe("/api/v1/production/commands/pause-entry");
    expect(body).toMatchObject({ reason: "Venue latency spike, pausing entries", expected_revision: 7 });
    expect(container.textContent).toContain("APPLIED");
    expect(onStateChanged).toHaveBeenCalledTimes(1);
  });

  it("requires typing HALT before the kill switch can be confirmed", async () => {
    await render();
    await typeReason("Exchange anomaly, halting everything");
    await click(button("Emergency Kill Switch"));
    expect(button("Confirm & Execute")!.disabled).toBe(true);
    await setValue(byLabel<HTMLInputElement>("Type HALT to confirm")!, "halt now");
    expect(button("Confirm & Execute")!.disabled).toBe(true);
    await setValue(byLabel<HTMLInputElement>("Type HALT to confirm")!, "HALT");
    expect(button("Confirm & Execute")!.disabled).toBe(false);
    responses = [receipt({ command_type: "kill-switch" })];
    await click(button("Confirm & Execute"));
    expect(lastCall().url).toBe("/api/v1/production/commands/kill-switch");
  });

  it("offers a kill-switch reset only while the switch is engaged", async () => {
    await render();
    expect(button("Reset Kill Switch")).toBeUndefined();
    await render({ killSwitchActive: true });
    expect(button("Reset Kill Switch")).toBeDefined();
  });

  it("requires typing RESET and posts to the reset command", async () => {
    await render({ killSwitchActive: true });
    await typeReason("Reconciliation is clean after review");
    await click(button("Reset Kill Switch"));
    expect(button("Confirm & Execute")!.disabled).toBe(true);
    await setValue(byLabel<HTMLInputElement>("Type RESET to confirm")!, "reset");
    expect(button("Confirm & Execute")!.disabled).toBe(true);
    await setValue(byLabel<HTMLInputElement>("Type RESET to confirm")!, "RESET");
    responses = [receipt({ command_type: "kill-switch/reset" })];
    await click(button("Confirm & Execute"));
    expect(lastCall().url).toBe("/api/v1/production/commands/kill-switch/reset");
    expect(lastCall().body).toMatchObject({ expected_revision: 7 });
  });

  it("lists the evidence gates that blocked a reset and states that resume is separate", async () => {
    responses = [
      receipt({
        command_type: "kill-switch/reset",
        status: "BLOCKED",
        validation_issues: ["RECONCILIATION_GATE_FAILED", "UNKNOWN_ORDERS_EXIST"],
      }),
    ];
    await render({ killSwitchActive: true });
    await typeReason("Reconciliation is clean after review");
    await click(button("Reset Kill Switch"));
    await setValue(byLabel<HTMLInputElement>("Type RESET to confirm")!, "RESET");
    await click(button("Confirm & Execute"));
    expect(container.textContent).toContain("Kill-switch reset blocked");
    expect(container.textContent).toContain("RECONCILIATION_GATE_FAILED");
    expect(container.textContent).toContain("UNKNOWN_ORDERS_EXIST");
  });

  it("explains that a successful reset does not resume trading", async () => {
    responses = [receipt({ command_type: "kill-switch/reset", data: { kill_switch_active: false, next_step: "Entries stay paused: run Resume once its own gates pass." } })];
    await render({ killSwitchActive: true });
    await typeReason("Reconciliation is clean after review");
    await click(button("Reset Kill Switch"));
    await setValue(byLabel<HTMLInputElement>("Type RESET to confirm")!, "RESET");
    await click(button("Confirm & Execute"));
    expect(container.textContent).toContain("does not resume trading");
  });

  it("lists the backend gate failures when resume is blocked", async () => {
    responses = [
      receipt({
        command_type: "resume",
        status: "BLOCKED",
        validation_issues: ["RISK_VALUATION_AUTHORITY_UNAVAILABLE", "RECONCILIATION_AUTHORITY_UNAVAILABLE"],
      }),
    ];
    await render();
    await typeReason("Resume after reviewed incident");
    await click(button("Manual Resume"));
    await click(button("Confirm & Execute"));
    expect(container.textContent).toContain("Manual Resume Blocked by Backend Gate Failures");
    expect(container.textContent).toContain("RISK_VALUATION_AUTHORITY_UNAVAILABLE");
    expect(container.textContent).toContain("RECONCILIATION_AUTHORITY_UNAVAILABLE");
  });

  it("surfaces a revision conflict instead of silently resubmitting", async () => {
    fetcher.mockResolvedValueOnce(
      new Response(JSON.stringify({ detail: { code: "STALE_REVISION", message: "Expected revision 7 != current 8" } }), { status: 409 }),
    );
    await render();
    await typeReason();
    await click(button("Pause Entry"));
    await click(button("Confirm & Execute"));
    expect(container.textContent).toContain("Expected revision 7 != current 8");
    expect(fetcher).toHaveBeenCalledTimes(1);
  });
});

describe("strategy drain", () => {
  it("drains only a strategy the operator names", async () => {
    responses = [receipt({ command_type: "drain" })];
    await render();
    await typeReason("Strategy underperforming, draining");
    expect(button("Drain Strategy")!.disabled).toBe(true);
    await setValue(byLabel<HTMLInputElement>("Strategy ID to drain")!, "trend-v1");
    await click(button("Drain Strategy"));
    await click(button("Confirm & Execute"));
    expect(lastCall().url).toBe("/api/v1/production/commands/strategies/trend-v1/drain");
    expect(lastCall().body).toMatchObject({ strategy_id: "trend-v1", expected_revision: 7 });
  });
});

describe("allocation workflow", () => {
  const fill = async (values: Record<string, string>) => {
    for (const [label, value] of Object.entries(values)) await setValue(byLabel<HTMLInputElement>(label)!, value);
  };
  const proposalReceipt = (issues: string[] = []) =>
    receipt({
      command_type: "allocation/propose",
      status: "ACCEPTED",
      effective_revision: 7,
      validation_issues: issues,
      data: {
        proposal_id: "prop-alloc-1",
        proposal_hash: hash,
        revision: 7,
        validation_issues: issues,
        defaults: { absolute_drawdown_allowance: "100000", absolute_drawdown_allowance_source: "PRODUCT_DEFAULT", adjusted_peak_equity: null, valuation_authority: "UNAVAILABLE" },
      },
    });

  it("sends the structured policy draft and keeps the proposal for a hash-bound decision", async () => {
    responses = [proposalReceipt(), receipt({ command_type: "allocation/decide" })];
    await render();
    await typeReason("Quarterly allocation review");
    await fill({
      "Max risk per trade": "10000",
      "Max daily loss": "25000",
      "Absolute drawdown allowance": "100000",
      "Capital ceiling": "1000000",
    });
    await click(button("Propose Allocation Update"));
    await click(button("Confirm & Execute"));

    expect(lastCall().url).toBe("/api/v1/production/commands/allocation/propose");
    expect(lastCall().body).toMatchObject({
      purpose: "ALLOCATION_UPDATE",
      expected_revision: 7,
      policy_draft: { max_risk_per_trade: "10000", max_daily_loss: "25000", absolute_drawdown_allowance: "100000", capital_ceiling: "1000000" },
    });
    expect(container.textContent).toContain("prop-alloc-1");
    expect(container.textContent).toContain("UNAVAILABLE");

    await click(button("Approve Allocation Proposal"));
    await click(button("Confirm & Execute"));
    expect(lastCall().url).toBe("/api/v1/production/commands/allocation/decide");
    expect(lastCall().body).toMatchObject({ proposal_id: "prop-alloc-1", proposal_hash: hash, decision: "APPROVE", expected_revision: 7 });
  });

  it("cannot approve a proposal that carries validation issues", async () => {
    responses = [proposalReceipt(["UNSET_MANDATORY_RISK_SETTING:capital_ceiling"])];
    await render();
    await typeReason("Quarterly allocation review");
    await click(button("Propose Allocation Update"));
    await click(button("Confirm & Execute"));
    expect(container.textContent).toContain("UNSET_MANDATORY_RISK_SETTING:capital_ceiling");
    expect(button("Approve Allocation Proposal")!.disabled).toBe(true);
    expect(button("Reject Allocation Proposal")!.disabled).toBe(false);
  });

  it("treats a proposal from an older revision as stale and blocks approval", async () => {
    responses = [proposalReceipt()];
    await render();
    await typeReason("Quarterly allocation review");
    await click(button("Propose Allocation Update"));
    await click(button("Confirm & Execute"));
    await render({ commandState: state({ command_revision: 8 }) });
    expect(container.textContent).toContain("Stale proposal detected");
    expect(button("Approve Allocation Proposal")!.disabled).toBe(true);
  });

  it("collects the incident review, release and equity for a new risk period", async () => {
    responses = [proposalReceipt()];
    await render();
    await typeReason("New risk period after reviewed incident");
    await chooseOption(byLabel("Allocation purpose")!, "New risk period");
    await fill({ "Incident review reference": "inc-42", "Release reference": "rel-prod-v1", "New initial equity": "1145000" });
    await click(button("Propose Allocation Update"));
    await click(button("Confirm & Execute"));
    expect(lastCall().body).toMatchObject({
      purpose: "NEW_RISK_PERIOD",
      incident_review_ref: "inc-42",
      release_ref: "rel-prod-v1",
      new_initial_equity: "1145000",
    });
    expect(container.textContent).toContain("distinct from manual resume");
  });
});

describe("adoption workflow", () => {
  const pending = {
    proposal_id: "prop-adopt-1",
    proposal_hash: hash,
    snapshot_revision: 2,
    snapshot_server_time: "2026-09-30T10:00:00Z",
    created_at_utc: "2026-09-30T10:00:01Z",
    status: "PROPOSED",
    adopted_assets: [{ pair: "btc_idr", asset: "btc", strategy_id: "s1", quantity: "0.01", cost_basis: null, cost_basis_validity: "UNKNOWN", baseline_price: "1000000000" }],
    unadopted_assets: [{ asset: "btc", pair: "btc_idr", total_qty: "0.04", mark_price: null, exposure_notional: "0" }],
    total_account_exposure: "10000000",
  };

  it("approves a pending proposal bound to its hash and snapshot revision", async () => {
    responses = [receipt({ command_type: "adoption/decide", expected_revision: 2, effective_revision: 3 })];
    await render({ adoption: adoption({ pending_proposals: [pending] }) });
    expect(container.textContent).toContain("prop-adopt-1");
    expect(container.textContent).toContain("UNKNOWN");
    await typeReason("Reviewed holdings and cost basis");
    await setValue(byLabel<HTMLInputElement>("Release reference for adoption approval")!, "rel-prod-v1");
    await click(button("Approve Adoption"));
    await click(button("Confirm & Execute"));
    expect(lastCall().url).toBe("/api/v1/production/commands/adoption/decide");
    expect(lastCall().body).toMatchObject({
      proposal_id: "prop-adopt-1",
      proposal_hash: hash,
      decision: "APPROVE",
      expected_revision: 2,
      release_ref: "rel-prod-v1",
    });
  });

  it("rejects a pending proposal", async () => {
    responses = [receipt({ command_type: "adoption/decide", status: "REJECTED" })];
    await render({ adoption: adoption({ pending_proposals: [pending] }) });
    await typeReason("Cost basis cannot be verified");
    await click(button("Reject Adoption"));
    await click(button("Confirm & Execute"));
    expect(lastCall().body).toMatchObject({ proposal_id: "prop-adopt-1", decision: "REJECT" });
  });

  it("builds a proposal only from account balances the operator explicitly adopts", async () => {
    responses = [receipt({ command_type: "adoption/propose", status: "ACCEPTED" })];
    await render({ adoption: adoption(), accountBalances: balances });
    expect(byLabel("Adopt IDR")).toBeNull();
    await typeReason("Adopt existing BTC under baseline strategy");
    expect(button("Propose Adoption")!.disabled).toBe(true);
    await click(byLabel<HTMLInputElement>("Adopt BTC")!);
    await setValue(byLabel<HTMLInputElement>("Strategy for BTC")!, "s1");
    expect(byLabel<HTMLInputElement>("Quantity for BTC")!.value).toBe("0.05");
    expect(button("Propose Adoption")!.disabled).toBe(true);
    await setValue(byLabel<HTMLInputElement>("Mark price for BTC")!, "1000000000");
    expect(button("Propose Adoption")!.disabled).toBe(false);
    await click(button("Propose Adoption"));
    await click(button("Confirm & Execute"));

    expect(lastCall().url).toBe("/api/v1/production/commands/adoption/propose");
    expect(lastCall().body).toMatchObject({
      expected_revision: 2,
      assignments: [{ pair: "btc_idr", asset: "btc", strategy_id: "s1", quantity: "0.05" }],
      mark_prices: { btc_idr: "1000000000" },
    });
  });

  it("does not offer adoption when the adoption authority is unavailable", async () => {
    await render({ adoption: adoption({ evidence: evidence("UNAVAILABLE"), revision: null }), accountBalances: balances });
    expect(container.textContent).toContain("Adoption authority unavailable");
    expect(button("Propose Adoption")).toBeUndefined();
  });

  it("shows durable ownership of adopted assets", async () => {
    await render({ adoption: adoption({ owned_assets: [pending.adopted_assets[0]], latest_adoption_id: "adopt-1" }) });
    expect(container.textContent).toContain("adopt-1");
    expect(container.textContent).toContain("BTC_IDR");
    expect(container.textContent).toContain("s1");
  });
});

describe("performance evidence", () => {
  it("states that target tracking is unavailable instead of inventing results", async () => {
    await render();
    expect(container.textContent).toContain("Performance evaluation unavailable");
    expect(container.textContent).toContain("Target only · not guaranteed profit");
  });
});
