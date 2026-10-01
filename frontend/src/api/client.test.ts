import { afterEach, describe, expect, it, vi } from "vitest";
import { ControlPlaneError, getProductionOrdersPage, getProductionOverview, getProductionPortfolio, getProductionSnapshot, snapshotResource, overviewDataForDisplay } from "./client";
import type { ApiEnvelope, PortfolioView, ProductionOverview } from "./types";
import viteConfig from "../../vite.config.ts";

const overview: ProductionOverview = {
  mode: "SHADOW",
  release_id: null,
  market_health: "HEALTHY",
  venue_health: "HEALTHY",
  reconciliation_status: "AVAILABLE",
  unknown_orders_count: 0,
  risk_status: "UNKNOWN",
};

afterEach(() => vi.unstubAllGlobals());

describe("Production overview client", () => {
  it("uses one validated snapshot and keeps per-resource unavailability", async () => {
    const evidence = { status: "UNAVAILABLE", source: "production", source_revision: null, as_of: null, source_updated_at: null, freshness: "UNKNOWN", reason: "NOT_CONFIGURED" };
    const data = {
      overview,
      portfolio: { evidence, balances: [], quote_available: null, quote_hold: null, quote_currency: null, equity: null, balance_authority: "UNAVAILABLE" },
      positions: { evidence, data: [], financial_authority: "UNAVAILABLE" },
      orders: { evidence, data: [], total: null },
      risk: { evidence, status: "UNKNOWN", kill_switch_active: null, utilization: null, drawdown: null },
      reconciliation: { evidence, healthy: null, mismatch_count: null },
      audit: { evidence, last_event: null },
    };
    const body = { request_id: "snapshot-one", as_of: "2026-09-30T12:00:00Z", source_revision: "r1", status: "PARTIAL", provenance: { source: "production", revision: "r1" }, data };
    const fetchMock = vi.fn().mockResolvedValue(new Response(JSON.stringify(body)));
    vi.stubGlobal("fetch", fetchMock);
    const snapshot = await getProductionSnapshot();
    expect(fetchMock).toHaveBeenCalledTimes(1);
    expect(fetchMock.mock.calls[0][0]).toBe("/api/v1/production/snapshot");
    expect(snapshotResource(snapshot, snapshot.data.portfolio)).toMatchObject({ status: "UNAVAILABLE", request_id: "snapshot-one" });
    const reconciliation = { evidence: { ...evidence, status: "AVAILABLE", source: "production.reconciliation", source_revision: "recon-r2", source_updated_at: body.as_of, as_of: body.as_of, freshness: "FRESH", reason: null }, healthy: true, mismatch_count: 0 };
    vi.stubGlobal("fetch", vi.fn().mockResolvedValue(new Response(JSON.stringify({ ...body, source_revision: "aggregate-r2", data: { ...data, reconciliation } }))));
    const operational = await getProductionSnapshot();
    expect(snapshotResource(operational, operational.data.reconciliation)).toMatchObject({ status: "AVAILABLE", source_revision: "aggregate-r2", data: { healthy: true, evidence: { source_revision: "recon-r2", source_updated_at: body.as_of } } });
    vi.stubGlobal("fetch", vi.fn().mockResolvedValue(new Response(JSON.stringify({ ...body, data: { ...data, reconciliation: { ...reconciliation, evidence: { ...reconciliation.evidence, source_updated_at: "2026-09-30T12:00:00" } } } }))));
    await expect(getProductionSnapshot()).rejects.toMatchObject({ code: "INVALID_RESPONSE" });
    vi.stubGlobal("fetch", vi.fn().mockResolvedValue(new Response(JSON.stringify({ ...body, data: { ...data, risk: { ...data.risk, utilization: 3.14 } } }))));
    await expect(getProductionSnapshot()).rejects.toMatchObject({ code: "INVALID_RESPONSE" });
  });
  it("does not display operational values from EMPTY snapshots", () => {
    const empty: ApiEnvelope<ProductionOverview> = {
      request_id: "request-empty",
      as_of: "2026-09-23T00:00:00Z",
      source_revision: "empty-r1",
      status: "EMPTY",
      data: overview,
      provenance: { source: "production-main", revision: "empty-r1" },
    };
    expect(overviewDataForDisplay(empty)).toBeUndefined();
  });

  it("sends a request ID and preserves backend string values", async () => {
    const data = { ...overview, equity: "102.43000000" };
    const response: ApiEnvelope<typeof data> = {
      request_id: "server-request",
      as_of: "2026-09-23T00:00:00Z",
      source_revision: "ledger-r17",
      status: "AVAILABLE",
      data,
      provenance: { source: "production-main", revision: "r17" },
    };
    const fetchMock = vi.fn().mockResolvedValue(new Response(JSON.stringify(response), { status: 200 }));
    vi.stubGlobal("fetch", fetchMock);

    const result = await getProductionOverview();

    expect((result.data as ProductionOverview & { equity: string }).equity).toBe("102.43000000");
    expect(fetchMock).toHaveBeenCalledWith(
      "/api/v1/production/overview",
      expect.objectContaining({
        method: "GET",
        credentials: "omit",
        cache: "no-store",
        headers: expect.objectContaining({ "X-Request-ID": expect.any(String) }),
      }),
    );
  });

  it("preserves explicit unavailable snapshots", async () => {
    const response: ApiEnvelope<ProductionOverview> = {
      request_id: "request-2",
      as_of: "2026-09-23T00:00:00Z",
      source_revision: "unavailable",
      status: "UNAVAILABLE",
      data: { ...overview, mode: null, release_id: null, market_health: "UNKNOWN", venue_health: "UNKNOWN", reconciliation_status: "UNAVAILABLE", unknown_orders_count: null, risk_status: "UNKNOWN" },
      provenance: { source: "production-main", revision: "unavailable" },
    };
    vi.stubGlobal("fetch", vi.fn().mockResolvedValue(new Response(JSON.stringify(response), { status: 200 })));

    await expect(getProductionOverview()).resolves.toMatchObject({ status: "UNAVAILABLE", data: { unknown_orders_count: null } });
  });

  it("rejects malformed successful snapshots and accepts explicit empty state", async () => {
    vi.stubGlobal("fetch", vi.fn().mockResolvedValue(new Response(JSON.stringify({ status: "READY" }), { status: 200 })));
    await expect(getProductionOverview()).rejects.toMatchObject({ code: "INVALID_RESPONSE", retryable: false });

    const empty: ApiEnvelope<ProductionOverview> = {
      request_id: "request-empty",
      as_of: "2026-09-23T00:00:00Z",
      source_revision: "empty-r1",
      status: "EMPTY",
      data: { ...overview, mode: null, release_id: null, market_health: "UNKNOWN", venue_health: "UNKNOWN", reconciliation_status: "UNAVAILABLE", unknown_orders_count: null, risk_status: "UNKNOWN" },
      provenance: { source: "production-main", revision: "empty-r1" },
    };
    vi.stubGlobal("fetch", vi.fn().mockResolvedValue(new Response(JSON.stringify({ ...empty, as_of: "2026-09-23T00:00:00" }), { status: 200 })));
    await expect(getProductionOverview()).rejects.toMatchObject({ code: "INVALID_RESPONSE", retryable: false });

    vi.stubGlobal("fetch", vi.fn().mockResolvedValue(new Response(JSON.stringify(empty), { status: 200 })));
    await expect(getProductionOverview()).resolves.toMatchObject({ status: "EMPTY" });
  });

  it("keeps API errors stable and marks network failures retryable", async () => {
    vi.stubGlobal("fetch", vi.fn().mockResolvedValue(new Response(JSON.stringify({ error: {
      code: "CAPABILITY_REQUIRED", message: "Read capability required", retryable: false,
    } }), { status: 403 })));
    await expect(getProductionOverview()).rejects.toMatchObject({ code: "CAPABILITY_REQUIRED", retryable: false });

    vi.stubGlobal("fetch", vi.fn().mockRejectedValue(new TypeError("offline")));
    const request = getProductionOverview();
    await expect(request).rejects.toBeInstanceOf(ControlPlaneError);
    await expect(request).rejects.toMatchObject({ code: "API_UNAVAILABLE", retryable: true });
  });

  it("preserves the FastAPI capability denial detail shape", async () => {
    vi.stubGlobal("fetch", vi.fn().mockResolvedValue(new Response(JSON.stringify({ detail: {
      code: "PRODUCTION_READ_FORBIDDEN", request_id: "request-denied",
    } }), { status: 403 })));
    await expect(getProductionOverview()).rejects.toMatchObject({
      code: "PRODUCTION_READ_FORBIDDEN", retryable: false, requestId: expect.any(String),
    });
  });

  it("validates portfolio provenance and preserves exact Decimal strings", async () => {
    const data: PortfolioView = {
      evidence: {
        status: "AVAILABLE", source: "production.indodax.account", source_revision: "account-r3",
        as_of: "2026-09-24T00:00:00Z", source_updated_at: "2026-09-24T00:00:00Z", freshness: "FRESH", reason: null,
      },
      balances: [{ currency: "idr", available: "1000.00000001", hold: "2.5", total: "1002.50000001" }],
      quote_available: "1000.00000001", quote_hold: "2.5", quote_currency: "idr", equity: null,
      balance_authority: "AVAILABLE",
    };
    vi.stubGlobal("fetch", vi.fn().mockResolvedValue(new Response(JSON.stringify({
      request_id: "portfolio-request", as_of: "2026-09-24T00:00:00Z", source_revision: "account-r3",
      status: "AVAILABLE", data, provenance: { source: "production.indodax.account", revision: "account-r3" },
    }), { status: 200 })));

    const result = await getProductionPortfolio();

    expect(result.data.balances[0].available).toBe("1000.00000001");
    expect(result.data.equity).toBeNull();
  });

  it("requests bounded order pages with the requested offset and limit", async () => {
    const response = {
      request_id: "orders-request", as_of: "2026-09-24T00:00:00Z", source_revision: "orders-r1",
      status: "AVAILABLE", provenance: { source: "production.oms", revision: "orders-r1" },
      data: {
        evidence: { status: "AVAILABLE", source: "production.oms", source_revision: "orders-r1", as_of: null, source_updated_at: null, freshness: "UNKNOWN", reason: null },
        data: [], total: 105, offset: 100, limit: 5,
      },
    };
    const fetchMock = vi.fn().mockResolvedValue(new Response(JSON.stringify(response), { status: 200 }));
    vi.stubGlobal("fetch", fetchMock);

    const result = await getProductionOrdersPage(100, 5);

    expect(result.data).toMatchObject({ total: 105, offset: 100, limit: 5, data: [] });
    expect(fetchMock.mock.calls[0][0]).toBe("/api/v1/production/orders/page?offset=100&limit=5");
  });

  it("proxies the same-origin API path to the local backend in development", () => {
    expect(viteConfig.server?.proxy?.["/api/v1"]).toMatchObject({
      target: `http://127.0.0.1:${process.env.BACKEND_PORT || process.env.PRODUCTION_API_PORT || "8001"}`,
    });
  });

  it("rejects a portfolio envelope with invalid source evidence", async () => {
    vi.stubGlobal("fetch", vi.fn().mockResolvedValue(new Response(JSON.stringify({
      request_id: "bad-portfolio", as_of: "2026-09-24T00:00:00Z", source_revision: "r1", status: "AVAILABLE",
      data: { evidence: { status: "AVAILABLE" }, balances: [], balance_authority: "AVAILABLE" },
      provenance: { source: "production", revision: "r1" },
    }), { status: 200 })));

    await expect(getProductionPortfolio()).rejects.toMatchObject({ code: "INVALID_RESPONSE", retryable: false });
  });
});
