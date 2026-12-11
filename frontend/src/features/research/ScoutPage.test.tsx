// @vitest-environment jsdom
import { act } from "react";
import { createRoot, type Root } from "react-dom/client";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import { ScoutPage } from "./ScoutPage";

// Synthetic TEST ONLY report: one strong prospect with a pump flag, one weak downtrend coin with no FDV.
const prospect = (pair: string, overall: number, r30: number, trend: number, flags: string[], floatRatio: number | null) => ({
  pair, name: pair.toUpperCase().replace("_", "/"), overall, flags,
  attributes: { size: overall, momentum: overall, float: floatRatio === null ? null : floatRatio * 100, activity: 70, trend: trend * 50 },
  metrics: {
    close: "1000", return_7d: r30 / 4, return_30d: r30, median_volume_idr_30d: "2500000000", volume_surge: 2.6, trend, atr_pct: 0.2, from_high_90d: -0.1, max_day_14d: 0.5, bars: 130,
    coin_id: pair, market_cap_usd: 23_000_000, fdv_usd: floatRatio === null ? null : 23_000_000 / floatRatio, float_ratio: floatRatio, volume_to_cap: 0.04, from_ath: -0.95, market_cap_rank: 640,
  },
});
const report = {
  status: "AVAILABLE",
  data: {
    policy_version: "scout_v2", as_of: "2026-12-09T03:00:00+00:00", runs: 9, btc_return_30d: -0.35,
    weights: { size: 0.25, momentum: 0.25, float: 0.2, activity: 0.15, trend: 0.15 },
    universe: { pairs_listed: 446, evaluated: 20, excluded: { TOO_ILLIQUID: 358, NOT_SMALL_CAP: 6, MAJOR: 3 }, fetch_failed: 0 },
    prospects: [prospect("pie_idr", 97, 1.94, 2, ["PUMP", "DEEP_DRAWDOWN"], 1), prospect("doge_idr", 42, -0.28, 0, ["LOW_FLOAT"], null)],
    track_record: { status: "AVAILABLE", reports: 2, picks: 20, missing: 1, mean_return: 0.12, mean_btc_return: 0.02, beat_btc_rate: 0.65, best: 0.8, worst: -0.3 },
    sources: { market: "CoinGecko public API", bars: "Indodax" },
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
  expect(top).toContain("Float");
  expect(top).toMatch(/US\$23\sjt/); // Intl puts a no-break space there
  expect(top).toContain("hampir semua supply sudah beredar");
  expect(top).toContain("−90% dari ATH");
  expect(top).toContain("+194,00%");
  expect(top).toContain("+229,00%"); // relative strength vs BTC: 194% - (-35%)
  expect(top).toContain("uptrend");
  expect(top).toContain("Pump?");
  expect(cards[1].textContent).toContain("Masih downtrend");
  expect(cards[1].textContent).toContain("Low float");
  const floatRow = [...cards[1].querySelectorAll(".scout-attrs li")].find((li) => li.textContent?.startsWith("Float"));
  expect(floatRow?.querySelector("b")?.textContent).toBe("—"); // unknown FDV is never shown as 0
  expect(container.textContent).toContain("bukan sinyal beli");
  expect(container.textContent).toContain("358 terlalu sepi");
  expect(container.textContent).toContain("6 market cap > US$1 miliar");
  const track = container.querySelector(".scout-track")?.textContent ?? "";
  expect(track).toContain("20");
  expect(track).toContain("65");
  expect(container.textContent).toContain("CoinGecko");
});

it("says the scout has not run yet instead of showing an empty list", async () => {
  serve({ status: "UNAVAILABLE", reason: "SCOUT_NOT_RUN_YET" });
  await render();
  expect(container.textContent).toContain("Scout belum pernah jalan");
  expect(container.querySelector(".scout-card")).toBeNull();
});

it("shows a return over a missing day as unknown, never as 0%", async () => {
  const gap = prospect("gap_idr", 60, 0.5, 1, ["PUMP_UNKNOWN"], 1);
  const metrics = { ...gap.metrics, return_7d: null, return_30d: null, max_day_14d: null, unavailable: ["return_7d", "return_30d", "max_day_14d"] };
  serve({ ...report, data: { ...report.data, prospects: [{ ...gap, metrics }] } });
  await render();
  const stat = (label: string) => [...container.querySelectorAll(".scout-stats div")].find((d) => d.querySelector("dt")?.textContent === label)?.querySelector("dd");
  for (const label of ["Return 7d", "Return 30d", "vs BTC 30d"]) {
    expect(stat(label)?.textContent).toBe("—");
    expect(stat(label)?.className).toBe("");
  }
  expect(container.textContent).toContain("Pump: tidak diketahui");
});
