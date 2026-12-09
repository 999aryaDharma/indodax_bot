// @vitest-environment jsdom
import { act } from "react";
import { createRoot, type Root } from "react-dom/client";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { TournamentArena } from "./TournamentArena";

// Synthetic TEST ONLY agents: one held BTC after a model-approved buy, one was vetoed and waits.
const bar = (hour: number, close: string, qty = "0", cash = "0") => ({ at: `2026-12-08T${String(hour).padStart(2, "0")}:00:00+00:00`, close, qty, cash_delta: cash });
const holder = {
  id: "agent-mvp-btc-c02-m06-v2", agent_id: "agent-mvp-btc-c02-m06-v2", status: "RUNNING", initial_cash: "500000",
  performance: { net_return: "-0.004", closed_trades_count: 0 },
  activity: {
    pair: "btc_idr", first_event_at: "2026-12-08T02:30:00+00:00",
    // The official start sits before the 7-day window: a past trade had already added 1,000.
    base: bar(0, "100000000", "0", "1000"),
    bars: [bar(1, "100000000"), bar(2, "100000000"), bar(3, "101000000", "0.001", "-100211"), bar(4, "99000000", "0.001", "-100211")],
    fills: [{ at: "2026-12-08T03:00:00+00:00", pair: "btc_idr", side: "BUY", qty: "0.001", price: "100000000", fee: "211", gross_pnl: null, phase: "FORWARD" }],
    gate_decisions: [{ decision_ts: "2026-12-08T03:00:00+00:00", passed: true, probability: 0.42, threshold: 0.4 }],
    position: { qty: "0.001", stop_loss: "98000000", take_profit: null },
  },
};
const waiter = {
  id: "agent-mvp-btc-c07-d03", agent_id: "agent-mvp-btc-c07-d03", status: "RUNNING", initial_cash: "500000",
  performance: { net_return: "0", closed_trades_count: 0 },
  activity: {
    pair: "btc_idr", first_event_at: "2026-12-08T02:30:00+00:00",
    bars: [bar(1, "100000000"), bar(2, "100000000"), bar(3, "101000000"), bar(4, "99000000")],
    fills: [], gate_decisions: [{ decision_ts: "2026-12-08T04:00:00+00:00", passed: false, probability: 0.21, threshold: 0.4 }], position: null,
  },
};

let container: HTMLDivElement, root: Root;
beforeEach(() => {
  vi.stubGlobal("IS_REACT_ACT_ENVIRONMENT", true);
  container = document.createElement("div"); document.body.append(container); root = createRoot(container);
});
afterEach(async () => { await act(async () => root.unmount()); container.remove(); vi.unstubAllGlobals(); });

const DATASET = { kind: "dataset", id: "ds-a", version: "v1", sha256: "a".repeat(64) };
const arenas = (overrides: Record<string, unknown> = {}) => ({
  status: "AVAILABLE",
  data: {
    shadow: {
      status: "AVAILABLE",
      pairs: [
        { pair: "btc_idr", cohorts: [{ cohort_id: "c-btc", agent_ids: ["a1", "a2"], initial_virtual_cash: "500000", status: "AVAILABLE", comparability_reasons: [], excluded_entries: [{ agent_id: "a9", candidate_id: "c-a9", reason: "DRAWDOWN_LIMIT_EXCEEDED" }],
          entries: [
            { rank: 1, agent_id: "a1", candidate_id: "c-a1", net_return: { value: "0.042", unit: "ratio", validity: "VALID", reason: null }, max_drawdown: { value: "0.05", unit: "ratio", validity: "VALID", reason: null }, win_rate: null, closed_trades_count: 12, forward_days: 30, qualified: false },
            { rank: 2, agent_id: "a2", candidate_id: "c-a2", net_return: { value: null, unit: "ratio", validity: "UNAVAILABLE", reason: "MARKS_UNAVAILABLE" }, max_drawdown: { value: null, unit: "ratio", validity: "UNAVAILABLE", reason: "MARKS_UNAVAILABLE" }, win_rate: null, closed_trades_count: 0, forward_days: 1, qualified: false },
          ] }] },
        { pair: "eth_idr", cohorts: [{ cohort_id: "c-eth", agent_ids: ["a3"], initial_virtual_cash: "500000", status: "UNAVAILABLE", entries: [], excluded_entries: [] }] },
      ],
      unpaired: [{ cohort_id: "c-mix", agent_count: 3, reason: "Cohort has no pair, so it cannot be compared fairly per-pair" }],
    },
    experiment: {
      status: "AVAILABLE",
      boards: [
        { pair: "btc_idr", dataset_ref: DATASET, entries: [
          { rank: 1, experiment_id: "e2", name: "run e2", capital: "1000000", realized_pnl: "50000", return_pct: "5", closed_trades: 1, win_rate: "1", win_rate_status: "AVAILABLE", open_remnants: 0 },
          { rank: 2, experiment_id: "e1", name: "run e1", capital: "1000000", realized_pnl: "-2000", return_pct: "-0.2", closed_trades: 2, win_rate: null, win_rate_status: "UNAVAILABLE", open_remnants: 1 },
        ] },
      ],
      excluded: [{ experiment_id: "e7", name: "multi", reason: "MULTI_PAIR_NOT_COMPARABLE" }],
      fee_status: "FEES_UNKNOWN",
      notice: "Experiment PnL is gross realized PnL over closed trades (fees are not bound to trial results yet, so net PnL is unavailable). Rank is evidence for review, not a promotion decision.",
    },
    ...overrides,
  },
});

