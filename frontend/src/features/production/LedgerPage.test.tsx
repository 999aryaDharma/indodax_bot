// @vitest-environment jsdom
import { act } from "react";
import { createRoot, type Root } from "react-dom/client";
import { renderToStaticMarkup } from "react-dom/server";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import ledgerFixture from "../../api/__fixtures__/production/ledger.json";
import valuationFixture from "../../api/__fixtures__/production/valuation.json";
import type { ApiEnvelope, LedgerView, ValuationView } from "../../api/types";
import type { ProductionStatus } from "../../app/status";
import { DashboardContent } from "./Dashboard";
import { LedgerPage } from "./LedgerPage";
import { TodaySection } from "./Today";

const ledger = () => structuredClone(ledgerFixture) as unknown as ApiEnvelope<LedgerView>;
const now = new Date(ledger().as_of);
let container: HTMLDivElement, root: Root;
beforeEach(() => {
  vi.stubGlobal("IS_REACT_ACT_ENVIRONMENT", true);
  container = document.createElement("div"); document.body.append(container); root = createRoot(container);
});
afterEach(async () => { await act(async () => root.unmount()); container.remove(); vi.unstubAllGlobals(); });
const show = async (body: unknown) => {
  vi.stubGlobal("fetch", vi.fn(async () => new Response(JSON.stringify(body))));
  await act(async () => root.render(<LedgerPage now={now} />));
  await act(async () => { await Promise.resolve(); });
  return container.textContent ?? "";
};

describe("Ledger page", () => {
  it("shows the net result, each closed trade with its agent, and cash movements", async () => {
    const text = await show(ledger());
    for (const needle of ["+Rp 319", "Rp 2.211 fees", "1 won after fees", "Rp 501.119", "demo-hybrid-reversion", "ETH/IDR", "−Rp 207", "Starting cash", "+Rp 500.000"]) {
      expect(text).toContain(needle);
    }
  });

  it("names the reason instead of showing zero when there is no ledger", async () => {
    const body = ledger();
    body.status = "UNAVAILABLE";
    body.data = { ...body.data, evidence: { ...body.data.evidence, status: "UNAVAILABLE", reason: "BOT_LEDGER_NOT_IN_THIS_PROCESS" }, net_pnl: null, cash: null, trades: [], entries: [] };
    const text = await show(body);
    expect(text).toContain("BOT LEDGER NOT IN THIS PROCESS");
    expect(text).not.toContain("Rp 0");
  });
});

describe("Overview with an unpriced coin", () => {
  it("names the coin, keeps the bot equity and its result, and never shows a zero day", () => {
    const valuation = structuredClone(valuationFixture) as unknown as ApiEnvelope<ValuationView>;
    valuation.status = "PARTIAL";
    valuation.data = { ...valuation.data, evidence: { ...valuation.data.evidence, status: "PARTIAL", reason: "UNPRICED_ASSETS:rndr" }, equity: null, exposure: null, exposure_fraction: null, unpriced: ["rndr"] };
    const dashboard = renderToStaticMarkup(<DashboardContent resources={{ valuation }} now={now} />);
    expect(dashboard).toContain("RNDR has no market price");
    expect(dashboard).not.toContain("+Rp 0");
    const status: ProductionStatus = { overview: null, reconciliation: null, risk: null, observedAt: null };
    const today = renderToStaticMarkup(<TodaySection resources={{ valuation, ledger: ledger() }} status={status} now={now} onNavigate={() => {}} />);
    expect(today).toContain("Rp 501.119");
    expect(today).toContain("+Rp 319");
    expect(today).toContain("1 of 3 trades won");
  });
});
