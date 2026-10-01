// @vitest-environment jsdom
import { act } from "react";
import { createRoot, type Root } from "react-dom/client";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { ResearchReadPage } from "./ReadPages";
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
});
