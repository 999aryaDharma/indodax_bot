// @vitest-environment jsdom
import { act } from "react";
import { createRoot, type Root } from "react-dom/client";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import { ScoutPage } from "./ScoutPage";

// Synthetic TEST ONLY report: one strong prospect with a pump flag, one weak downtrend coin.
const prospect = (pair: string, overall: number, r30: number, trend: number, flags: string[]) => ({
  pair, name: pair.toUpperCase().replace("_", "/"), overall, flags,
  attributes: { momentum_30d: overall, momentum_7d: overall, volume_surge: overall, trend: trend * 50, liquidity: 40 },
  metrics: { close: "1000", return_7d: r30 / 4, return_30d: r30, median_volume_idr_30d: "2500000000", volume_surge: 2.6, trend, atr_pct: 0.2, from_high_90d: -0.1, max_day_14d: 0.5, bars: 130 },
});
const report = {
  status: "AVAILABLE",
  data: {
    policy_version: "scout_v1", as_of: "2026-12-09T03:00:00+00:00", runs: 3, btc_return_30d: -0.35,
    weights: { momentum_30d: 0.3, momentum_7d: 0.2, volume_surge: 0.2, trend: 0.15, liquidity: 0.15 },
    universe: { pairs_listed: 446, evaluated: 28, excluded: { TOO_ILLIQUID: 358, MAJOR: 3 }, fetch_failed: 0 },
    prospects: [prospect("pie_idr", 97, 1.94, 2, ["PUMP", "VOLATILE"]), prospect("doge_idr", 42, -0.28, 0, [])],
  },
};
let container: HTMLDivElement, root: Root;
beforeEach(() => { vi.stubGlobal("IS_REACT_ACT_ENVIRONMENT", true); container = document.createElement("div"); document.body.append(container); root = createRoot(container); });
afterEach(async () => { await act(async () => root.unmount()); container.remove(); vi.unstubAllGlobals(); });
const serve = (body: unknown) => vi.stubGlobal("fetch", vi.fn(async () => new Response(JSON.stringify(body))));
const render = async () => { await act(async () => root.render(<ScoutPage />)); await act(async () => { await Promise.resolve(); }); };

it("shows each prospect as a player card with rating, attributes, stats, verdict and risks", async () => {
  serve(report);
  await render();
  const cards = [...container.querySelectorAll<HTMLElement>(".scout-card")];
  expect(cards.map((c) => c.dataset.pair)).toEqual(["pie_idr", "doge_idr"]);
  const top = cards[0].textContent ?? "";
  expect(top).toContain("97");
  expect(top).toContain("Momentum 30d");
  expect(top).toContain("+194,00%");
  expect(top).toContain("+229,00%"); // relative strength vs BTC: 194% - (-35%)
  expect(top).toContain("uptrend");
  expect(top).toContain("Pump?");
  expect(cards[1].textContent).toContain("Masih downtrend");
  expect(container.textContent).toContain("bukan sinyal beli");
  expect(container.textContent).toContain("358 terlalu sepi");
});

it("says the scout has not run yet instead of showing an empty list", async () => {
  serve({ status: "UNAVAILABLE", reason: "SCOUT_NOT_RUN_YET" });
  await render();
  expect(container.textContent).toContain("Scout belum pernah jalan");
  expect(container.querySelector(".scout-card")).toBeNull();
});
