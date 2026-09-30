import { afterEach, describe, expect, it, vi } from "vitest";
import { getSystemRead } from "./system";

export const systemFixture = (page = "logs", status = "AVAILABLE") => ({
  request_id: "request-1", as_of: "2026-09-30T12:00:00Z", source_revision: "local-1", status,
  provenance: { source: "local.system-api", revision: "local-1" },
  data: { page, process: null, sources: [{ evidence: { status: "AVAILABLE", source: `local.${page}`, source_revision: "source-1", as_of: "2026-09-30T12:00:00Z", source_updated_at: "2026-09-30T12:00:00Z", freshness: "FRESH", reason: null }, items: [{ id: "1", label: "INFO", text: "hello", detail: "<script>safe text</script>" }], next_cursor: null }] },
});
afterEach(() => vi.unstubAllGlobals());
describe("System read boundary", () => {
  it("validates and encodes filters while preserving abort", async () => {
    const signal = new AbortController().signal;
    const fetcher = vi.fn(async () => new Response(JSON.stringify(systemFixture())));
    vi.stubGlobal("fetch", fetcher);
    expect((await getSystemRead("logs", { filter: "a&b +", limit: 2 }, signal)).data.sources[0].items[0].text).toBe("hello");
    expect(fetcher.mock.calls[0]).toEqual(["/api/v1/system/logs?limit=2&filter=a%26b+%2B", expect.objectContaining({ signal, method: "GET", credentials: "omit" })]);
  });
  it("rejects malformed evidence, wrong authority and unavailable values", async () => {
    for (const mutate of [
      (b: ReturnType<typeof systemFixture>) => { b.data.sources[0].evidence.as_of = "2026-09-30"; },
      (b: ReturnType<typeof systemFixture>) => { b.data.sources[0].evidence.source = "production.logs"; },
      (b: ReturnType<typeof systemFixture>) => { b.data.sources[0].evidence.status = "UNAVAILABLE"; },
      (b: ReturnType<typeof systemFixture>) => { b.provenance.source = "production-main"; },
      (b: ReturnType<typeof systemFixture>) => { b.status = "UNAVAILABLE"; },
    ]) {
      const body = systemFixture(); mutate(body);
      vi.stubGlobal("fetch", async () => new Response(JSON.stringify(body)));
      await expect(getSystemRead("logs")).rejects.toThrow(/malformed/i);
    }
  });
  it("returns honest unavailable and safe HTTP errors, preserves abort errors", async () => {
    const body = systemFixture("logs", "UNAVAILABLE");
    Object.assign(body.data.sources[0].evidence, { status: "UNAVAILABLE", freshness: "UNKNOWN", reason: "SOURCE_UNCONFIGURED" });
    body.data.sources[0].items = [];
    vi.stubGlobal("fetch", async () => new Response(JSON.stringify(body)));
    expect((await getSystemRead("logs")).status).toBe("UNAVAILABLE");
    vi.stubGlobal("fetch", async () => new Response('password=secret', { status: 500 }));
    await expect(getSystemRead("logs")).rejects.toThrow("System read failed (500)");
    vi.stubGlobal("fetch", async () => { throw new DOMException("Aborted", "AbortError"); });
    await expect(getSystemRead("logs")).rejects.toMatchObject({ name: "AbortError" });
  });
});
