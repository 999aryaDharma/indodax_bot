import { afterEach, describe, expect, it, vi } from "vitest";
import {
  ControlPlaneError,
  getProductionAdoption,
  getProductionAgents,
  getProductionApprovals,
  getProductionAudit,
  getProductionCommandState,
  getProductionFillsPage,
  getProductionLedger,
  getProductionOrdersPage,
  getProductionOverview,
  getProductionPortfolio,
  getProductionPositions,
  getProductionReconciliation,
  getProductionRelease,
  getProductionRisk,
  getProductionSession,
  getProductionVenueHealth,
  getProductionSnapshot,
  postAdoptionDecide,
  postAdoptionPropose,
  postApprovalDecide,
  postPauseEntry,
} from "./client";

// Generated from real backend responses by
// tests/integration/lab/api/test_frontend_contract_fixtures.py (pytest fails on shape drift).
const fixtures = import.meta.glob("./__fixtures__/production/*.json", {
  eager: true,
  import: "default",
}) as Record<string, unknown>;

function fixture(name: string): unknown {
  const body = fixtures[`./__fixtures__/production/${name}.json`];
  if (body === undefined) throw new Error(`missing fixture ${name}`);
  return body;
}

function serve(name: string) {
  const fetchMock = vi
    .fn()
    .mockImplementation(() => Promise.resolve(new Response(JSON.stringify(fixture(name)))));
  vi.stubGlobal("fetch", fetchMock);
  return fetchMock;
}

afterEach(() => vi.unstubAllGlobals());

describe("real backend read contract is accepted by the client guards", () => {
  it.each([
    ["overview", getProductionOverview],
    ["snapshot", getProductionSnapshot],
    ["portfolio", getProductionPortfolio],
    ["positions", getProductionPositions],
    ["reconciliation", getProductionReconciliation],
    ["risk", getProductionRisk],
    ["release", getProductionRelease],
    ["audit", getProductionAudit],
    ["ledger", getProductionLedger],
  ] as const)("%s", async (name, read) => {
    serve(name);
    const envelope = await read();
    expect(envelope.request_id).toBeTruthy();
    expect(["AVAILABLE", "PARTIAL"]).toContain(envelope.status);
  });

  it("orders page keeps pagination fields", async () => {
    serve("orders-page");
    const page = await getProductionOrdersPage(0, 50);
    expect(page.data.data.map((o) => o.internal_order_id)).toEqual(["ord-00001", "ord-00002"]);
    expect(page.data).toMatchObject({ total: 2, offset: 0, limit: 50 });
  });

  it("fills page exposes typed rows from the backend fill history", async () => {
    const fetchMock = serve("fills-page");
    const page = await getProductionFillsPage(0, 50);
    expect(fetchMock.mock.calls[0][0]).toBe("/api/v1/production/fills/page?offset=0&limit=50");
    expect(page.data.evidence.source).toBe("production.fill_history");
    expect(page.data).toMatchObject({ total: 1, offset: 0, limit: 50 });
    expect(page.data.data[0]).toMatchObject({ fill_id: "fill-1", pair: "btc_idr", side: "buy" });
  });

  it("session shows the identity the backend resolved, sorted capabilities only", async () => {
    const fetchMock = serve("session");
    const session = await getProductionSession();
    expect(fetchMock.mock.calls[0][0]).toBe("/api/v1/production/session");
    expect(session.data).toMatchObject({
      subject: "operator-1",
      actor_class: "operator",
      capabilities: ["production.control", "production.read"],
    });
  });

  it("command state carries real numeric fences", async () => {
    const fetchMock = serve("command-state");
    const state = await getProductionCommandState();
    expect(fetchMock.mock.calls[0][0]).toBe("/api/v1/production/command-state");
    expect(state.data).toMatchObject({
      command_revision: 1,
      entries_paused: false,
      adoption_revision: 0,
      command_store_durable: false,
      can_control: true,
    });
  });

  it("adoption review exposes the binding hash of the pending proposal", async () => {
    serve("adoption-pending");
    const view = await getProductionAdoption();
    const pending = view.data.pending_proposals[0];
    expect(pending.proposal_hash).toMatch(/^[0-9a-f]{64}$/);
    expect(pending.adopted_assets[0]).toMatchObject({ pair: "btc_idr", strategy_id: "s1" });
    expect(pending.unadopted_assets.map((a) => a.asset)).toContain("btc");
  });

  it("adoption review reports ownership after approval and nothing pending", async () => {
    serve("adoption-owned");
    const view = await getProductionAdoption();
    expect(view.data.pending_proposals).toEqual([]);
    expect(view.data.owned_assets.map((a) => a.pair)).toEqual(["btc_idr"]);
    expect(view.data.latest_adoption_id).toBeTruthy();
  });

  it("empty adoption store is a valid AVAILABLE read, not an error", async () => {
    serve("adoption-empty");
    const view = await getProductionAdoption();
    expect(view.status).toBe("AVAILABLE");
    expect(view.data.pending_proposals).toEqual([]);
  });

  it("rejects a malformed adoption read instead of rendering guesses", async () => {
    const broken = JSON.parse(JSON.stringify(fixture("adoption-pending")));
    broken.data.pending_proposals[0].proposal_hash = 42;
    vi.stubGlobal("fetch", vi.fn().mockResolvedValue(new Response(JSON.stringify(broken))));
    await expect(getProductionAdoption()).rejects.toBeInstanceOf(ControlPlaneError);
  });
});

