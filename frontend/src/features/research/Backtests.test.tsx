// @vitest-environment jsdom
import { act } from "react";
import { createRoot, type Root } from "react-dom/client";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import { BacktestDetailPage, BacktestsPage } from "./Backtests";

// Synthetic TEST ONLY runs, shaped like the live /research/backtests rows (2026-12-09).
const metric = (value: string | null, status = "AVAILABLE", reason: string | null = null) => ({ value, status, reason });
const FEE_NOTE = "schedule indodax_taker applied to every fill; not point-in-time";
const gated = {
  id: "exp_a", experiment_id: "exp_a", name: "mvp-eth_idr-c02-m02", status: "SUCCESS",
  manifest: { name: "mvp-eth_idr-c02-m02", pairs: ["eth_idr"], capital: "500000", pipeline_ref: { id: "pipe_eth_c02_m02" }, dataset_ref: { id: "ds_eth" } },
  window: { start: "2024-01-01T01:00:00+00:00", end: "2026-01-01T00:00:00+00:00" },
  performance: {
    basis: "GROSS_AND_NET", closed_trades: 2,
    gross_return: metric("-0.1452"), net_return: metric("-0.5199", "ESTIMATED", FEE_NOTE), gross_pnl: metric("-72625.8"),
    fees: metric("187303", "ESTIMATED", FEE_NOTE), net_pnl: metric("-259928", "ESTIMATED", FEE_NOTE),
    max_drawdown: metric("0.1806"), win_rate: metric("0.5"), profit_factor: metric("0.74"),
  },
};
const plain = {
  id: "exp_b", experiment_id: "exp_b", name: "ta2-btc_idr-c03", status: "SUCCESS",
  manifest: { name: "ta2-btc_idr-c03", pairs: ["btc_idr"], capital: "500000", pipeline_ref: { id: "pipe_btc_c03" } },
  window: null,
  performance: {
    basis: "GROSS", closed_trades: 0,
    gross_return: metric(null, "UNAVAILABLE", "no closed trades"), net_return: metric(null, "UNAVAILABLE", "COST_SCHEDULE_NOT_VERIFIED:evidence"),
    max_drawdown: metric(null, "UNAVAILABLE", "no closed trades"), win_rate: metric(null, "UNAVAILABLE", "no closed trades"),
  },
};
const gate = { passed: true, probability: "0.4784", threshold: "0.4", reason: null };
const report = {
  window: { start: "2024-01-01T01:00:00+00:00", end: "2024-01-03T00:00:00+00:00" },
  fees: { status: "ESTIMATED", reason: FEE_NOTE, buy_rate: "0.0021", sell_rate: "0.0042" },
  pairs: [{
    pair: "eth_idr",
    prices: { status: "AVAILABLE", reason: null, candles: 48, candles_per_point: 1, points: Array.from({ length: 48 }, (_, h) => ({ at: new Date(Date.UTC(2024, 0, 1, 1 + h)).toISOString(), close: String(40_000_000 + h * 10_000), low: String(39_990_000 + h * 10_000), high: String(40_020_000 + h * 10_000) })) },
    gate: { status: "AVAILABLE", entry_signals: 5, outcomes: { PASSED: 2, VETOED: 2, MODEL_FEATURES_WARMUP: 1 }, threshold: "0.4", unmapped: 0 },
  }],
  trades: [
    { pair: "eth_idr", qty: "0.01", opened_at: "2024-01-01T03:00:00Z", closed_at: "2024-01-01T09:00:00Z", buy_price: "40020000", sell_price: "40080000", gross_pnl: "600", gross_return: "0.0015", fee: "2524", net_pnl: "-1924", exit_reason: null, entry_gate: gate },
    { pair: "eth_idr", qty: "0.01", opened_at: "2024-01-01T12:00:00Z", closed_at: "2024-01-02T14:00:00Z", buy_price: "40110000", sell_price: "40330000", gross_pnl: "2200", gross_return: "0.0055", fee: "2536", net_pnl: "-336", exit_reason: null, entry_gate: gate },
  ],
  open_lots: [{ pair: "eth_idr", open_qty: "0.005", price: "40400000" }],
  exit_reason: { status: "UNAVAILABLE", reason: "not recorded" },
  equity: { status: "AVAILABLE", reason: "net", basis: "NET_ESTIMATED", points: [{ at: "2024-01-01", equity: "500000" }, { at: "2024-01-02", equity: "498076" }, { at: "2024-01-03", equity: "497740" }] },
};

let container: HTMLDivElement, root: Root;
beforeEach(() => { vi.stubGlobal("IS_REACT_ACT_ENVIRONMENT", true); container = document.createElement("div"); document.body.append(container); root = createRoot(container); });
afterEach(async () => { await act(async () => root.unmount()); container.remove(); vi.unstubAllGlobals(); });

const json = (body: unknown, status = 200) => new Response(JSON.stringify(body), { status });
const serve = (routes: Record<string, unknown>) => vi.stubGlobal("fetch", vi.fn(async (url: string) => {
  const path = url.replace("/api/v1/research/", "").split("?")[0];
  return path in routes ? json(routes[path]) : json({ detail: "ITEM_NOT_FOUND" }, 404);
}));
const settle = async () => { for (let i = 0; i < 3; i++) await act(async () => { await Promise.resolve(); }); };
const rowsOf = () => [...container.querySelectorAll("tbody tr")].map((tr) => tr.textContent ?? "");

