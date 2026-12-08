// @vitest-environment jsdom
import { act } from "react";
import { createRoot, type Root } from "react-dom/client";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { TournamentArena } from "./TournamentArena";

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

const serve = (body: unknown, status = 200) => vi.stubGlobal("fetch", vi.fn(async () => new Response(JSON.stringify(body), { status })));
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
    expect(tab("Live shadow").getAttribute("aria-selected")).toBe("true");
    expect(tab("Experiments").getAttribute("aria-selected")).toBe("false");
  });

  it("shows one section per pair so the comparison stays fair", async () => {
    serve(arenas());
    await render();
    const btc = container.querySelector<HTMLElement>('[data-pair="btc_idr"]')!;
    expect(btc.textContent).toContain("BTC_IDR");
    expect(btc.textContent).toContain("c-btc");
    expect(btc.textContent).toContain("a1");
    expect(btc.textContent).toContain("4,20%");
    expect(container.querySelector<HTMLElement>('[data-pair="eth_idr"]')).not.toBeNull();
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
    expect(container.querySelector<HTMLElement>('[data-cohort="c-eth"]')!.textContent).toContain("Leaderboard unavailable");
  });

  it("the Experiments tab ranks runs per pair and dataset with gross PnL and a fee notice", async () => {
    serve(arenas());
    await render();
    await act(async () => press(tab("Experiments")));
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
    await act(async () => press(tab("Experiments")));
    const labels = [...container.querySelectorAll("button")].map(b => b.textContent);
    expect(labels.some(l => /promote|qualify/i.test(l ?? ""))).toBe(false);
    expect(container.textContent).toContain("not a promotion decision");
  });

  it("explains an unavailable arena instead of showing an empty board", async () => {
    serve(arenas({ experiment: { status: "UNAVAILABLE", reason: "EXPERIMENT_SOURCE_UNAVAILABLE" } }));
    await render();
    await act(async () => press(tab("Experiments")));
    expect(container.textContent).toContain("EXPERIMENT SOURCE UNAVAILABLE");
    expect(container.querySelector("[data-experiment]")).toBeNull();
  });

  it("opens a cohort or the registry through the provided callbacks", async () => {
    serve(arenas());
    const onOpenCohort = vi.fn(), onOpenRegistry = vi.fn();
    await render({ onOpenCohort, onOpenRegistry });
    await act(async () => [...container.querySelectorAll("button")].find(b => b.textContent === "Open c-btc")!.click());
    expect(onOpenCohort).toHaveBeenCalledWith("c-btc");
    await act(async () => [...container.querySelectorAll("button")].find(b => b.textContent === "Cohort registry")!.click());
    expect(onOpenRegistry).toHaveBeenCalled();
  });

  it("opens an agent's detail from its leaderboard row", async () => {
    serve(arenas());
    const onOpenAgent = vi.fn();
    await render({ onOpenAgent });
    await act(async () => [...container.querySelectorAll("button")].find(b => b.textContent === "a1")!.click());
    expect(onOpenAgent).toHaveBeenCalledWith("a1");
  });

  it("reports a failed read with a retry", async () => {
    serve({}, 503);
    await render();
    expect(container.textContent).toContain("Could not load the tournament arenas");
    expect([...container.querySelectorAll("button")].some(b => b.textContent === "Try again")).toBe(true);
  });
});