describe("real backend command receipts are accepted by the client", () => {
  const base = { request_id: "r", reason: "contract", expected_revision: 0 };

  it("adoption propose/decide receipts", async () => {
    serve("adoption-propose-receipt");
    const proposed = await postAdoptionPropose(base);
    expect(proposed).toMatchObject({ status: "ACCEPTED", command_type: "adoption/propose" });
    expect(proposed.data?.proposal_hash).toMatch(/^[0-9a-f]{64}$/);

    serve("adoption-decide-receipt");
    const decided = await postAdoptionDecide({
      ...base,
      proposal_id: "p",
      decision: "APPROVE",
      proposal_hash: "h",
    });
    expect(decided).toMatchObject({ status: "APPLIED", effective_revision: 1 });
  });

  it("blocked receipts keep their validation issues", async () => {
    serve("adoption-propose-blocked-receipt");
    const blocked = await postAdoptionPropose(base);
    expect(blocked.status).toBe("BLOCKED");
    expect(blocked.validation_issues[0]).toMatch(/^UNRESOLVED_EXISTING_ORDERS/);
  });

  it("pause-entry receipt", async () => {
    serve("pause-entry-receipt");
    expect(await postPauseEntry(base)).toMatchObject({ status: "APPLIED", effective_revision: 2 });
  });
});

describe("agents and approvals", () => {
  it("agents are listed with pair, status, kind and counts", async () => {
    serve("agents");
    const agents = await getProductionAgents();
    expect(agents.status).toBe("AVAILABLE");
    const rows = Object.fromEntries(agents.data.data.map((a) => [a.strategy_id, a]));
    expect(rows["s-breakout"]).toMatchObject({ pair: "btc_idr", status: "ACTIVE", kind: "TA+ML", pending_approvals: 1 });
    expect(rows["s-meanrev"]).toMatchObject({ kind: "UNKNOWN", pending_approvals: 0 });
  });

  it("approvals keep the reviewed plan, nulls for a missing plan, and the binding hash", async () => {
    serve("approvals");
    const { data } = await getProductionApprovals();
    const withPlan = data.pending.find((p) => p.plan_available)!;
    expect(withPlan).toMatchObject({ pair: "btc_idr", side: "buy", agent_kind: "TA+ML", reward_risk: "2" });
    expect(withPlan.proposal_hash).toMatch(/^[0-9a-f]{64}$/);
    expect(withPlan.rationale).toContain("Breakout above 4h range");
    const bare = data.pending.find((p) => !p.plan_available)!;
    expect(bare.stop_loss).toBeNull();
    expect(bare.risk_amount).toBeNull();
    expect(data.recent.map((p) => p.status)).toEqual(["EXPIRED"]);
  });

  it("after a decision the proposal moves to recent with its decider", async () => {
    serve("approvals-after");
    const { data } = await getProductionApprovals();
    expect(data.recent.some((p) => p.status === "APPROVED" && p.decided_by?.startsWith("dashboard:"))).toBe(true);
  });

  it("posts a decision bound to the reviewed hash", async () => {
    const fetchMock = serve("approval-decide-receipt");
    const receipt = await postApprovalDecide({
      request_id: "req-approve", reason: "contract", expected_revision: 0,
      proposal_id: "prop_x", decision: "APPROVE", proposal_hash: "a".repeat(64),
    });
    expect(receipt.status).toBe("APPLIED");
    expect(fetchMock.mock.calls[0][0]).toBe("/api/v1/production/commands/approvals/decide");
  });
});

describe("venue health", () => {
  it("accepts the backend summary and keeps nulls for what was not observed", async () => {
    serve("venue-health");
    const { data } = await getProductionVenueHealth();
    expect(data).toMatchObject({ requests_total: 3, errors_total: 1, last_error_kind: "TimeoutError", permission_scope: "UNAVAILABLE" });
    expect(data.by_method.map((m) => m.method)).toEqual(["get_account_snapshot", "get_trade_fills"]);
  });
});
