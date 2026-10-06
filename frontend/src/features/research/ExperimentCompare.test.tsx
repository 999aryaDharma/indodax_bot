// @vitest-environment jsdom
import { act } from "react";
import { createRoot, type Root } from "react-dom/client";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { compareExperiments } from "../../api/research";
import { ExperimentComparePanel } from "./ExperimentCompare";
import { ResearchReadPage } from "./ReadPages";

const exp = (id: string, status: string, over: Record<string, unknown> = {}) => ({
  id,
  experiment_id: id,
  status,
  manifest: { name: `run ${id}`, pairs: ["btc_idr"], capital: "10000000", seed: 7 },
  plan_digest: `plan-${id}`.padEnd(64, "0"),
  result: status === "SUCCESS" || status === "FAILED" ? { result_digest: `res-${id}`.padEnd(64, "1"), children: [{ order_ids: ["o1", "o2"] }] } : null,
  ...over,
});
const comparison = (over: Record<string, unknown> = {}) => ({
  status: "AVAILABLE",
  data: {
    comparison: {},
    equal: false,
    digests: ["a".repeat(64), "b".repeat(64)],
    assumptions: [
      { assumption: "same_pairs", matched: true },
      { assumption: "same_capital", matched: true },
      { assumption: "same_plan", matched: false },
      { assumption: "same_seed", matched: true },
    ],
    reasons: ["RESULT_DIGEST_MISMATCH", "ASSUMPTION_DIVERGED:same_plan"],
    experiments: [exp("exp_a", "SUCCESS"), exp("exp_b", "SUCCESS")],
    ...over,
  },
});

const evidence = (pnl: string, last: string) => ({
  performance: {
    status: "AVAILABLE",
    basis: "GROSS",
    gross_pnl: { value: pnl },
    sharpe: { status: "UNAVAILABLE", reason: "SHARPE_GROSS_ONLY_AND_MIN_WINDOW_DAYS_30: sub-30d windows stay unranked" },
  },
  equity_curve: {
    status: "AVAILABLE",
    reason: "gross realized equity curve; fees unknown until cost binding",
    points: [
      { at: "2025-01-01", equity: "1000" },
      { at: "2025-01-02", equity: last },
    ],
  },
});
let container: HTMLDivElement;
let root: Root;
let fetcher: ReturnType<typeof vi.fn>;
let compareResponse: () => Response;

beforeEach(() => {
  vi.stubGlobal("IS_REACT_ACT_ENVIRONMENT", true);
  container = document.createElement("div");
  document.body.append(container);
  root = createRoot(container);
  compareResponse = () => new Response(JSON.stringify(comparison()));
  fetcher = vi.fn(async (url: string, init?: RequestInit) => {
    if (url === "/api/v1/research/experiments/compare") return compareResponse();
    if (url.startsWith("/api/v1/research/experiments?")) {
      return new Response(
        JSON.stringify({
          status: "AVAILABLE",
          data: {
            collection: "experiments",
            items: [exp("exp_a", "SUCCESS"), exp("exp_b", "SUCCESS"), exp("exp_c", "VALIDATED")],
            next_cursor: null,
            total_count: 3,
          },
        }),
      );
    }
    throw new Error(`unexpected ${url} ${init?.method ?? "GET"}`);
  });
  vi.stubGlobal("fetch", fetcher);
  window.history.replaceState({}, "", "/research/experiments");
});
afterEach(async () => {
  await act(async () => root.unmount());
  container.remove();
  vi.unstubAllGlobals();
});

const settle = () => act(async () => { await new Promise((resolve) => setTimeout(resolve, 30)); });
const text = () => container.textContent ?? "";
const buttonByText = (label: string) =>
  [...container.querySelectorAll<HTMLButtonElement>("button")].find((b) => b.textContent?.trim().startsWith(label));

describe("compareExperiments client", () => {
  it("posts the ids and validates the comparison", async () => {
    const result = await compareExperiments(["exp_a", "exp_b"]);

    const [url, init] = fetcher.mock.calls[0];
    expect(url).toBe("/api/v1/research/experiments/compare");
    expect(JSON.parse((init as RequestInit).body as string)).toEqual({ experiment_ids: ["exp_a", "exp_b"] });
    expect(result.data!.equal).toBe(false);
    expect(result.data!.assumptions).toHaveLength(4);
  });

  it("turns a refused comparison into a readable error", async () => {
    compareResponse = () => new Response(JSON.stringify({ detail: "NOT_TERMINAL:VALIDATED" }), { status: 400 });
    await expect(compareExperiments(["exp_a", "exp_c"])).rejects.toMatchObject({ code: "NOT_COMPARABLE" });
  });

  it("rejects malformed comparison data", async () => {
    compareResponse = () => new Response(JSON.stringify({ status: "AVAILABLE", data: { equal: "yes" } }));
    await expect(compareExperiments(["exp_a", "exp_b"])).rejects.toMatchObject({ code: "INVALID_RESPONSE" });
  });

  it("rejects malformed evidence", async () => {
    compareResponse = () =>
      new Response(
        JSON.stringify({ status: "AVAILABLE", data: { ...comparison().data, evidence: { exp_a: { performance: { status: "AVAILABLE" } } } } }),
      );
    await expect(compareExperiments(["exp_a", "exp_b"])).rejects.toMatchObject({ code: "INVALID_RESPONSE" });
  });

  it("accepts a comparison that carries per-experiment evidence", async () => {
    compareResponse = () =>
      new Response(JSON.stringify(comparison({ evidence: { exp_a: evidence("60", "1060"), exp_b: evidence("-10", "990") } })));
    const result = await compareExperiments(["exp_a", "exp_b"]);
    expect(result.data!.evidence!["exp_a"].performance.gross_pnl).toEqual({ value: "60" });
  });
});

