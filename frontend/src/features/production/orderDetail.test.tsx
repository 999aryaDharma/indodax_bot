// @vitest-environment jsdom
import { act } from "react";
import { createRoot, type Root } from "react-dom/client";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import type { ApiEnvelope, OrdersView, ResourceEvidence } from "../../api/types";
import { OrdersPage } from "./pages";

const evidence: ResourceEvidence = {
  status: "AVAILABLE",
  source: "production.execution_state",
  source_revision: "9",
  as_of: "2026-10-01T10:00:00Z",
  source_updated_at: "2026-10-01T10:00:00Z",
  freshness: "FRESH",
  reason: null,
};
const orders: ApiEnvelope<OrdersView> = {
  request_id: "req-1",
  as_of: "2026-10-01T10:00:00Z",
  source_revision: "9",
  status: "AVAILABLE",
  provenance: { source: "production-read-service", revision: "9" },
  data: {
    evidence,
    total: 2,
    offset: 0,
    limit: 50,
    data: [
      { internal_order_id: "ord-1", client_order_id: "cl-1", venue_order_id: "v-1", pair: "btc_idr", side: "buy", desired_qty: "0.01", filled_qty: "0.005", state: "PARTIALLY_FILLED" },
      { internal_order_id: "ord-2", client_order_id: null, venue_order_id: null, pair: "eth_idr", side: "sell", desired_qty: "1", filled_qty: "0", state: "OPEN" },
    ],
  },
};
const fills = {
  request_id: "req-f",
  as_of: "2026-10-01T10:00:00Z",
  source_revision: "f1",
  status: "AVAILABLE",
  provenance: { source: "production-read-service", revision: "f1" },
  data: {
    evidence: { ...evidence, source: "production.fill_history", source_revision: "f1" },
    total: 2,
    offset: 0,
    limit: 200,
    data: [
      { fill_id: "f-1", order_id: "ord-1", pair: "btc_idr", side: "buy", price: "1000000000", qty: "0.005", fee: "500", fee_currency: "idr", filled_at: "2026-10-01T09:59:00Z" },
      { fill_id: "f-9", order_id: "ord-other", pair: "btc_idr", side: "buy", price: "999", qty: "1", fee: "1", fee_currency: "idr", filled_at: "2026-10-01T09:58:00Z" },
    ],
  },
};

let container: HTMLDivElement;
let root: Root;
let fetcher: ReturnType<typeof vi.fn>;

beforeEach(() => {
  vi.stubGlobal("IS_REACT_ACT_ENVIRONMENT", true);
  container = document.createElement("div");
  document.body.append(container);
  root = createRoot(container);
  fetcher = vi.fn(async (_url: string) => new Response(JSON.stringify(fills)));
  vi.stubGlobal("fetch", fetcher);
  window.history.replaceState({}, "", "/production/orders");
});
afterEach(async () => {
  await act(async () => root.unmount());
  container.remove();
  vi.unstubAllGlobals();
});

const render = async () => {
  await act(async () =>
    root.render(
      <OrdersPage response={orders} state="ready" message={null} now={new Date("2026-10-01T10:00:05Z")} reload={() => {}} loadMore={() => {}} loadingMore={false} />,
    ),
  );
  await act(async () => { await new Promise((resolve) => setTimeout(resolve, 20)); });
};
const drawer = () => document.body.querySelector<HTMLElement>('[role="dialog"][aria-label^="Order "]');
const openButton = (id: string) => container.querySelector<HTMLButtonElement>(`[aria-label="Open order ${id}"]`)!;

describe("Order detail drawer (02b)", () => {
  it("opens from the order id with every field the OMS snapshot really has", async () => {
    await render();
    expect(drawer()).toBeNull();
    await act(async () => openButton("ord-1").click());
    await act(async () => { await new Promise((resolve) => setTimeout(resolve, 20)); });

    const text = drawer()!.textContent ?? "";
    expect(drawer()!.getAttribute("aria-label")).toBe("Order ord-1");
    for (const value of ["ord-1", "cl-1", "v-1", "BTC_IDR", "BUY", "0.01", "0.005", "PARTIALLY_FILLED"]) {
      expect(text).toContain(value);
    }
  });

  it("lists only this order's fills, with decimals preserved", async () => {
    await render();
    await act(async () => openButton("ord-1").click());
    await act(async () => { await new Promise((resolve) => setTimeout(resolve, 20)); });

    const text = drawer()!.textContent ?? "";
    expect(fetcher.mock.calls[0][0]).toBe("/api/v1/production/fills/page?offset=0&limit=200");
    expect(text).toContain("f-1");
    expect(text).toContain("1000000000");
    expect(text).not.toContain("f-9");
  });

  it("states what the OMS snapshot does not carry instead of inventing it", async () => {
    await render();
    await act(async () => openButton("ord-2").click());
    await act(async () => { await new Promise((resolve) => setTimeout(resolve, 20)); });

    const text = drawer()!.textContent ?? "";
    expect(text).toContain("Limit price");
    expect(text).toContain("Average fill price");
    expect((text.match(/UNAVAILABLE/g) ?? []).length).toBeGreaterThanOrEqual(4);
    expect(text).toContain("No fills for this order in the current fill history.");
    expect(text).not.toMatch(/NaN|undefined/);
  });

  it("closes with Escape or the close button and has no write controls", async () => {
    await render();
    await act(async () => openButton("ord-1").click());
    expect(drawer()!.textContent).not.toMatch(/Cancel order|Amend|Replace/);
    await act(async () => { window.dispatchEvent(new KeyboardEvent("keydown", { key: "Escape" })); });
    expect(drawer()).toBeNull();

    await act(async () => openButton("ord-1").click());
    await act(async () => drawer()!.querySelector<HTMLButtonElement>('[aria-label="Close order detail"]')!.click());
    expect(drawer()).toBeNull();
  });

  it("opens the order named in ?order= so search results land on it", async () => {
    window.history.replaceState({}, "", "/production/orders?order=ord-2");
    await render();
    expect(drawer()?.getAttribute("aria-label")).toBe("Order ord-2");
  });

  it("reports an unavailable fill history without hiding the order", async () => {
    fetcher.mockResolvedValueOnce(
      new Response(JSON.stringify({ ...fills, status: "UNAVAILABLE", data: { evidence: { ...fills.data.evidence, status: "UNAVAILABLE", freshness: "UNKNOWN", reason: "NO_AUTHORITATIVE_FILL_HISTORY_READ_MODEL" }, data: [] } })),
    );
    await render();
    await act(async () => openButton("ord-1").click());
    await act(async () => { await new Promise((resolve) => setTimeout(resolve, 20)); });

    const text = drawer()!.textContent ?? "";
    expect(text).toContain("ord-1");
    expect(text).toContain("Fill history unavailable");
    expect(text).toContain("NO_AUTHORITATIVE_FILL_HISTORY_READ_MODEL");
  });
});
