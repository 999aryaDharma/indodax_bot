// @vitest-environment jsdom
import { act } from "react";
import { createRoot, type Root } from "react-dom/client";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { SystemReadPage } from "./ReadPages";
import type { SystemPage } from "../../api/system";

function fixture(page: SystemPage, status = "AVAILABLE", text = "hello") {
  const names = page === "market-data" ? ["production.market-data", "research.market-data"] : page === "overview" ? ["local.host", "production.market-data", "research.market-data", "local.backup", "local.clock"] : page === "infrastructure" ? ["local.infrastructure", "local.host", "local.backup", "local.clock"] : [`local.${page}`];
  const available = status !== "UNAVAILABLE";
  const envelopeStatus = page === "overview" || page === "infrastructure" ? "PARTIAL" : status;
  return { request_id: "r", as_of: "2026-09-30T12:00:00Z", source_revision: "r1", status: envelopeStatus, provenance: { source: "local.system-api", revision: "r1" }, data: { page, process: ["overview", "infrastructure"].includes(page) ? { scope: "local-api-process", pid: 123, python_version: "3.11.1", uptime_seconds: 3 } : null, sources: names.map(source => ({ evidence: { source, status: available ? "AVAILABLE" : "UNAVAILABLE", source_revision: available ? "source-1" : null, as_of: available ? "2026-09-30T12:00:00Z" : null, source_updated_at: available ? "2026-09-30T12:00:00Z" : null, freshness: available ? "FRESH" : "UNKNOWN", reason: available ? null : "SOURCE_UNCONFIGURED" }, items: available && status !== "EMPTY" ? [{ id: "1", label: "INFO", text, detail: "<script>detail</script>" }] : [], next_cursor: null })) } };
}
let container: HTMLDivElement, root: Root;
beforeEach(() => { Object.assign(globalThis, { IS_REACT_ACT_ENVIRONMENT: true }); container = document.createElement("div"); document.body.append(container); root = createRoot(container); });
afterEach(async () => { await act(async () => root.unmount()); container.remove(); vi.unstubAllGlobals(); });
async function render(page: SystemPage) { await act(async () => root.render(<SystemReadPage page={page} />)); }
async function click(text: string) { const button = [...container.querySelectorAll("button")].find(b => b.textContent === text)!; expect(button).toBeTruthy(); await act(async () => button.click()); }
describe("System read pages", () => {
  it("executes loading, unavailable and genuine empty for all pages", async () => {
    for (const page of ["overview", "market-data", "infrastructure", "logs", "audit", "settings"] as SystemPage[]) {
      let finish!: (r: Response) => void;
      vi.stubGlobal("fetch", () => new Promise<Response>(resolve => { finish = resolve; }));
      await render(page); expect(container.textContent).toContain("Loading");
      await act(async () => finish(new Response(JSON.stringify(fixture(page, "UNAVAILABLE")))));
      expect(container.textContent).toContain("UNAVAILABLE");
      vi.stubGlobal("fetch", async () => new Response(JSON.stringify(fixture(page, "EMPTY"))));
      await click("Refresh"); expect(container.textContent).toContain("No entries");
    }
  });
  it("retries failures, filters bounded reads and opens escaped provided detail", async () => {
    vi.stubGlobal("fetch", async () => new Response("failed", { status: 500 }));
    await render("logs"); expect(container.querySelector('[role="alert"]')).toBeTruthy();
    vi.stubGlobal("fetch", async () => new Response(JSON.stringify(fixture("logs"))));
    await click("Try again"); expect(container.textContent).toContain("hello");
    await click("View detail"); expect(container.textContent).toContain("<script>detail</script>"); expect(container.querySelector("script")).toBeNull();
    const input = container.querySelector("input")!;
    await act(async () => { Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, "value")!.set!.call(input, "hello &"); input.dispatchEvent(new Event("input", { bubbles: true })); });
    const fetcher = vi.fn(async (_url: string) => new Response(JSON.stringify(fixture("logs", "EMPTY")))); vi.stubGlobal("fetch", fetcher);
    await click("Apply filter"); expect(String(fetcher.mock.calls[0][0])).toContain("filter=hello+%26"); expect(container.textContent).toContain("No entries");
    expect(container.querySelector('label[for="system-filter"]')).toBeTruthy();
  });
  it("fences obsolete reads when pages change", async () => {
    const pending: ((r: Response) => void)[] = [];
    vi.stubGlobal("fetch", () => new Promise<Response>(resolve => pending.push(resolve)));
    await render("logs"); await render("audit");
    await act(async () => pending[1](new Response(JSON.stringify(fixture("audit", "AVAILABLE", "new audit")))));
    await act(async () => pending[0](new Response(JSON.stringify(fixture("logs", "AVAILABLE", "obsolete log")))));
    expect(container.textContent).toContain("new audit"); expect(container.textContent).not.toContain("obsolete log");
  });
  it("requests next cursors on market-data and resets pagination when leaving a page", async () => {
    const first = fixture("market-data");
    Object.assign(first.data.sources[0], { next_cursor: "50" });
    vi.stubGlobal("fetch", async () => new Response(JSON.stringify(first)));
    await render("market-data");
    const fetcher = vi.fn(async (_url: string) => new Response(JSON.stringify(fixture("market-data", "AVAILABLE", "next feed"))));
    vi.stubGlobal("fetch", fetcher);
    await click("Next page");
    expect(String(fetcher.mock.calls[0][0])).toContain("cursor=50");
    expect(container.textContent).toContain("next feed");
    await click("First page");
    expect(String(fetcher.mock.calls[1][0])).toContain("cursor=0");
    vi.stubGlobal("fetch", async () => new Response(JSON.stringify(fixture("audit"))));
    await render("audit");
    expect(container.textContent).not.toContain("next feed");
  });
  it("retains same-page evidence as last known during refresh and failure, clears on page change", async () => {
    vi.stubGlobal("fetch", async () => new Response(JSON.stringify(fixture("logs", "AVAILABLE", "known evidence"))));
    await render("logs");
    let finish!: (r: Response) => void;
    vi.stubGlobal("fetch", () => new Promise<Response>(resolve => { finish = resolve; }));
    await click("Refresh");
    expect(container.textContent).toContain("known evidence");
    expect(container.textContent).toContain("Last known");
    expect(container.textContent).not.toContain("AVAILABLE · FRESH");
    await act(async () => finish(new Response("failed", { status: 500 })));
    expect(container.textContent).toContain("known evidence");
    expect(container.textContent).toContain("STALE");
    expect(container.textContent).not.toContain("AVAILABLE · FRESH");
    vi.stubGlobal("fetch", () => new Promise<Response>(() => {}));
    await render("audit");
    expect(container.textContent).not.toContain("known evidence");
  });
});
