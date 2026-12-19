// @vitest-environment jsdom
// Audit 2026-12-10 UI findings: approval outcome, Halt always reachable, banner states, Resume checklist.
import { act } from "react";
import { createRoot, type Root } from "react-dom/client";
import { renderToStaticMarkup } from "react-dom/server";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { ApprovalsPage, decisionLabel, driftRule } from "./approvals";
import { OperationsPage, resumeChecks } from "./pages";
import { KILL_SWITCH_IMPACT, PAUSE_ENTRY_IMPACT } from "./commands";
import { safetyState, STALE_AFTER_FAILURES, type ProductionStatus } from "../../app/status";
import { blockingReason } from "./Today";
import { formatAmount } from "../../lib/format";

const fixtures = import.meta.glob("../../api/__fixtures__/production/*.json", { eager: true, import: "default" }) as Record<string, any>;
const fx = (name: string) => structuredClone(fixtures[`../../api/__fixtures__/production/${name}.json`]);
const NOW = new Date(new Date(fx("approvals").data.pending[0].created_at).getTime() + 1000);

let container: HTMLDivElement, root: Root;
beforeEach(() => {
  vi.stubGlobal("IS_REACT_ACT_ENVIRONMENT", true);
  container = document.createElement("div"); document.body.append(container); root = createRoot(container);
});
afterEach(async () => { await act(async () => root.unmount()); container.remove(); vi.unstubAllGlobals(); });

const render = async (node: React.ReactNode) => { await act(async () => root.render(node)); await act(async () => { await Promise.resolve(); }); };
const button = (name: string) => [...document.body.querySelectorAll<HTMLButtonElement>("button")].find((b) => b.textContent?.trim() === name);
const typeInto = async (el: HTMLInputElement, value: string) => act(async () => {
  const view = el.ownerDocument.defaultView!;
  Object.getOwnPropertyDescriptor(view.HTMLInputElement.prototype, "value")!.set!.call(el, value);
  el.dispatchEvent(new view.Event("input", { bubbles: true }));
});
function serve(routes: Record<string, unknown>, posts: any[] = []) {
  vi.stubGlobal("fetch", vi.fn(async (url: string, init?: RequestInit) => {
    if (init?.method === "POST") { posts.push(JSON.parse(String(init.body))); return new Response(JSON.stringify(routes[`POST ${url}`] ?? {})); }
    const hit = Object.entries(routes).find(([key]) => url.startsWith(key));
    if (!hit) throw new Error(`unexpected ${url}`);
    return new Response(JSON.stringify(hit[1]));
  }));
}

describe("C1: approval is not execution", () => {
  it("labels what became of each approval", () => {
    const row = fx("approvals-after").data.recent.find((r: any) => r.status === "APPROVED");
    expect(decisionLabel({ ...row, execution_state: "BLOCKED", execution_reason: "ASK_DRIFT" })).toBe("APPROVED → BLOCKED (ASK DRIFT)");
    expect(decisionLabel({ ...row, execution_state: "FILLED", execution_reason: null })).toBe("APPROVED → FILLED");
    expect(decisionLabel({ ...row, execution_state: "EXPIRED", execution_reason: "ENTRIES_PAUSED" })).toBe("APPROVED → EXPIRED (ENTRIES PAUSED)");
    expect(decisionLabel({ ...row, status: "REJECTED", execution_state: null })).toBe("REJECTED");
  });

  it("shows the outcome in Recent decisions and the drift rule, fees and pool share on the card", async () => {
    const view = fx("approvals-after");
    const approved = view.data.recent.find((r: any) => r.status === "APPROVED");
    approved.execution_state = "BLOCKED"; approved.execution_reason = "LIQUIDITY";
    view.data.pending = fx("approvals").data.pending;
    serve({ "/api/v1/production/approvals": view, "/api/v1/production/command-state": fx("command-state") });
    await render(<ApprovalsPage now={NOW} />);
    expect(container.querySelector('[aria-label="Recent decisions"]')!.textContent).toContain("BLOCKEDafter APPROVED · LIQUIDITY");
    const card = container.querySelector<HTMLElement>('[data-proposal-side="buy"]')!.textContent!;
    expect(card).toContain("Runs only if ask ≤ Rp 1.003.000.000 (entry +0,3%) before");
    expect(card).toContain("Rp 59.400");     // estimated fees at the trader's rate
    expect(card).toContain("Rp 259.400");    // risk incl. fees
    expect(card).toContain("2000,00% of pool");
    expect(card).toContain("MANUAL_APPROVAL");
  });

  it("drift rule never invents a ceiling", () => {
    expect(driftRule({ ...fx("approvals").data.pending[0], max_entry_price: null })).toBe("Submit price rule unavailable");
  });
});