const serve = (body: unknown, status = 200, agents: { id: string }[] = []) => vi.stubGlobal("fetch", vi.fn(async (url: string) => {
  if (url.includes("/arenas")) return new Response(JSON.stringify(body), { status });
  for (const agent of agents) if (url.includes(`agents/${agent.id}`)) return new Response(JSON.stringify({ status: "AVAILABLE", data: agent }));
  return new Response(JSON.stringify({ status: "AVAILABLE", data: { collection: "agents", items: agents.map((a) => ({ ...a, activity: undefined })), next_cursor: null, total_count: agents.length } }));
}));
const button = (name: string, scope: ParentNode = container) => [...scope.querySelectorAll<HTMLButtonElement>("button")].find((b) => b.textContent === name)!;
const render = async (props: Partial<React.ComponentProps<typeof TournamentArena>> = {}) => {
  await act(async () => root.render(<TournamentArena onOpenCohort={() => {}} onOpenRegistry={() => {}} {...props} />));
  await act(async () => { await Promise.resolve(); });
};
const tab = (name: string) => [...container.querySelectorAll<HTMLButtonElement>('[role="tab"]')].find(t => t.textContent === name)!;
/** Kumo (Base UI) tabs activate on mousedown, which a bare click() does not send. */
const press = (el: HTMLElement) => { el.dispatchEvent(new MouseEvent("mousedown", { bubbles: true })); el.click(); };

