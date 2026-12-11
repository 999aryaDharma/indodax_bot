import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";
import type { ApiEnvelope, PortfolioView, ResourceEvidence } from "../../api/types";
import { accountValue, DashboardContent, dashboardData, type DashboardResources } from "./Dashboard";

const now = new Date("2026-09-30T12:00:00Z");
const evidence: ResourceEvidence = { status: "AVAILABLE", source: "test-production-account", source_revision: "r1", as_of: now.toISOString(), source_updated_at: now.toISOString(), freshness: "FRESH", reason: null };
const envelope = <T,>(data: T): ApiEnvelope<T> => ({ request_id: "test-request", as_of: now.toISOString(), source_revision: "r1", provenance: { source: "test", revision: "r1" }, status: "AVAILABLE", data });
const portfolio = envelope<PortfolioView>({ evidence, balance_authority: "AVAILABLE", balances: [], quote_available: "12345678901234567890.0123", quote_hold: "0", quote_currency: "idr", equity: null });
const render = (resources: DashboardResources, scope = "all") => renderToStaticMarkup(<DashboardContent resources={resources} now={now} scope={scope} />);

describe("dashboard authoritative read projection", () => {
  it("preserves decimal bytes and does not invent an equity mark or return history", () => {
    expect(accountValue(portfolio.data.quote_available, "idr")).toBe("Rp 12.345.678.901.234.567.890,0123");
    const html = render({ portfolio });
    expect(html).toContain("Rp 12.345.678.901.234.567.890,0123");
    expect(html).toContain("Authoritative equity mark unavailable");
    expect(html).toContain("Waiting for portfolio history");
    expect(html).not.toContain("polyline");
  });

  it("hides values for unavailable/empty envelopes and missing resource authority", () => {
    for (const status of ["UNAVAILABLE", "EMPTY"] as const) {
      expect(dashboardData({ ...portfolio, status })).toBeUndefined();
      expect(render({ portfolio: { ...portfolio, status } })).not.toContain("12.345.678");
    }
    expect(render({ portfolio: { ...portfolio, data: { ...portfolio.data, balance_authority: "UNAVAILABLE" } } })).not.toContain("12.345.678");
    expect(dashboardData({ ...portfolio, data: { ...portfolio.data, evidence: { ...evidence, status: "UNKNOWN" } } })).toBeUndefined();
  });

  it("makes stale source evidence visible beside account values", () => {
    const html = render({ portfolio: { ...portfolio, data: { ...portfolio.data, evidence: { ...evidence, freshness: "STALE" } } } });
    expect(html).toContain("STALE");
    expect(html).toContain("test-production-account");
    expect(html).toContain("WITA");
  });

  it("filters pair rows while keeping cash account-wide and unknown orders explicit", () => {
    const orders = envelope({ evidence, total: 2, data: [
      { internal_order_id: "btc", venue_order_id: null, pair: "btc_idr", side: "buy", desired_qty: "0.12345", filled_qty: "0", state: "UNKNOWN" },
      { internal_order_id: "eth", venue_order_id: "v2", pair: "eth_idr", side: "sell", desired_qty: "9.87654", filled_qty: "0", state: "OPEN" },
    ] });
    const html = render({ portfolio, orders }, "btc_idr");
    expect(html).toContain("0.12345");
    expect(html).not.toContain("9.87654");
    expect(html).toContain('class="order-unknown"');
    expect(html).toContain("account-wide");
    expect(html).toContain("12.345.678.901.234.567.890,0123");
  });

  it("treats any reported reconciliation mismatch as critical", () => {
    const html = render({ reconciliation: envelope({ evidence, healthy: true, mismatch_count: 2 }) });
    expect(html).toContain('class="critical-text">MISMATCH');
  });

  it("puts authoritative resource safety alerts before the first metric", () => {
    const html = render({ reconciliation: envelope({ evidence, healthy: false, mismatch_count: 2 }), risk: envelope({ evidence, status: "HALTED", kill_switch_active: true, utilization: null, drawdown: null }), orders: envelope({ evidence, total: 1, data: [{ internal_order_id: "unknown", venue_order_id: null, pair: "btc_idr", side: "buy", desired_qty: "1", filled_qty: "0", state: "UNKNOWN" }] }) });
    for (const alert of ["Reconciliation mismatch detected", "Production risk is HALTED", "Kill switch is ACTIVE", "Unresolved UNKNOWN order detected"]) {
      expect(html.indexOf(alert)).toBeGreaterThan(-1);
      expect(html.indexOf(alert)).toBeLessThan(html.indexOf("Portfolio Equity"));
    }
  });

  it("retains last reported cash with an explicit refresh label", () => {
    const html = renderToStaticMarkup(<DashboardContent resources={{ portfolio }} now={now} refreshing />);
    expect(html).toContain("Refreshing · Last reported snapshots");
    expect(html).toContain("Rp 12.345.678.901.234.567.890,0123");
  });
});