describe("I3: decision flow", () => {
  it("needs a reason to reject, fills it from a chip, clears it after the decision and blocks confirm once expired", async () => {
    const posts: any[] = [];
    serve({
      "/api/v1/production/approvals": fx("approvals"),
      "/api/v1/production/command-state": fx("command-state"),
      "POST /api/v1/production/commands/approvals/decide": { ...fx("approval-decide-receipt"), status: "REJECTED" },
    }, posts);
    await render(<ApprovalsPage now={NOW} />);
    const card = () => container.querySelector<HTMLElement>('[data-proposal-side="buy"]')!;
    const reject = () => [...card().querySelectorAll("button")].find((b) => b.textContent === "Reject")!;
    expect(reject().disabled).toBe(true);
    await act(async () => button("Not convinced by the setup")!.click());
    const input = container.querySelector<HTMLInputElement>('[aria-label="Operator reason"]')!;
    expect(input.value).toBe("Not convinced by the setup");
    expect(reject().disabled).toBe(false);
    await act(async () => reject().click());
    expect(document.body.textContent).toContain("Expires in");
    await act(async () => button("Confirm & Execute")!.click());
    expect(posts[0]).toMatchObject({ decision: "REJECT", reason: "Not convinced by the setup" });
    expect(container.querySelector<HTMLInputElement>('[aria-label="Operator reason"]')!.value).toBe("");

    await typeInto(container.querySelector<HTMLInputElement>('[aria-label="Operator reason"]')!, "Plan and risk reviewed");
    await act(async () => [...card().querySelectorAll("button")].find((b) => b.textContent === "Approve")!.click());
    await render(<ApprovalsPage now={new Date(NOW.getTime() + 3 * 3600_000)} />);
    expect(button("Confirm & Execute")?.disabled ?? true).toBe(true);
  });
});

