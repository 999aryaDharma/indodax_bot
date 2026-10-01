import { renderToStaticMarkup } from "react-dom/server";
import { afterEach, describe, expect, it, vi } from "vitest";
import { App, ProductionOverviewPage } from "./App";
import type { ApiEnvelope, ProductionOverview } from "../api/types";

afterEach(() => vi.unstubAllGlobals());

function render(path = "/production/overview", theme: string | null = null) {
  vi.stubGlobal("window", { location: { pathname: path }, localStorage: { getItem: () => theme } });
  return renderToStaticMarkup(<App />);
}

describe("pen.dev dashboard composition", () => {
  it("provides both themes and the grouped console navigation", () => {
    const html = render();
    expect(html).toContain('aria-label="Switch to dark theme"');
    expect(html).toContain("Production Console");
    expect(html).toContain("Trading");
    expect(html).toContain("Collapse sidebar");
  });

  it("keeps the overview composition visible without inventing account data", () => {
    const html = render();
    for (const title of ["Portfolio Equity", "Daily P&amp;L", "Available Cash", "Portfolio Equity &amp; Drawdown", "Active Positions", "Reconciliation", "Orders", "Risk Overview"]) {
      expect(html).toContain(title);
    }
    expect(html).not.toContain("102,430,000");
    expect(html).not.toContain("HEALTHY");
    expect(html).not.toContain(">LIVE<");
  });

  it("keeps Production panels out of Research", () => {
    const html = render("/research/workbench");
    expect(html).toContain("Research Workbench");
    expect(html).not.toContain("Portfolio Equity &amp; Drawdown");
    expect(html).toContain("Publication does not grant runtime or Production qualification.");
  });

  it("restores the selected dark theme", () => {
    const html = render("/production/overview", "dark");
    expect(html).toContain('data-theme="dark"');
    expect(html).toContain('aria-label="Switch to light theme"');
  });

  it("retains the last known overview during refresh and hides unavailable snapshots", () => {
    const snapshot: ApiEnvelope<ProductionOverview> = { request_id: "last-known", as_of: "2026-09-30T12:00:00Z", source_revision: "r1", provenance: { source: "test", revision: "r1" }, status: "AVAILABLE", data: { mode: "READ_ONLY", market_health: "HEALTHY", venue_health: "WARNING", reconciliation_status: "UNAVAILABLE", risk_status: "UNKNOWN", release_id: "release-last-known", unknown_orders_count: 2 } };
    const props = { snapshot, reload: () => undefined, state: "loading" as const, message: null, now: new Date("2026-09-30T12:00:01Z"), scope: "all" };
    const html = renderToStaticMarkup(<ProductionOverviewPage {...props} />);
    expect(html).toContain("Last reported service snapshot remains visible");
    expect(html).toContain("release-last-known");
    expect(html).toContain("2 UNKNOWN");
    expect(renderToStaticMarkup(<ProductionOverviewPage {...props} snapshot={{ ...snapshot, status: "UNAVAILABLE" }} />)).not.toContain("release-last-known");
  });
});
