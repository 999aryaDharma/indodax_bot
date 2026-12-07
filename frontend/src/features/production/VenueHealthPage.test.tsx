// @vitest-environment jsdom
import { act } from "react";
import { createRoot, type Root } from "react-dom/client";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { VenueHealthPage } from "./VenueHealthPage";

const fixtures = import.meta.glob("../../api/__fixtures__/production/venue-health.json", { eager: true, import: "default" }) as Record<string, any>;
const fixture = () => structuredClone(Object.values(fixtures)[0]);

let container: HTMLDivElement, root: Root;
beforeEach(() => {
  vi.stubGlobal("IS_REACT_ACT_ENVIRONMENT", true);
  container = document.createElement("div"); document.body.append(container); root = createRoot(container);
});
afterEach(async () => { await act(async () => root.unmount()); container.remove(); vi.unstubAllGlobals(); });

const render = async (body: unknown) => {
  vi.stubGlobal("fetch", vi.fn(async () => new Response(JSON.stringify(body))));
  await act(async () => root.render(<VenueHealthPage now={new Date()} />));
  await act(async () => { await Promise.resolve(); });
};

describe("Indodax venue health", () => {
  it("shows what this process observed: requests, errors, rate and latency", async () => {
    await render(fixture());
    expect(container.querySelector("h1")?.textContent).toBe("Indodax");
    const text = container.textContent!;
    expect(text).toContain("Total requests");
    expect(text).toContain("3");
    expect(text).toContain("66.67%"); // success rate = 1 - the 33.33% error rate
    expect(text).toContain("TimeoutError");
    expect(text).toContain("get_account_snapshot");
  });

  it("is explicit that these are observations from this process, not a probe", async () => {
    await render(fixture());
    expect(container.textContent).toContain("this process observed");
    expect(container.textContent).toContain("No extra calls are made to measure it");
  });

  it("never claims a healthy zero when nothing was observed", async () => {
    const empty = fixture();
    empty.status = "PARTIAL";
    empty.data = { ...empty.data, evidence: { ...empty.data.evidence, status: "PARTIAL", reason: "NO_REQUESTS_OBSERVED" }, requests_total: 0, errors_total: 0, error_rate: null, latency_p50_ms: null, latency_p95_ms: null, last_success_at: null, last_error_at: null, last_error_kind: null, by_method: [] };
    await render(empty);
    expect(container.textContent).toContain("NO OBSERVATIONS");
    expect(container.textContent).not.toContain("100.00%");
  });

  it("states that the key permission scope cannot be read from the API", async () => {
    await render(fixture());
    expect(container.textContent).toContain("What the key actually permits is UNAVAILABLE");
    expect(container.textContent).toContain("does not expose");
  });

  it("says the trader uses a trade key instead of claiming there is no trade path", async () => {
    const trading = fixture();
    trading.data = { ...trading.data, trade_client_in_use: true };
    await render(trading);
    expect(container.textContent).toContain("IN USE BY TRADER");
    expect(container.textContent).not.toContain("no trade code path");
    expect(container.textContent).not.toContain("BLOCKED IN CODE");
  });

  it("shows the backend reason when no recorder is configured", async () => {
    const unavailable = fixture();
    unavailable.status = "UNAVAILABLE";
    unavailable.data = { evidence: { status: "UNAVAILABLE", source: "production.venue_health", source_revision: null, as_of: null, source_updated_at: null, freshness: "UNKNOWN", reason: "VENUE_HEALTH_NOT_CONFIGURED" }, window_seconds: null, requests_total: 0, errors_total: 0, error_rate: null, latency_p50_ms: null, latency_p95_ms: null, last_success_at: null, last_error_at: null, last_error_kind: null, by_method: [], permission_scope: "UNAVAILABLE", permission_scope_reason: null };
    await render(unavailable);
    expect(container.textContent).toContain("VENUE HEALTH NOT CONFIGURED");
  });
});
