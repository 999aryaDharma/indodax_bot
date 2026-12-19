// @vitest-environment jsdom
import { act } from "react";
import { createRoot, type Root } from "react-dom/client";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { ApprovalsPage } from "./approvals";

const fixtures = import.meta.glob("../../api/__fixtures__/production/*.json", { eager: true, import: "default" }) as Record<string, any>;
const fx = (name: string) => structuredClone(fixtures[`../../api/__fixtures__/production/${name}.json`]);
const URL_POST = "/api/v1/production/commands/night-permission";

let container: HTMLDivElement, root: Root;
beforeEach(() => {
  vi.stubGlobal("IS_REACT_ACT_ENVIRONMENT", true);
  container = document.createElement("div"); document.body.append(container); root = createRoot(container);
});
afterEach(async () => { await act(async () => root.unmount()); container.remove(); vi.unstubAllGlobals(); });

const button = (name: string) => [...document.body.querySelectorAll<HTMLButtonElement>("button")].find((b) => b.textContent?.trim() === name);
const panel = () => container.querySelector<HTMLElement>('[aria-label="Night permission"]')!;

async function open(night: Record<string, unknown> | null, { can = true, receipt = {} as Record<string, unknown> } = {}) {
  const approvals = fx("approvals");
  approvals.data.night_permission = night && { ...approvals.data.night_permission, starts_at: "2026-12-19T15:00:00Z", ends_at: "2026-12-20T00:00:00Z", ...night };
  const state = fx("command-state");
  state.data.can_control = can;
  const posts: any[] = [];
  vi.stubGlobal("fetch", vi.fn(async (url: string, init?: RequestInit) => {
    if (init?.method === "POST") {
      expect(url).toBe(URL_POST);
      posts.push(JSON.parse(String(init.body)));
      return new Response(JSON.stringify({ ...fx("approval-decide-receipt"), command_type: "night-permission", ...receipt }));
    }
    return new Response(JSON.stringify(url.includes("command-state") ? state : approvals));
  }));
  await act(async () => root.render(<ApprovalsPage now={new Date(approvals.data.pending[0].created_at)} />));
  await act(async () => { await Promise.resolve(); });
  return posts;
}

describe("Night permission", () => {
  it("turns on for one night only after a confirmation that states the limits", async () => {
    const posts = await open({});
    for (const needle of ["OFF", "23:00–08:00 WITA", "2 entries", "8.000"]) expect(panel().textContent).toContain(needle);
    await act(async () => button("Turn on for tonight")!.click());
    expect(posts).toHaveLength(0);
    expect(document.body.textContent).toContain("can lose more");
    await act(async () => button("Confirm & Execute")!.click());
    expect(posts).toHaveLength(1);
    expect(posts[0]).toMatchObject({ active: true });
  });

  it("shows what tonight already used and turns off", async () => {
    const posts = await open({ status: "ACTIVE", used_entries: 1, used_risk_idr: "2999.4" });
    expect(panel().textContent).toContain("1 of 2 entries used");
    expect(panel().textContent).toContain("3.000");
    await act(async () => button("Turn off")!.click());
    await act(async () => button("Confirm & Execute")!.click());
    expect(posts[0]).toMatchObject({ active: false });
  });

  it("says why it stopped and cannot be turned on while the cause remains", async () => {
    await open({ status: "LAPSED", end_reason: "KILL_SWITCH", blocked_reason: "KILL_SWITCH" });
    expect(panel().textContent).toContain("Stopped by KILL SWITCH");
    expect(button("Turn on for tonight")!.disabled).toBe(true);
  });

  it("reports a refused change instead of pretending it worked", async () => {
    await open({}, { receipt: { status: "BLOCKED", validation_issues: ["ENTRIES_PAUSED"] } });
    await act(async () => button("Turn on for tonight")!.click());
    await act(async () => button("Confirm & Execute")!.click());
    expect(panel().textContent).toContain("Not changed: ENTRIES PAUSED");
  });

  it("is read-only for a viewer, and an unknown state is never shown as off", async () => {
    await open({}, { can: false });
    expect(button("Turn on for tonight")!.disabled).toBe(true);
    await act(async () => root.unmount());
    root = createRoot(container);
    await open(null);
    expect(container.textContent).toContain("Night permission: UNAVAILABLE");
  });
});
