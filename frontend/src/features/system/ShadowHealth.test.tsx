// @vitest-environment jsdom
import { act } from "react";
import { createRoot, type Root } from "react-dom/client";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { ShadowHealthPage } from "./SystemPages";

const AS_OF = new Date().toISOString();
function envelope(items: { id: string; label: string; text: string; detail?: string }[] | null) {
  const available = items !== null;
  return {
    request_id: "r", as_of: AS_OF, source_revision: "r1", provenance: { source: "local.system-api", revision: "r1" },
    status: !available ? "UNAVAILABLE" : items.length ? "AVAILABLE" : "EMPTY",
    data: {
      page: "shadow", process: null,
      sources: [{
        evidence: {
          source: "research.shadow-health", status: available ? "AVAILABLE" : "UNAVAILABLE",
          source_revision: available ? "s1" : null, as_of: available ? AS_OF : null, source_updated_at: available ? AS_OF : null,
          freshness: available ? "FRESH" : "UNKNOWN", reason: available ? null : "SOURCE_FAILED",
        },
        items: items ?? [], next_cursor: null,
      }],
    },
  };
}

let container: HTMLDivElement, root: Root;
beforeEach(() => { Object.assign(globalThis, { IS_REACT_ACT_ENVIRONMENT: true }); container = document.createElement("div"); document.body.append(container); root = createRoot(container); });
afterEach(async () => { await act(async () => root.unmount()); container.remove(); vi.unstubAllGlobals(); });
const render = async (body: unknown) => {
  const fetcher = vi.fn(async (_url: string) => new Response(JSON.stringify(body)));
  vi.stubGlobal("fetch", fetcher);
  await act(async () => root.render(<ShadowHealthPage now={new Date()} />));
  await vi.waitFor(() => expect(container.querySelector("main")?.textContent).not.toContain("Loading"));
  return fetcher;
};

describe("Shadow health page", () => {
  it("names every feed and agent state in words, with the last bar in WITA", async () => {
    const fetcher = await render(envelope([
      { id: "shadow_health", label: "Shadow fleet", text: "WARN", detail: "eth_idr no new bar for 190 min; c07-a HALTED" },
      { id: "feed:btc_idr", label: "Feed btc_idr", text: "HEALTHY · last bar 12 min ago", detail: "last closed bar 2026-12-10T10:00:00+00:00 · WARN past 120 min" },
      { id: "feed:eth_idr", label: "Feed eth_idr", text: "STALE · last bar 190 min ago", detail: "last closed bar 2026-12-10T07:00:00+00:00 · WARN past 120 min" },
      { id: "feed:sol_idr", label: "Feed sol_idr", text: "NO_BAR", detail: "RUNNING agents, the feed has published no bar for this pair" },
      { id: "feed:xrp_idr", label: "Feed xrp_idr", text: "IDLE · last bar 900 min ago", detail: "last closed bar 2026-12-09T20:00:00+00:00 · WARN past 120 min" },
      { id: "agent:c07-a:v1", label: "c07-a v1", text: "HALTED", detail: "incidents: 1 · last: FEED_GAP" },
      { id: "agent:c02-b:v1", label: "c02-b v1", text: "RUNNING", detail: "incidents: 0" },
    ]));
    expect(String(fetcher.mock.calls[0][0])).toContain("/api/v1/system/shadow");
    const text = container.textContent ?? "";
    for (const word of ["WARN", "HEALTHY", "STALE", "NO_BAR", "IDLE", "HALTED", "RUNNING"]) expect(text).toContain(word);
    expect(text).toContain("eth_idr no new bar for 190 min");
    expect(text).toContain("10/12/2026, 18:00:00 WITA");
    expect(text).toContain("FEED_GAP");
    // Status is carried by a text label inside each badge, never by colour alone.
    const badges = [...container.querySelectorAll(".status-badge")].map((b) => b.textContent);
    expect(badges).toEqual(expect.arrayContaining(["STALE", "NO_BAR", "IDLE", "HALTED", "RUNNING", "HEALTHY"]));
  });

  it("says UNAVAILABLE with the reason instead of an empty, healthy-looking fleet", async () => {
    await render(envelope(null));
    const text = container.textContent ?? "";
    expect(text).toContain("UNAVAILABLE");
    expect(text).toContain("SOURCE FAILED");
    expect(text).not.toContain("HEALTHY");
  });
});