describe("Tournament arenas", () => {
  it("offers the two arenas as tabs and opens on live shadow", async () => {
    serve(arenas());
    await render();
    expect(container.querySelector("h1")?.textContent).toBe("Tournament");
    expect(tab("Agent live").getAttribute("aria-selected")).toBe("true");
    expect(tab("Backtest data lama").getAttribute("aria-selected")).toBe("false");
  });

  it("shows one pair at a time, with its cohorts as groups inside one standings table", async () => {
    serve(arenas());
    await render();
    const btc = container.querySelector<HTMLElement>('[data-pair="btc_idr"]')!;
    expect(btc.textContent).toContain("Klasemen BTC/IDR");
    expect(btc.querySelector('[data-cohort="c-btc"]')!.textContent).toContain("2 agent");
    expect(btc.querySelector('[data-agent="a1"]')!.textContent).toContain("+4,20%");
    expect(container.querySelector('[data-pair="eth_idr"]')).toBeNull();
    await act(async () => button("ETH/IDR · 1 agent").click());
    expect(container.querySelector('[data-pair="btc_idr"]')).toBeNull();
    expect(container.querySelector('[data-pair="eth_idr"]')).not.toBeNull();
  });

  it("shows a missing metric as unavailable with the reason, never as zero", async () => {
    serve(arenas());
    await render();
    const row = container.querySelector<HTMLElement>('[data-agent="a2"]')!;
    expect(row.textContent).toContain("UNAVAILABLE");
    expect(row.textContent).toContain("MARKS UNAVAILABLE");
    expect(row.textContent).not.toContain("0,00%");
  });

  it("lists excluded agents and unpaired cohorts with their reasons", async () => {
    serve(arenas());
    await render();
    expect(container.textContent).toContain("DRAWDOWN LIMIT EXCEEDED");
    const unpaired = container.querySelector<HTMLElement>('[aria-label="Cohorts without a pair"]')!;
    expect(unpaired.textContent).toContain("c-mix");
    expect(unpaired.textContent).toContain("cannot be compared fairly");
  });

  it("flags a cohort whose leaderboard could not be read", async () => {
    serve(arenas());
    await render();
    await act(async () => button("ETH/IDR · 1 agent").click());
    expect(container.querySelector<HTMLElement>('[data-cohort="c-eth"]')!.nextElementSibling!.textContent).toContain("tidak bisa dibaca");
  });

  it("the Experiments tab ranks runs per pair and dataset with gross PnL and a fee notice", async () => {
    serve(arenas());
    await render();
    await act(async () => press(tab("Backtest data lama")));
    const board = container.querySelector<HTMLElement>('[data-pair="btc_idr"]')!;
    expect(board.textContent).toContain("ds-a");
    const rows = [...board.querySelectorAll<HTMLElement>("[data-experiment]")];
    expect(rows.map(r => r.dataset.experiment)).toEqual(["e2", "e1"]);
    expect(rows[0].textContent).toContain("+5,00%");
    expect(rows[0].textContent).toContain("50.000");
    expect(rows[1].textContent).toContain("-0,20%");
    expect(container.textContent).toContain("gross realized PnL");
    expect(container.textContent).toContain("FEES UNKNOWN");
    expect(container.textContent).toContain("MULTI PAIR NOT COMPARABLE");
  });

  it("never offers a promote action: rank is not promotion", async () => {
    serve(arenas());
    await render();
    await act(async () => press(tab("Backtest data lama")));
    const labels = [...container.querySelectorAll("button")].map(b => b.textContent);
    expect(labels.some(l => /promote|qualify/i.test(l ?? ""))).toBe(false);
    expect(container.textContent).toContain("not a promotion decision");
  });

  it("explains an unavailable arena instead of showing an empty board", async () => {
    serve(arenas({ experiment: { status: "UNAVAILABLE", reason: "EXPERIMENT_SOURCE_UNAVAILABLE" } }));
    await render();
    await act(async () => press(tab("Backtest data lama")));
    expect(container.textContent).toContain("EXPERIMENT SOURCE UNAVAILABLE");
    expect(container.querySelector("[data-experiment]")).toBeNull();
  });

  it("opens a cohort or the registry through the provided callbacks", async () => {
    serve(arenas());
    const onOpenCohort = vi.fn(), onOpenRegistry = vi.fn();
    await render({ onOpenCohort, onOpenRegistry });
    await act(async () => button("Detail c-btc").click());
    expect(onOpenCohort).toHaveBeenCalledWith("c-btc");
    await act(async () => button("Daftar cohort").click());
    expect(onOpenRegistry).toHaveBeenCalled();
  });

  it("opens an agent's detail from its leaderboard row", async () => {
    serve(arenas());
    const onOpenAgent = vi.fn();
    await render({ onOpenAgent });
    await act(async () => button("Detail", container.querySelector('[data-agent="a1"]')!).click());
    expect(onOpenAgent).toHaveBeenCalledWith("a1");
  });

  it("reports a failed read with a retry", async () => {
    serve({}, 503);
    await render();
    expect(container.textContent).toContain("Tournament tidak bisa dimuat");
    expect(button("Coba lagi")).toBeDefined();
  });

  it("races the pair's agents from their official start and tells the picked agent's story", async () => {
    const ratio = (value: string) => ({ value, unit: "ratio", validity: "VALID", reason: null });
    serve(arenas({ shadow: { status: "AVAILABLE", unpaired: [], pairs: [{ pair: "btc_idr", cohorts: [{
      cohort_id: "cohort-ml-btc_idr", agent_ids: [holder.id, waiter.id], initial_virtual_cash: "500000", status: "AVAILABLE", excluded_entries: [],
      entries: [
        { rank: 1, agent_id: waiter.id, candidate_id: "c1", net_return: ratio("0"), max_drawdown: ratio("0"), closed_trades_count: 0, forward_days: 0 },
        { rank: 2, agent_id: holder.id, candidate_id: "c2", net_return: ratio("-0.0044"), max_drawdown: ratio("0.005"), closed_trades_count: 0, forward_days: 0 },
      ] }] }] } }), 200, [holder, waiter]);
    await render();
    await vi.waitFor(() => expect(container.querySelector(".race-chart")).not.toBeNull());
    expect(container.querySelector('[data-cohort="cohort-ml-btc_idr"]')!.textContent).toContain("TA + ML");
    expect(container.querySelector(`[data-agent="${holder.id}"]`)!.textContent).toContain("Memegang koin");
    expect(container.querySelector(`[data-agent="${waiter.id}"]`)!.textContent).toContain("Menunggu peluang");
    // The leader is picked first; its story shows the model's veto.
    expect(container.textContent).toContain("hanya memberi peluang naik 21% (butuh 40%). Beli dibatalkan.");

    await act(async () => container.querySelector<HTMLButtonElement>(`[data-agent="${holder.id}"] .lb-name`)!.click());
    // 500,000 - 100,211 + 0.001 × 99,000,000 = 498,789 against 501,000 at the official start, not the window's first bar.
    expect(container.querySelector(".race-readout")!.textContent).toContain("−0,44% · posisi 2 dari 2");
    expect(container.textContent).toContain("Model memberi peluang naik 42% (minimal 40%), jadi boleh beli.");
    expect(container.querySelectorAll(".pg-glossary dt")).toHaveLength(12);
  });
});