describe("C2/I9/I10: Halt survives a failed overview read", () => {
  it("renders the kill switch card although the overview failed", () => {
    const control = { status: "ready" as const, commandState: { ...fx("command-state").data, kill_switch_active: false }, balances: [] };
    const html = renderToStaticMarkup(<OperationsPage response={null} state="error" message="Overview down" now={NOW} reload={() => undefined} control={control} />);
    expect(html).toContain("Could not load Production data");
    expect(html).toContain("Emergency Kill Switch");
    expect(html).toContain("Pause Entry");
    expect(html.indexOf("Emergency Kill Switch")).toBeLessThan(html.indexOf("Could not load Production data"));
    expect(html).not.toContain("Reset Kill Switch");
    expect(html).toContain("Resume preconditions");
  });

  it("checklist reports unknown as unknown and failures as failures", () => {
    const checks = resumeChecks({ ...fx("overview").data, unknown_orders_count: 2, reconciliation_status: "AVAILABLE", reconciliation_healthy: true, release_verified: true }, { ...fx("command-state").data, kill_switch_active: true }, NOW);
    expect(checks.map((c) => [c.label, c.ok])).toEqual([["Reconciliation", true], ["UNKNOWN orders", false], ["Kill switch", false], ["Release verified", true]]);
    // An AVAILABLE read that reports a mismatch must not pass.
    const mismatch = resumeChecks({ ...fx("overview").data, reconciliation_status: "AVAILABLE", reconciliation_healthy: false }, undefined, NOW);
    expect(mismatch[0]).toMatchObject({ ok: false, value: expect.stringContaining("MISMATCH") });
    expect(resumeChecks(undefined, undefined, NOW).every((c) => c.ok === null)).toBe(true);
  });

  it("kill switch copy: take-profit and strategy exits stop, the protective stop-loss still fires", () => {
    expect(KILL_SWITCH_IMPACT).toContain("blocks entries, take-profit and strategy exits");
    expect(KILL_SWITCH_IMPACT).toContain("protective stop-loss still fires");
    expect(KILL_SWITCH_IMPACT).not.toMatch(/NOT protected/);
    expect(PAUSE_ENTRY_IMPACT).toContain("stop/target exits stay active");
    expect(PAUSE_ENTRY_IMPACT).not.toMatch(/halt/i);
    const control = { status: "ready" as const, commandState: { ...fx("command-state").data, kill_switch_active: false }, balances: [] };
    const html = renderToStaticMarkup(<OperationsPage response={null} state="error" message="x" now={NOW} reload={() => undefined} control={control} />);
    expect(html).toContain("protective stop-loss still fires");
    expect(html).toContain("Use this when you only want to stop new entries");
  });
});

describe("I5: banner states", () => {
  const base: ProductionStatus = { overview: null, reconciliation: null, risk: null, command: null, observedAt: null, failures: 0 };
  const overview = { ...fx("overview").data, risk_status: "HEALTHY" };
  it("shows RECOVERY with a Resume action, PAUSED, and STALE after failed polls", () => {
    expect(safetyState({ ...base, overview: { ...overview, mode: "RECOVERY" } })).toMatchObject({ title: "RECOVERY", action: { label: "Go to Resume" } });
    expect(safetyState({ ...base, overview, command: { ...fx("command-state").data, entries_paused: true } })?.title).toBe("ENTRIES PAUSED");
    const stale = safetyState({ ...base, failures: STALE_AFTER_FAILURES, observedAt: new Date(NOW.getTime() - 60_000) }, NOW);
    expect(stale?.title).toBe("STATUS STALE");
    expect(stale?.detail).toContain("1m ago");
  });
  it("keeps priority: a kill switch outranks recovery", () => {
    expect(safetyState({ ...base, overview: { ...overview, mode: "RECOVERY" }, command: { ...fx("command-state").data, kill_switch_active: true } })?.title).toBe("HALTED");
  });
});

describe("I8/I7 helpers", () => {
  it("names why entries are blocked", () => {
    const status = { overview: { ...fx("overview").data, mode: "MANUAL_APPROVAL" }, reconciliation: null, risk: null, command: { ...fx("command-state").data, entries_paused: true }, observedAt: null };
    expect(blockingReason(status)).toBe("Entries paused");
    expect(blockingReason({ ...status, overview: { ...status.overview, mode: "RECOVERY" } })).toBe("Mode RECOVERY: no new orders until Resume");
    const open = { ...status, command: { ...status.command, entries_paused: false } };
    expect(blockingReason(open)).toBeNull();
    expect(blockingReason({ ...open, overview: { ...open.overview, reconciliation_healthy: false } })).toBe("Reconciliation mismatch: no new orders until it matches");
    expect(blockingReason({ ...open, overview: { ...open.overview, unknown_orders_count: 1 } })).toBe("1 UNKNOWN order: reconcile before new orders");
  });
  it("formats amounts the Indonesian way", () => {
    expect(formatAmount(1234567.4)).toBe("1.234.567");
    expect(formatAmount(null)).toBe("—");
  });
});
