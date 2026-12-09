// @vitest-environment jsdom
import { act } from "react";
import { createRoot, type Root } from "react-dom/client";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import { PlaygroundPage } from "./Playground";

// Synthetic TEST ONLY agents: one held BTC after a model-approved buy, one was vetoed and waits.
const bar = (hour: number, close: string, qty = "0", cash = "0") => ({ at: `2026-12-08T${String(hour).padStart(2, "0")}:00:00+00:00`, close, qty, cash_delta: cash });
const holder = {
  id: "agent-mvp-btc-c02-m06-v2", agent_id: "agent-mvp-btc-c02-m06-v2", status: "RUNNING", initial_cash: "500000",
  performance: { net_return: "-0.004", closed_trades_count: 0 },
  activity: {
    pair: "btc_idr", first_event_at: "2026-12-08T02:30:00+00:00",
    bars: [bar(1, "100000000"), bar(2, "100000000"), bar(3, "101000000", "0.001", "-100211"), bar(4, "99000000", "0.001", "-100211")],
    fills: [{ at: "2026-12-08T03:00:00+00:00", pair: "btc_idr", side: "BUY", qty: "0.001", price: "100000000", fee: "211", gross_pnl: null, phase: "FORWARD" }],
    gate_decisions: [{ decision_ts: "2026-12-08T03:00:00+00:00", passed: true, probability: 0.42, threshold: 0.4 }],
    position: { qty: "0.001", stop_loss: "98000000", take_profit: null },
  },
};
const waiter = {
  id: "agent-mvp-btc-c07-d03", agent_id: "agent-mvp-btc-c07-d03", status: "RUNNING", initial_cash: "500000",
  performance: { net_return: "0", closed_trades_count: 0 },
  activity: {
    pair: "btc_idr", first_event_at: "2026-12-08T02:30:00+00:00",
    bars: [bar(1, "100000000"), bar(2, "100000000"), bar(3, "101000000"), bar(4, "99000000")],
    fills: [], gate_decisions: [{ decision_ts: "2026-12-08T04:00:00+00:00", passed: false, probability: 0.21, threshold: 0.4 }], position: null,
  },
};
const response = (body: unknown) => new Response(JSON.stringify(body));
let container: HTMLDivElement, root: Root;
beforeEach(() => { vi.stubGlobal("IS_REACT_ACT_ENVIRONMENT", true); container = document.createElement("div"); document.body.append(container); root = createRoot(container); });
afterEach(async () => { await act(async () => root.unmount()); container.remove(); vi.unstubAllGlobals(); });

it("shows each agent's lane, state, wallet race and the focused agent's story in plain words", async () => {
  vi.stubGlobal("fetch", vi.fn(async (url: string) => {
    for (const agent of [holder, waiter]) if (url.includes(`agents/${agent.id}`)) return response({ status: "AVAILABLE", data: agent });
    return response({ status: "AVAILABLE", data: { collection: "agents", items: [holder, waiter].map(({ activity: _a, performance: _p, ...rest }) => rest), next_cursor: null, total_count: 2 } });
  }));
  await act(async () => root.render(<PlaygroundPage />));
  await vi.waitFor(() => expect(container.textContent).toContain("Ikut tren + model penjaga anomali"));

  const text = container.textContent ?? "";
  expect(text).toContain("BTC/IDR · 2 agent");
  expect(text).toContain("Memegang koin");
  expect(text).toContain("Menunggu peluang");
  expect(text).toContain("Model memberi peluang naik 42% (minimal 40%), jadi boleh beli.");
  expect(text).toContain("stop loss");
  expect(text).toContain("Istilah di halaman ini");
  expect(container.querySelectorAll(".pg-glossary dt")).toHaveLength(12);
  // Wallet after the buy: 500,000 - 100,211 + 0.001 × 99,000,000 = 498,789, against 500,000 at the start.
  expect(text).toContain("−0,24%");

  const other = [...container.querySelectorAll("button")].find((b) => b.textContent?.includes("Pantul balik + model deep learning"));
  await act(async () => other!.click());
  expect(container.textContent).toContain("hanya memberi peluang naik 21% (butuh 40%). Beli dibatalkan.");
});
