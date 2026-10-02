// @vitest-environment jsdom
import { act } from "react";
import { createRoot, type Root } from "react-dom/client";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { ApprovalsPage } from "./approvals";
import { AgentsPage } from "./AgentsPage";

const fixtures = import.meta.glob("../../api/__fixtures__/production/*.json", { eager: true, import: "default" }) as Record<string, any>;
const fx = (name: string) => structuredClone(fixtures[`../../api/__fixtures__/production/${name}.json`]);

let container: HTMLDivElement, root: Root;
beforeEach(() => {
  vi.stubGlobal("IS_REACT_ACT_ENVIRONMENT", true);
  container = document.createElement("div"); document.body.append(container); root = createRoot(container);
});
afterEach(async () => { await act(async () => root.unmount()); container.remove(); vi.unstubAllGlobals(); });

const NOW = new Date();
const text = () => container.textContent ?? "";
const button = (name: string | RegExp) => [...document.body.querySelectorAll<HTMLButtonElement>("button")].find(b => typeof name === "string" ? b.textContent?.trim() === name : name.test(b.textContent ?? ""));
const typeInto = async (el: HTMLInputElement | HTMLTextAreaElement, value: string) => act(async () => {
  const view = el.ownerDocument.defaultView!;
  const proto = el.tagName === "TEXTAREA" ? view.HTMLTextAreaElement.prototype : view.HTMLInputElement.prototype;
  Object.getOwnPropertyDescriptor(proto, "value")!.set!.call(el, value);
  el.dispatchEvent(new view.Event("input", { bubbles: true }));
});

function serve(routes: Record<string, unknown>, posts: { url: string; body: any }[] = []) {
  const fetcher = vi.fn(async (url: string, init?: RequestInit) => {
    if (init?.method === "POST") {
      posts.push({ url, body: JSON.parse(String(init.body)) });
      return new Response(JSON.stringify(routes[`POST ${url}`] ?? {}));
    }
    const hit = Object.entries(routes).find(([key]) => url.startsWith(key));
    if (!hit) throw new Error(`unexpected ${url}`);
    return new Response(JSON.stringify(hit[1]));
  });
  vi.stubGlobal("fetch", fetcher);
  return fetcher;
}

const withControl = (scope: string | null, can = true) => {
  const state = fx("command-state");
  state.data.can_control = can;
  state.data.command_scope = scope;
  return state;
};

const render = async (node: React.ReactNode) => { await act(async () => root.render(node)); await act(async () => { await Promise.resolve(); }); };

describe("Approvals page", () => {
  it("shows the full trade plan of each pending proposal", async () => {
    serve({ "/api/v1/production/approvals": fx("approvals"), "/api/v1/production/command-state": withControl(null) });
    await render(<ApprovalsPage now={NOW} />);
    expect(container.querySelector("h1")?.textContent).toBe("Approvals");
    const card = container.querySelector<HTMLElement>('[data-proposal-side="buy"]')!;
    const t = card.textContent!;
    for (const needle of ["BTC_IDR", "BUY", "s-breakout", "TA+ML", "1.000.000.000", "980.000.000", "-2,00%", "1.040.000.000", "+4,00%", "200.000", "1 : 2", "Breakout above 4h range", "ML p(up)=0.64"]) {
      expect(t).toContain(needle);
    }
  });

  it("never invents a stop loss for a proposal whose agent sent no plan", async () => {
    serve({ "/api/v1/production/approvals": fx("approvals"), "/api/v1/production/command-state": withControl(null) });
    await render(<ApprovalsPage now={NOW} />);
    const card = container.querySelector<HTMLElement>('[data-proposal-side="sell"]')!;
    expect(card.textContent).toContain("no trade plan");
    expect(card.textContent).toContain("Stop loss");
    expect(card.textContent).toContain("UNAVAILABLE");
  });

  it("lists recent decisions including expired proposals", async () => {
    serve({ "/api/v1/production/approvals": fx("approvals-after"), "/api/v1/production/command-state": withControl(null) });
    await render(<ApprovalsPage now={NOW} />);
    const recent = container.querySelector<HTMLElement>('[aria-label="Recent decisions"]')!;
    expect(recent.textContent).toContain("APPROVED");
    expect(recent.textContent).toContain("EXPIRED");
    expect(recent.textContent).toMatch(/dashboard/);
  });

  it("approves only after a reason and an explicit confirmation, bound to the reviewed hash", async () => {
    const posts: { url: string; body: any }[] = [];
    const approvals = fx("approvals");
    serve({
      "/api/v1/production/approvals": approvals,
      "/api/v1/production/command-state": withControl("LOCAL_SANDBOX"),
      "POST /api/v1/production/commands/approvals/decide": fx("approval-decide-receipt"),
    }, posts);
    await render(<ApprovalsPage now={NOW} />);
    const card = container.querySelector<HTMLElement>('[data-proposal-side="buy"]')!;
    const approve = [...card.querySelectorAll("button")].find(b => b.textContent === "Approve")!;
    expect(approve.disabled).toBe(true);                       // no reason yet
    await typeInto(container.querySelector<HTMLInputElement>('[aria-label="Operator reason"]')!, "Plan and risk reviewed");
    expect(approve.disabled).toBe(false);
    await act(async () => approve.click());
    expect(posts).toHaveLength(0);                             // modal first, nothing sent
    expect(document.body.textContent).toContain("Local sandbox");
    await act(async () => button("Confirm & Execute")!.click());
    expect(posts).toHaveLength(1);
    expect(posts[0].body).toMatchObject({ decision: "APPROVE", proposal_hash: approvals.data.pending.find((p: any) => p.plan_available).proposal_hash, reason: "Plan and risk reviewed" });
    expect(posts[0].body.request_id).toMatch(/^cmd-/);
  });

  it("rejects without needing the plan to be valid", async () => {
    const posts: { url: string; body: any }[] = [];
    serve({
      "/api/v1/production/approvals": fx("approvals"),
      "/api/v1/production/command-state": withControl(null),
      "POST /api/v1/production/commands/approvals/decide": { ...fx("approval-decide-receipt"), status: "REJECTED" },
    }, posts);
    await render(<ApprovalsPage now={NOW} />);
    await typeInto(container.querySelector<HTMLInputElement>('[aria-label="Operator reason"]')!, "Not convinced by the setup");
    const card = container.querySelector<HTMLElement>('[data-proposal-side="sell"]')!;
    await act(async () => [...card.querySelectorAll("button")].find(b => b.textContent === "Reject")!.click());
    await act(async () => button("Confirm & Execute")!.click());
    expect(posts[0].body.decision).toBe("REJECT");
  });

  it("disables decisions and says why when the caller cannot control", async () => {
    serve({ "/api/v1/production/approvals": fx("approvals"), "/api/v1/production/command-state": withControl(null, false) });
    await render(<ApprovalsPage now={NOW} />);
    const buttons = [...container.querySelectorAll<HTMLButtonElement>('[data-proposal-side] button')];
    expect(buttons.length).toBeGreaterThan(0);
    expect(buttons.every(b => b.disabled)).toBe(true);
    expect(text()).toContain("read-only");
  });

  it("disables approval once the proposal has expired while the page was open", async () => {
    serve({ "/api/v1/production/approvals": fx("approvals"), "/api/v1/production/command-state": withControl(null) });
    await render(<ApprovalsPage now={new Date(Date.now() + 3 * 3600_000)} />);
    await typeInto(container.querySelector<HTMLInputElement>('[aria-label="Operator reason"]')!, "Plan and risk reviewed");
    const card = container.querySelector<HTMLElement>('[data-proposal-side="buy"]')!;
    expect([...card.querySelectorAll("button")].find(b => b.textContent === "Approve")!.disabled).toBe(true);
    expect(card.textContent).toContain("Expired");
  });

  it("shows the backend reason when no approval source exists", async () => {
    const unavailable = fx("approvals");
    unavailable.status = "UNAVAILABLE";
    unavailable.data = { evidence: { status: "UNAVAILABLE", source: "production.approval_store", source_revision: null, as_of: null, source_updated_at: null, freshness: "UNKNOWN", reason: "APPROVAL_AUTHORITY_UNAVAILABLE" }, pending: [], recent: [] };
    serve({ "/api/v1/production/approvals": unavailable, "/api/v1/production/command-state": withControl(null) });
    await render(<ApprovalsPage now={NOW} />);
    expect(text()).toContain("APPROVAL AUTHORITY UNAVAILABLE");
    expect(container.querySelector("[data-proposal-side]")).toBeNull();
  });
});