it("lists each run by strategy name, pair, period and results, with net or why not", async () => {
  serve({ backtests: { status: "AVAILABLE", data: { collection: "backtests", items: [plain, gated], next_cursor: null, total_count: 2 } } });
  const onNavigate = vi.fn();
  await act(async () => root.render(<BacktestsPage onNavigate={onNavigate} />));
  await settle();

  const [first, second] = rowsOf();
  expect(first).toContain("Trend pullback + XGBoost");
  expect(first).toContain("C02 + M02");
  expect(first).toContain("ETH/IDR");
  expect(first).toContain("2024");
  expect(first).toContain("−14,52%");
  expect(first).toContain("≈ −51,99%"); // estimated net is marked, never shown as exact
  expect(second).toContain("Time-series momentum");
  expect(second).toContain("jadwal fee belum terverifikasi"); // the reason, not a zero
  expect(second).not.toMatch(/0,00%/);

  await act(async () => container.querySelector<HTMLAnchorElement>("a.bt-name")!.click());
  expect(onNavigate).toHaveBeenCalledWith("/research/backtests?selected=exp_a");
});

it("explains the run, charts every entry and exit, and lists each trade with fee and net", async () => {
  serve({ "backtests/exp_a": { status: "AVAILABLE", data: gated }, "backtests/exp_a/report": { status: "AVAILABLE", data: report } });
  const onNavigate = vi.fn();
  await act(async () => root.render(<BacktestDetailPage id="exp_a" onNavigate={onNavigate} />));
  await settle();
  const text = container.textContent ?? "";

  expect(container.querySelector("h1")?.textContent).toBe("Trend pullback + XGBoost");
  expect(text).toContain("entry hanya diambil kalau probabilitas ≥ 40,00%");
  expect(text).toContain("Strategi memberi 5 sinyal entry: model meloloskan 2, menolak 2, 1 belum bisa dinilai");
  expect(text).toContain("Trailing stop");
  expect(text).toContain("≈ 0,21% saat beli, 0,42% saat jual");

  // Two entries and two exits on the chart; a losing exit is a diamond, not just a red triangle.
  const titles = [...container.querySelectorAll("path.pg-mark title")].map((t) => t.textContent ?? "");
  expect(titles.filter((t) => t.includes("entry"))).toHaveLength(2);
  expect(titles.filter((t) => t.includes("loss net"))).toHaveLength(2);
  expect(container.querySelectorAll("path.pg-sell-down")[0].getAttribute("d")).toContain("L6,0");
  expect(container.querySelectorAll("rect.bt-long")).toHaveLength(2); // long periods
  expect(container.querySelectorAll(".bt-chart polyline")).toHaveLength(2); // price + equity

  const trades = rowsOf();
  expect(trades).toHaveLength(2);
  expect(trades[0]).toContain("Rp 40.020.000");
  expect(trades[0]).toContain("Rp 40.080.000");
  expect(trades[0]).toContain("6 jam");
  expect(trades[0]).toContain("−Rp 1.924");
  expect(trades[0]).toContain("lolos 47,84%");
  expect(trades[1]).toContain("1 hari 2 jam");
  expect(text).toContain("tidak tercatat");
  expect(text).toContain("0,005 ETH @ Rp 40.400.000");

  await act(async () => [...container.querySelectorAll("button")].find((b) => b.textContent?.includes("Semua backtest"))!.click());
  expect(onNavigate).toHaveBeenCalledWith("/research/backtests");
});

it("shows the reason when fees, prices or equity are unavailable instead of numbers", async () => {
  const blocked = {
    ...report,
    fees: { status: "UNAVAILABLE", reason: "COST_SCHEDULE_NOT_VERIFIED:no evidence", buy_rate: null, sell_rate: null },
    pairs: [{ pair: "eth_idr", prices: { status: "UNAVAILABLE", reason: "PRICE_BARS_UNAVAILABLE:DatasetQualityError", points: [] }, gate: null }],
    trades: report.trades.map((t) => ({ ...t, fee: null, net_pnl: null, entry_gate: null })),
    equity: { status: "UNAVAILABLE", reason: "closed trades carry no timestamps", basis: "GROSS", points: [] },
  };
  serve({ "backtests/exp_b": { status: "AVAILABLE", data: { ...plain, name: "mvp-btc_idr-c07" } }, "backtests/exp_b/report": { status: "AVAILABLE", data: blocked } });
  await act(async () => root.render(<BacktestDetailPage id="exp_b" onNavigate={() => {}} />));
  await settle();
  const text = container.textContent ?? "";

  expect(text).toContain("Tidak ada: setiap sinyal entry strategi langsung dijalankan");
  expect(text).toContain("Grafik harga tidak tersedia: price bars unavailable");
  expect(text).toContain("Kurva equity tidak tersedia: closed trades carry no timestamps");
  expect(text).toContain("jadwal fee belum terverifikasi");
  const trades = rowsOf();
  expect(trades[0]).toContain("+Rp 600"); // gross is known
  expect(trades[0]).not.toContain("Model");
});

it("reports a missing run instead of a blank page", async () => {
  serve({});
  await act(async () => root.render(<BacktestDetailPage id="nope" onNavigate={() => {}} />));
  await settle();
  expect(container.querySelector("[role=alert]")?.textContent).toContain("not found");
});
