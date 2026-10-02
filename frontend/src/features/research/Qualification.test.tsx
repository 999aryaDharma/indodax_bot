// @vitest-environment jsdom
import { act } from "react";
import { createRoot, type Root } from "react-dom/client";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { QualificationPage } from "./QualificationPage";

let container: HTMLDivElement, root: Root;
beforeEach(() => {
  vi.stubGlobal("IS_REACT_ACT_ENVIRONMENT", true);
  container = document.createElement("div"); document.body.append(container); root = createRoot(container);
});
afterEach(async () => { await act(async () => root.unmount()); container.remove(); vi.unstubAllGlobals(); });

const arenas = {
  status: "AVAILABLE",
  data: {
    shadow: {
      status: "AVAILABLE",
      pairs: [{ pair: "btc_idr", cohorts: [{ cohort_id: "c-btc", agent_ids: ["a1"], initial_virtual_cash: "500000", status: "AVAILABLE", excluded_entries: [],
        entries: [{ rank: 1, agent_id: "a1", candidate_id: "cand-1", candidate_version: "v1", candidate_digest: "sha256:" + "a".repeat(64), closed_trades_count: 120, forward_days: 95 }] }] }],
      unpaired: [],
    },
    experiment: { status: "AVAILABLE", boards: [], excluded: [], fee_status: "FEES_UNKNOWN", notice: "n" },
  },
};
const agent = (extra: Record<string, unknown>) => ({ status: "AVAILABLE", data: { id: "a1", agent_id: "a1", status: "RUNNING", incident_refs: [], recoveries: 0, last_recovery: null, ...extra } });

const serve = (agentBody: unknown) =>
  vi.stubGlobal("fetch", vi.fn(async (url: string) => new Response(JSON.stringify(String(url).includes("/agents/") ? agentBody : arenas), { status: 200 })));
const render = async () => {
  await act(async () => root.render(<QualificationPage />));
  await act(async () => { await Promise.resolve(); });
  await act(async () => { await Promise.resolve(); });
};
const row = (item: string) => [...container.querySelectorAll("tr")].find((tr) => tr.textContent?.includes(item))?.textContent ?? "";

describe("Qualification operational evidence", () => {
  it("says no incident source is attached while the agent record is not read", async () => {
    vi.stubGlobal("fetch", vi.fn(async (url: string) => (String(url).includes("/agents/") ? new Response("{}", { status: 503 }) : new Response(JSON.stringify(arenas)))));
    await render();
    expect(row("Unresolved risk")).toContain("UNAVAILABLE");
    expect(row("Restart and recovery")).toContain("UNAVAILABLE");
  });

  it("shows zero recorded incidents as stable and proven recoveries with their last outcome", async () => {
    serve(agent({ incident_refs: [], recoveries: 2, last_recovery: { status: "RECOVERED", recovered_at: "2026-10-02T01:02:03+00:00", cursor: "feed:9" } }));
    await render();
    expect(row("Unresolved risk")).toContain("STABLE");
    expect(row("Restart and recovery")).toContain("PROVEN");
    expect(row("Restart and recovery")).toContain("2 recoveries");
    expect(row("Restart and recovery")).toContain("RECOVERED");
  });

  it("blocks on recorded incidents and reports recovery as unavailable when none ever ran", async () => {
    serve(agent({ incident_refs: ["AGENT_STORE_CORRUPT:a1:x"], recoveries: 0 }));
    await render();
    expect(row("Unresolved risk")).toContain("BLOCKED");
    expect(row("Unresolved risk")).toContain("1 recorded");
    expect(row("Restart and recovery")).toContain("UNAVAILABLE");
    expect(row("Restart and recovery")).toContain("no recovery");
  });

  it("keeps regime coverage unavailable: no producer exists", async () => {
    serve(agent({}));
    await render();
    expect(row("Regime coverage")).toContain("UNAVAILABLE");
  });
});
