// @vitest-environment jsdom
import { act } from "react";
import { createRoot, type Root } from "react-dom/client";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { ResearchReadPage } from "./ReadPages";
import { AgentsResearchPage } from "./ResearchPages";
// Synthetic TEST ONLY: ResearchItem, TournamentRankItem and seeded coverage contracts.
const item = (id: string) => ({ id, name: id, status: "ACTIVE", metadata: { source: "TEST ONLY", digest: "a".repeat(64), reason: "<script>hostile</script>", private_secret: "HIDDEN" }, metrics: { equity: "10000000000000.00000000001", sharpe_ratio: null } });
const list = (ids: string[], next_cursor: string | null = null) => ({ status: "AVAILABLE", data: { collection: "datasets", items: ids.map(item), next_cursor, total_count: 2 } });
const response = (body: unknown) => new Response(JSON.stringify(body));
let container: HTMLDivElement, root: Root;
beforeEach(() => { vi.stubGlobal("IS_REACT_ACT_ENVIRONMENT", true); container = document.createElement("div"); document.body.append(container); root = createRoot(container); });
afterEach(async () => { await act(async () => root.unmount()); container.remove(); vi.unstubAllGlobals(); });
const render = async (collection = "datasets") => { await act(async () => root.render(<ResearchReadPage collection={collection as never} />)); };
const click = async (name: string) => {
  const button = [...container.querySelectorAll("button")].find(b => b.textContent?.trim() === name);
  expect(button, name).toBeTruthy(); await act(async () => button!.click());
};
describe("Research interactive reads", () => {
  it("keeps same-collection evidence explicitly last-known during pending and failed refresh", async () => {
    let reject!: (error: Error) => void;
    const fetcher = vi.fn().mockResolvedValueOnce(response(list(["last-known-id"])))
      .mockImplementationOnce(() => new Promise((_resolve, fail) => { reject = fail; }));
    vi.stubGlobal("fetch", fetcher); await render(); await click("Refresh");
    expect(container.textContent).toContain("last-known-id");
    expect(container.textContent).toContain("Last known evidence · STALE");
    await act(async () => reject(new Error("TEST ONLY unavailable")));
    expect(container.textContent).toContain("last-known-id");
    expect(container.textContent).toContain("Last known evidence · STALE");
    expect(container.querySelector('[role="alert"]')?.textContent).toContain("unreachable");
    fetcher.mockResolvedValueOnce(response(list(["recovered-id"])));
    await click("Retry"); expect(container.textContent).toContain("recovered-id");
    expect(container.textContent).not.toContain("Last known evidence · STALE");
    fetcher.mockResolvedValueOnce(response({ status: "EMPTY", data: { collection: "models", items: [], total_count: 0, next_cursor: null } }));
    await render("models"); expect(container.textContent).not.toContain("last-known-id");
  });
  it("never borrows the previous cursor page while the next page is pending or fails", async () => {
    let reject!: (error: Error) => void;
    vi.stubGlobal("fetch", vi.fn().mockResolvedValueOnce(response(list(["first-page-id"], "next-page")))
      .mockImplementationOnce(() => new Promise((_resolve, fail) => { reject = fail; })));
    await render(); await click("Next page");
    expect(container.textContent).not.toContain("first-page-id");
    await act(async () => reject(new Error("TEST ONLY unavailable")));
    expect(container.textContent).not.toContain("first-page-id");
    expect(container.textContent).not.toContain("Last known evidence · STALE");
    expect(container.querySelector('[role="alert"]')?.textContent).toContain("unreachable");
  });
  it("aborts on unmount and ignores a late read without DOM writes", async () => {
    let resolve!: (value: Response) => void; let signal!: AbortSignal;
    vi.stubGlobal("fetch", vi.fn((_url, options) => { signal = options.signal; return new Promise(r => { resolve = r; }); }));
    await render(); await act(async () => root.unmount()); expect(signal.aborted).toBe(true);
    await act(async () => resolve(response(list(["late-unmounted"])))); expect(container.textContent).toBe("");
    root = createRoot(container);
  });
  it("renders durable coverage periods, gaps and exact artifact refs", async () => {
    const artifact_ref = { kind: "dataset", id: "ds", version: "v2", sha256: "b".repeat(64), schema_version: "v1" };
    vi.stubGlobal("fetch", vi.fn(async (url: string) => response(url.includes("coverage") ? { status: "AVAILABLE", data: { dataset_id: "ds", artifact_ref, requested_start: "2026-01-01T00:00:00Z", requested_end: "2026-06-01T00:00:00Z", per_pair: { btc_idr: { actual_start: "2026-01-02T00:00:00Z", actual_end: "2026-05-31T00:00:00Z", bar_count: 995, duplicate_count: 0, missing_intervals: [["2026-01-03T00:00:00Z", "2026-01-04T00:00:00Z"]], quality_report_ref: { ...artifact_ref, kind: "quality_report" } } }, top_exclusions: null } } : url.includes("?") ? list(["ds"]) : { status: "AVAILABLE", data: { ...item("ds"), artifact_ref } })));
    await render(); await click("ds"); expect(container.textContent).toContain("b".repeat(64)); await click("Dataset coverage");
    expect(container.textContent).toContain("2026-01-03T00:00:00Z — 2026-01-04T00:00:00Z"); expect(container.textContent).toContain("995"); expect(container.textContent).toContain("UNKNOWN · exclusions not computed"); expect(container.textContent).toContain("quality_report");
  });
  it("selects details, coverage, back and cursor pages with exact evidence", async () => {
    const fetcher = vi.fn(async (url: string) => {
      if (url.includes("coverage")) return response({ status: "AVAILABLE", data: { dataset_id: "ds/a", requested_start: "2026-01-01T00:00:00Z", requested_end: "2026-06-01T00:00:00Z", per_pair: { btc_idr: { requested_bars: 1000, actual_bars: 995, missing: 5 } }, top_exclusions: [{ pair: "doge_idr", reason: "INSUFFICIENT_VOLUME", excluded_bars: 450 }], untracked_error_rate: null } });
      if (url.includes("/ds%2Fa")) return response({ status: "AVAILABLE", data: item("ds/a") });
      return response(url.includes("cursor=") ? list(["ds-b"]) : list(["ds/a"], "ds/a"));
    }); vi.stubGlobal("fetch", fetcher); await render();
    await click("ds/a"); expect(container.textContent).toContain("10000000000000.00000000001"); expect(container.textContent).toContain("UNKNOWN"); expect(container.textContent).toContain("a".repeat(64)); expect(container.textContent).toContain("<script>hostile</script>"); expect(container.querySelector("script")).toBeNull(); expect(container.textContent).not.toContain("HIDDEN");
    await click("Dataset coverage"); expect(container.textContent).toContain("995"); expect(container.textContent).toContain("INSUFFICIENT_VOLUME");
    await click("Back to results"); await click("Next page"); expect(container.textContent).toContain("ds-b"); await click("Previous page"); expect(container.textContent).toContain("ds/a");
    expect(fetcher.mock.calls.every(([url]) => url.startsWith("/api/v1/research/"))).toBe(true);
  });
  it("distinguishes loading, empty, unavailable, malformed, 404 and retry", async () => {
    let resolve!: (value: Response) => void;
    vi.stubGlobal("fetch", vi.fn().mockImplementationOnce(() => new Promise(r => { resolve = r; })).mockResolvedValueOnce(response({ status: "UNAVAILABLE", data: null })).mockResolvedValueOnce(response({ status: "AVAILABLE", data: {} })).mockResolvedValueOnce(new Response("SECRET", { status: 404 })).mockResolvedValue(response(list([]))));
    await render(); expect(container.textContent).toContain("Loading Research"); await act(async () => resolve(response(list([])))); expect(container.textContent).toContain("No records");
    await click("Refresh"); expect(container.textContent).toContain("Research source unavailable"); await click("Retry"); expect(container.textContent).toContain("malformed"); await click("Retry"); expect(container.textContent).toContain("not found"); expect(container.textContent).not.toContain("SECRET"); await click("Retry"); expect(container.textContent).toContain("No records");
  });
  it("fences late collection responses and aborts on collection change", async () => {
    let resolve!: (value: Response) => void; let signal: AbortSignal | undefined;
    vi.stubGlobal("fetch", vi.fn().mockImplementationOnce((_url, options) => { signal = options.signal; return new Promise(r => { resolve = r; }); }).mockResolvedValue(response({ status: "AVAILABLE", data: { collection: "models", items: [item("model-new")], next_cursor: null, total_count: 1 } })));
    await render(); await render("models"); expect(signal?.aborted).toBe(true); await act(async () => resolve(response(list(["obsolete"])))); expect(container.textContent).toContain("model-new"); expect(container.textContent).not.toContain("obsolete");
  });
  it("fences late detail and coverage after back or new selection", async () => {
    const deferred: Array<(value: Response) => void> = [];
    vi.stubGlobal("fetch", vi.fn(async (url: string) => url.includes("?") ? response(list(["one", "two"])) : new Promise<Response>(resolve => deferred.push(resolve))));
    await render(); await click("one"); await click("Back to results"); await click("two"); await act(async () => deferred[1](response({ status: "AVAILABLE", data: item("two") }))); await act(async () => deferred[0](response({ status: "AVAILABLE", data: item("one") }))); expect(container.querySelector("h2")?.textContent).toBe("two");
    await click("Dataset coverage"); await click("Back to results"); await act(async () => deferred[2](response({ status: "AVAILABLE", data: { dataset_id: "two", requested_start: "2026-01-01T00:00:00Z", requested_end: "2026-06-01T00:00:00Z", per_pair: {}, top_exclusions: [] } }))); expect(container.textContent).not.toContain("Requested period");
  });
  it("filters current page, supports focus, rejects unknown collection without fetch", async () => {
    vi.stubGlobal("fetch", vi.fn().mockResolvedValue(response(list(["one", "two"])))); await render();
    const input = container.querySelector("input")!; expect(input).toBeTruthy(); input.focus(); expect(document.activeElement).toBe(input);
    await act(async () => { Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, "value")!.set!.call(input, "two"); input.dispatchEvent(new Event("input", { bubbles: true })); }); expect(container.textContent).toContain("Current page"); expect([...container.querySelectorAll("tbody button")].map(b => b.textContent)).toEqual(["two"]);
    vi.mocked(fetch).mockClear(); await render("unknown"); expect(container.textContent).toContain("Unknown Research collection"); expect(fetch).not.toHaveBeenCalled();
  });
  it("interacts with experiment lifecycle, executes actions, and renders results panel", async () => {
    if (!globalThis.URL.createObjectURL) {
      globalThis.URL.createObjectURL = vi.fn(() => "blob:test");
      globalThis.URL.revokeObjectURL = vi.fn();
    }
    const expItemDraft = { experiment_id: "exp-ui-1", name: "Alpha Exp", status: "DRAFT", metadata: { hypothesis: "momentum test" }, metrics: {} };
    const expItemSuccess = { experiment_id: "exp-ui-1", name: "Alpha Exp", status: "SUCCESS", metadata: { hypothesis: "momentum test" }, metrics: {} };
    const resultsData = {
      experiment_id: "exp-ui-1",
      status: "SUCCESS",
      result_digest: "digest123",
      runtime_plan_digest: "plandigest456",
      artifact_path: "/tmp/exp-ui-1.json",
      artifact_sha256: "b".repeat(64),
      children: [
        {
          child_id: "child-1",
          pair: "btc_idr",
          status: "SUCCESS",
          capital: "10800000",
          order_ids: ["ord-101", "ord-102"],
          error_message: null,
        },
      ],
    };

    const fetcher = vi.fn(async (url: string, _options?: RequestInit) => {
      if (url.includes("/validate")) {
        return response({ status: "AVAILABLE", data: { ...expItemDraft, status: "VALIDATED" } });
      }
      if (url.includes("/run")) {
        return response({ status: "AVAILABLE", data: expItemSuccess });
      }
      if (url.includes("/results")) {
        return response({ status: "AVAILABLE", data: resultsData });
      }
      if (url.includes("/download")) {
        return response({ schema_version: "v1", experiment: { id: "exp-ui-1" } });
      }
      if (url.includes("experiments/exp-ui-1")) {
        return response({ status: "AVAILABLE", data: expItemDraft });
      }
      return response({ status: "AVAILABLE", data: { collection: "experiments", items: [expItemDraft], next_cursor: null, total_count: 1 } });
    });
    vi.stubGlobal("fetch", fetcher);

    await render("experiments");
    expect(container.textContent).toContain("Alpha Exp");
    await click("exp-ui-1");

    expect(container.textContent).toContain("Validate experiment");
    expect(container.textContent).toContain("Run backtest");

    // Click validate
    await click("Validate experiment");
    expect(container.textContent).toContain("Experiment validated.");
    expect(fetcher).toHaveBeenCalledWith("/api/v1/research/experiments/exp-ui-1/validate", expect.objectContaining({ method: "POST" }));

    // Click run backtest
    await click("Run backtest");
    expect(container.textContent).toContain("Backtest run completed.");
    expect(fetcher).toHaveBeenCalledWith("/api/v1/research/experiments/exp-ui-1/run?background=true", expect.objectContaining({ method: "POST" }));

    // Results panel rendered
    expect(container.textContent).toContain("Experiment execution results · exp-ui-1");
    expect(container.textContent).toContain("btc_idr");
    expect(container.textContent).toContain("child-1");
    expect(container.textContent).toContain("10800000");
    expect(container.textContent).toContain("Live trading fees remain UNKNOWN");
  });

  it("interacts with candidate transitions and agent controls in UI", async () => {
    const candItem = { id: "cand-ui-1", candidate_id: "cand-ui-1", name: "Candidate 1", status: "DRAFT", stage: "CANDIDATE" };
    const agentItem = { id: "agent-ui-1", agent_id: "agent-ui-1", name: "Agent 1", status: "STOPPED" };

    const fetcher = vi.fn(async (url: string) => {
      if (url.includes("/candidates/cand-ui-1/transition")) {
        return response({ status: "AVAILABLE", data: { ...candItem, status: "SHADOW" } });
      }
      if (url.includes("candidates/cand-ui-1")) {
        return response({ status: "AVAILABLE", data: candItem });
      }
      if (url.includes("/agents/agent-ui-1/start")) {
        return response({ status: "AVAILABLE", data: { ...agentItem, status: "RUNNING" } });
      }
      if (url.includes("agents/agent-ui-1")) {
        return response({ status: "AVAILABLE", data: agentItem });
      }
      if (url.includes("candidates?")) {
        return response({ status: "AVAILABLE", data: { collection: "candidates", items: [candItem], next_cursor: null, total_count: 1 } });
      }
      if (url.includes("agents?")) {
        return response({ status: "AVAILABLE", data: { collection: "agents", items: [agentItem], next_cursor: null, total_count: 1 } });
      }
      return response({ status: "AVAILABLE", data: {} });
    });
    vi.stubGlobal("fetch", fetcher);

    // Candidates UI test
    await render("candidates");
    await click("cand-ui-1");
    expect(container.textContent).toContain("Admit to Shadow");
    expect(container.textContent).toContain("Retire candidate");
    await click("Admit to Shadow");
    expect(container.textContent).toContain("Candidate transitioned: ADMIT_TO_SHADOW.");
    expect(fetcher).toHaveBeenCalledWith("/api/v1/research/candidates/cand-ui-1/transition", expect.objectContaining({ method: "POST" }));

    // Agents UI test
    await render("agents");
    await click("agent-ui-1");
    expect(container.textContent).toContain("Start agent");
    expect(container.textContent).toContain("Pause agent");
    expect(container.textContent).toContain("Recover agent");
    expect(container.textContent).toContain("Retire agent");
    await click("Start agent");
    expect(container.textContent).toContain("Agent start completed.");
    expect(fetcher).toHaveBeenCalledWith("/api/v1/research/agents/agent-ui-1/start", expect.objectContaining({ method: "POST" }));
  });

  it("shows an agent's forward performance, virtual fills and gate decisions", async () => {
    const agentItem = { id: "agent-p", agent_id: "agent-p", status: "RUNNING", initial_cash: "500000" };
    const detail = {
      ...agentItem,
      performance: { net_return: "0.0123", max_drawdown: "0.02", closed_trades_count: 1, win_rate: "1", forward_days: 1 },
      activity: {
        held_qty: "0", fills_total: 1,
        fills: [{ at: "2026-12-08T13:00:00+00:00", pair: "btc_idr", side: "SELL", qty: "0.0001", price: "880000000", fee: "371", gross_pnl: "2191.8", phase: "FORWARD" }],
        gate_decisions: [{ event_id: "e1", gate: "g", decision_ts: "2026-12-08T12:00:00+00:00", passed: false, probability: 0.21, threshold: 0.4, reason: "VETOED" }],
      },
    };
    vi.stubGlobal("fetch", vi.fn(async (url: string) => {
      if (url.includes("agents/agent-p")) return response({ status: "AVAILABLE", data: detail });
      if (url.includes("agents?")) return response({ status: "AVAILABLE", data: { collection: "agents", items: [agentItem], next_cursor: null, total_count: 1 } });
      return response({ status: "AVAILABLE", data: {} });
    }));
    await act(async () => root.render(<AgentsResearchPage />));
    await vi.waitFor(() => expect(container.textContent).toContain("1.23%"));
    expect(container.textContent).toContain("Rp 880,000,000");
    expect(container.textContent).toContain("Rp 371");
    expect(container.textContent).toContain("VETOED");
    expect(container.textContent).toContain("0.210");
  });

  it("shows forward-evidence extras (late bars, code segments) only when the API provides them", async () => {
    const agentItem = { id: "agent-x", agent_id: "agent-x", status: "RUNNING", initial_cash: "500000" };
    const base = { net_return: "0", max_drawdown: "0", closed_trades_count: 2, win_rate: "0.5", forward_days: 3 };
    let performance: Record<string, unknown> = {
      ...base, catch_up_bars: 4, catch_up_trades: 1, code_version: "abcdef1234567890",
      code_segments: [
        { git_sha: null, from: "2026-12-01T00:00:00+00:00", forward_bars: 10, closed_trades_count: 0 },
        { git_sha: "abcdef1234567890", from: "2026-12-08T12:00:00+00:00", forward_bars: 30, closed_trades_count: 2 },
      ],
      code_segments_unavailable: null,
    };
    vi.stubGlobal("fetch", vi.fn(async (url: string) => {
      if (url.includes("agents/agent-x")) return response({ status: "AVAILABLE", data: { ...agentItem, performance, activity: {} } });
      if (url.includes("agents?")) return response({ status: "AVAILABLE", data: { collection: "agents", items: [agentItem], next_cursor: null, total_count: 1 } });
      return response({ status: "AVAILABLE", data: {} });
    }));
    await act(async () => root.render(<AgentsResearchPage />));
    await vi.waitFor(() => expect(container.textContent).toContain("Catch-up bars"));
    expect(container.textContent).toContain("abcdef123456");
    expect(container.textContent).toContain("unrecorded code");
    expect(container.textContent).toContain("08/12/2026, 20:00:00 WITA");
    expect(container.textContent).toContain("30 bars · 2 trades");
    performance = { ...performance, code_segments: null, code_segments_unavailable: "AGENT_CODE_VERSIONS_UNREADABLE:OperationalError" };
    await act(async () => root.render(<></>));
    await act(async () => root.render(<AgentsResearchPage />));
    await vi.waitFor(() => expect(container.textContent).toContain("UNAVAILABLE · AGENT_CODE_VERSIONS_UNREADABLE"));
    performance = base;
    await act(async () => root.render(<></>));
    await act(async () => root.render(<AgentsResearchPage />));
    await vi.waitFor(() => expect(container.textContent).toContain("Closed forward trades"));
    expect(container.textContent).not.toContain("Catch-up bars");
  });

  it("interacts with tournament leaderboard, qualification, shadow reconcile, and promotion export", async () => {
    const cohortItem = { id: "cohort-ui-1", cohort_id: "cohort-ui-1", name: "Cohort 1", status: "ACTIVE" };
    const shadowItem = { id: "run-ui-1", run_id: "run-ui-1", name: "Run 1", status: "ACTIVE" };
    const promoItem = { id: "req-ui-1", request_id: "req-ui-1", candidate_id: "cand-1", status: "PENDING" };
    const leaderboardData = {
      cohort_id: "cohort-ui-1",
      leaderboard: [
        { agent_id: "agent-1", rank: 1, score: "2.5", is_qualified: false, closed_trades: 120, forward_days: 95 },
      ],
      exclusions: [{ agent_id: "agent-bad", reason: "INCIDENT_DRAWDOWN", excluded_at_utc: "2026-09-01T00:00:00Z" }],
    };

    const fetcher = vi.fn(async (url: string) => {
      if (url.includes("/leaderboard")) {
        return response({ status: "AVAILABLE", data: leaderboardData });
      }
      if (url.includes("/qualify")) {
        return response({ status: "AVAILABLE", data: { agent_id: "agent-1", qualified: true, rejection_reasons: [] } });
      }
      if (url.includes("/reconcile")) {
        return response({ status: "AVAILABLE", data: { run_id: "run-ui-1", reconciled: true } });
      }
      if (url.includes("/export")) {
        return response({
          status: "AVAILABLE",
          data: {
            request_id: "req-ui-1",
            candidate_id: "cand-1",
            artifact_sha256: "d".repeat(64),
            exported_at_utc: "2026-10-01T00:00:00Z",
          },
        });
      }
      if (url.includes("tournament/cohort-ui-1")) {
        return response({ status: "AVAILABLE", data: cohortItem });
      }
      if (url.includes("portfolio-shadow/run-ui-1")) {
        return response({ status: "AVAILABLE", data: shadowItem });
      }
      if (url.includes("promotions/req-ui-1")) {
        return response({ status: "AVAILABLE", data: promoItem });
      }
      if (url.includes("tournament?")) {
        return response({ status: "AVAILABLE", data: { collection: "tournament", items: [cohortItem], next_cursor: null, total_count: 1 } });
      }
      if (url.includes("portfolio-shadow?")) {
        return response({ status: "AVAILABLE", data: { collection: "portfolio-shadow", items: [shadowItem], next_cursor: null, total_count: 1 } });
      }
      if (url.includes("promotions?")) {
        return response({ status: "AVAILABLE", data: { collection: "promotions", items: [promoItem], next_cursor: null, total_count: 1 } });
      }
      return response({ status: "AVAILABLE", data: {} });
    });
    vi.stubGlobal("fetch", fetcher);

    // Tournament UI test
    await render("tournament");
    await click("cohort-ui-1");
    expect(container.textContent).toContain("View Leaderboard");
    await click("View Leaderboard");
    expect(container.textContent).toContain("Tournament Leaderboard · cohort-ui-1");
    expect(container.textContent).toContain("Rank is not Production qualification");
    expect(container.textContent).toContain("agent-1");
    expect(container.textContent).toContain("INCIDENT_DRAWDOWN");
    await click("Qualify");
    expect(container.textContent).toContain("Agent agent-1: QUALIFIED");

    // Portfolio Shadow UI test
    await render("portfolio-shadow");
    await click("run-ui-1");
    expect(container.textContent).toContain("Reconcile shadow");
    await click("Reconcile shadow");
    expect(container.textContent).toContain("Portfolio shadow reconciled.");

    // Promotions UI test
    await render("promotions");
    await click("req-ui-1");
    expect(container.textContent).toContain("Export governance artifact");
    expect(container.textContent).toContain("NO DEPLOYMENT AUTHORITY");
    await click("Export governance artifact");
    expect(container.textContent).toContain("Governance export artifact generated.");
    expect(container.textContent).toContain("Governance export artifact · req-ui-1");
    expect(container.textContent).toContain("d".repeat(64));
    expect(container.textContent).toContain("Download export JSON");
  });
});