describe("ExperimentComparePanel", () => {
  const render = async (ids = ["exp_a", "exp_b"]) => {
    await act(async () => root.render(<ExperimentComparePanel ids={ids} onClose={() => {}} />));
    await settle();
  };

  it("shows each experiment's identity, digests and the comparability checks", async () => {
    await render();
    for (const value of ["exp_a", "exp_b", "btc_idr", "10000000", "same_pairs", "same_plan", "RESULT_DIGEST_MISMATCH"]) {
      expect(text()).toContain(value);
    }
    expect(text()).toContain("DIVERGED");
    expect(text()).toContain("MATCHED");
  });

  it("never names a winner and says performance metrics are not available", async () => {
    await render();
    expect(text()).toContain("NO AUTOMATIC WINNER");
    expect(text()).toContain("A comparison creates evidence; it does not qualify or promote a candidate.");
    expect(text()).toContain("Performance metrics unavailable");
    expect(text()).not.toMatch(/winner:|best experiment|recommended/i);
  });

  it("shows gross performance and equity curves when the backend attaches evidence", async () => {
    compareResponse = () =>
      new Response(JSON.stringify(comparison({ evidence: { exp_a: evidence("60", "1060"), exp_b: evidence("-10", "990") } })));
    await render();
    expect(text()).toContain("Gross performance, realized only");
    expect(text()).toContain("60 · GROSS");
    expect(text()).toContain("1000 → 1060 · 2 points");
    expect(container.querySelector("polyline")).not.toBeNull();
    expect(text()).toContain("NO AUTOMATIC WINNER");
    expect(text()).not.toMatch(/winner:|best experiment|recommended/i);
  });

  it("explains a refused comparison instead of showing a table", async () => {
    compareResponse = () => new Response(JSON.stringify({ detail: "NOT_TERMINAL:VALIDATED" }), { status: 400 });
    await render(["exp_a", "exp_c"]);
    expect(text()).toContain("Comparison refused");
    expect(text()).toContain("NOT_TERMINAL:VALIDATED");
    expect(container.querySelector("table")).toBeNull();
  });
});

describe("Experiments page selection", () => {
  const renderPage = async () => {
    await act(async () => root.render(<ResearchReadPage collection="experiments" />));
    await settle();
  };
  const checkbox = (id: string) => {
    const el = container.querySelector<HTMLElement>(`[aria-label="Select ${id} for comparison"]`)!;
    return { click: () => el.click(), get disabled() { return el.hasAttribute("data-disabled") || el.getAttribute("aria-disabled") === "true" || (el as HTMLButtonElement).disabled === true; } };
  };

  it("only finished experiments can be selected and two are needed to compare", async () => {
    await renderPage();
    expect(checkbox("exp_a").disabled).toBe(false);
    expect(checkbox("exp_c").disabled).toBe(true);
    expect(buttonByText("Compare selected")!.disabled).toBe(true);

    await act(async () => checkbox("exp_a").click());
    expect(buttonByText("Compare selected (1)")!.disabled).toBe(true);
    await act(async () => checkbox("exp_b").click());
    expect(buttonByText("Compare selected (2)")!.disabled).toBe(false);
  });

  it("compares the selected experiments and shows the panel", async () => {
    await renderPage();
    await act(async () => checkbox("exp_a").click());
    await act(async () => checkbox("exp_b").click());
    await act(async () => buttonByText("Compare selected (2)")!.click());
    await settle();

    const post = fetcher.mock.calls.find(([url]) => url === "/api/v1/research/experiments/compare")!;
    expect(JSON.parse((post[1] as RequestInit).body as string)).toEqual({ experiment_ids: ["exp_a", "exp_b"] });
    expect(text()).toContain("NO AUTOMATIC WINNER");
  });

  it("caps the selection at four experiments", async () => {
    const many = ["a", "b", "c", "d", "e"].map((s) => exp(`exp_${s}`, "SUCCESS"));
    fetcher.mockImplementation(async (url: string) => {
      if (url.startsWith("/api/v1/research/experiments?")) {
        return new Response(JSON.stringify({ status: "AVAILABLE", data: { collection: "experiments", items: many, next_cursor: null, total_count: 5 } }));
      }
      throw new Error(`unexpected ${url}`);
    });
    await renderPage();
    for (const s of ["a", "b", "c", "d"]) await act(async () => checkbox(`exp_${s}`).click());
    expect(checkbox("exp_e").disabled).toBe(true);
  });
});