describe("Agents page", () => {
  it("groups agents by pair and shows kind, status and pending approvals", async () => {
    serve({ "/api/v1/production/agents": fx("agents") });
    await render(<AgentsPage now={NOW} onNavigate={() => {}} />);
    expect(container.querySelector("h1")?.textContent).toBe("Agents");
    const btc = container.querySelector<HTMLElement>('[data-pair="btc_idr"]')!;
    expect(btc.textContent).toContain("BTC_IDR");
    expect(btc.textContent).toContain("s-breakout");
    expect(btc.textContent).toContain("TA+ML");
    expect(btc.textContent).toContain("ACTIVE");
    expect(btc.textContent).toContain("1 pending");
    expect(container.querySelector<HTMLElement>('[data-pair="eth_idr"]')!.textContent).toContain("UNKNOWN");
  });

  it("keeps every agent of a shared pair visible", async () => {
    const view = fx("agents");
    view.data.data = [
      { strategy_id: "a", pair: "btc_idr", status: "ACTIVE", kind: "TA", owned_qty: null, pending_approvals: 0, last_signal_at: null },
      { strategy_id: "b", pair: "btc_idr", status: "ACTIVE", kind: "TA+ML+DL", owned_qty: "0.01", pending_approvals: 0, last_signal_at: null },
    ];
    serve({ "/api/v1/production/agents": view });
    await render(<AgentsPage now={NOW} onNavigate={() => {}} />);
    const group = container.querySelector<HTMLElement>('[data-pair="btc_idr"]')!;
    expect(group.querySelectorAll("[data-agent]")).toHaveLength(2);
    expect(group.textContent).toContain("2 agents");
  });

  it("explains an unavailable registry instead of showing an empty fleet", async () => {
    const view = fx("agents");
    view.status = "UNAVAILABLE";
    view.data = { evidence: { status: "UNAVAILABLE", source: "production.agents", source_revision: null, as_of: null, source_updated_at: null, freshness: "UNKNOWN", reason: "AGENT_REGISTRY_UNAVAILABLE" }, data: [] };
    serve({ "/api/v1/production/agents": view });
    await render(<AgentsPage now={NOW} onNavigate={() => {}} />);
    expect(text()).toContain("AGENT REGISTRY UNAVAILABLE");
  });

  it("links an agent with pending approvals to the Approvals page", async () => {
    serve({ "/api/v1/production/agents": fx("agents") });
    const onNavigate = vi.fn();
    await render(<AgentsPage now={NOW} onNavigate={onNavigate} />);
    await act(async () => button(/1 pending/)!.click());
    expect(onNavigate).toHaveBeenCalledWith("/production/approvals");
  });
});
