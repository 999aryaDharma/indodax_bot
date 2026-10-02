import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";
import type { ApiEnvelope, FillsView, OrdersView, ReconciliationView, ResourceEvidence } from "../../api/types";
import { FillsPage, OrdersPage, ReconciliationPage } from "./pages";

const evidence: ResourceEvidence = { status: "AVAILABLE", source: "production-main", source_revision: "r1", as_of: "2026-09-24T12:00:00Z", source_updated_at: "2026-09-24T12:00:00Z", freshness: "FRESH", reason: null };
const envelope = <T,>(data: T): ApiEnvelope<T> => ({ request_id: "req-1", as_of: evidence.as_of!, source_revision: "r1", status: "AVAILABLE", data, provenance: { source: "production-main", revision: "r1" } });

describe("Production read pages", () => {
  it("labels unresolved Orders venue truth and displays source provenance", () => {
    const response = envelope<OrdersView>({ evidence, total: 1, offset: 0, limit: 50, data: [{ internal_order_id: "oms-1", venue_order_id: null, pair: "btc_idr", side: "buy", desired_qty: "0.25", filled_qty: "0", state: "UNKNOWN" }] });
    const html = renderToStaticMarkup(<OrdersPage response={response} state="ready" message={null} now={new Date("2026-09-24T12:00:05Z")} reload={() => undefined} loadMore={() => undefined} loadingMore={false} />);
    expect(html).toContain("UNKNOWN · venue truth unresolved");
    expect(html).toContain("production-main");
    expect(html).toContain("0.25");
    expect(html).toContain("class=\"numeric\"");
  });

  it("calls out stale evidence before displaying last-reported values", () => {
    const stale = { ...evidence, freshness: "STALE" as const };
    const response = envelope<OrdersView>({ evidence: stale, total: 1, offset: 0, limit: 50, data: [{ internal_order_id: "oms-1", venue_order_id: null, pair: "btc_idr", side: "buy", desired_qty: "0.25", filled_qty: "0", state: "OPEN" }] });
    const html = renderToStaticMarkup(<OrdersPage response={response} state="ready" message={null} now={new Date("2026-09-24T12:00:05Z")} reload={() => undefined} loadMore={() => undefined} loadingMore={false} />);
    expect(html.indexOf("STALE PRODUCTION SNAPSHOT")).toBeLessThan(html.indexOf("0.25"));
    expect(html).toContain("class=\"status-value warning\"");
  });

  it("makes a mismatch explicit without adding repair controls", () => {
    const response = envelope<ReconciliationView>({ evidence, healthy: false, mismatch_count: 2 });
    const html = renderToStaticMarkup(<ReconciliationPage response={response} state="ready" message={null} now={new Date("2026-09-24T12:00:05Z")} reload={() => undefined} />);
    expect(html).toContain("RECONCILIATION MISMATCH");
    expect(html).not.toContain("Fix balance");
    expect(html).toContain("2");
  });

  describe("Fills", () => {
    const now = new Date("2026-09-24T12:00:05Z");
    const fill = { fill_id: "fill-1", order_id: "oms-1", pair: "btc_idr", side: "buy", price: "1000000000", qty: "0.01", fee: "1000", fee_currency: "idr", filled_at: "2026-09-24T11:59:00Z" };
    const render = (view: FillsView, state: "ready" | "unavailable" = "ready", loadMore = () => undefined) =>
      renderToStaticMarkup(<FillsPage response={envelope<FillsView>(view)} state={state} message={null} now={now} reload={() => undefined} loadMore={loadMore} loadingMore={false} />);

    it("shows authoritative fill rows with decimals preserved and provenance", () => {
      const html = render({ evidence, total: 1, offset: 0, limit: 50, data: [fill] });
      expect(html).toContain("fill-1");
      expect(html).toContain("BTC_IDR");
      expect(html).toContain("1000000000");
      expect(html).toContain("0.01");
      expect(html).toContain("production-main");
      expect(html).toContain("class=\"numeric\"");
      expect(html).toContain("1 of 1 fills");
    });

    it("never invents fields the fill history did not report", () => {
      const html = render({ evidence, total: 1, offset: 0, limit: 50, data: [{ fill_id: "fill-2", pair: "eth_idr" }] });
      expect(html).toContain("fill-2");
      expect((html.match(/UNAVAILABLE/g) ?? []).length).toBeGreaterThanOrEqual(6);
      expect(html).not.toMatch(/NaN|undefined|null/);
    });

    it("offers more rows only while the source reports more than are loaded", () => {
      expect(render({ evidence, total: 3, offset: 0, limit: 1, data: [fill] })).toContain("Load more fills");
      expect(render({ evidence, total: 1, offset: 0, limit: 50, data: [fill] })).not.toContain("Load more fills");
    });

    it("explains an unavailable history instead of showing an empty table", () => {
      const unavailable = { ...evidence, status: "UNAVAILABLE" as const, reason: "NO_AUTHORITATIVE_FILL_HISTORY_READ_MODEL" };
      const html = render({ evidence: unavailable, data: [] }, "unavailable");
      expect(html).not.toContain("<table");
      expect(html.toLowerCase()).toContain("unavailable");
    });

    it("warns about stale evidence before the first value", () => {
      const html = render({ evidence: { ...evidence, freshness: "STALE" }, total: 1, offset: 0, limit: 50, data: [fill] });
      expect(html.indexOf("STALE PRODUCTION SNAPSHOT")).toBeLessThan(html.indexOf("fill-1"));
    });

    it("has no write controls", () => {
      const html = render({ evidence, total: 1, offset: 0, limit: 50, data: [fill] });
      expect(html).not.toMatch(/Cancel|Amend|Delete|Submit/);
    });
  });
});
