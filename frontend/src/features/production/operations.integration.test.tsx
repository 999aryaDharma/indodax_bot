// @vitest-environment jsdom
import { act } from "react";
import { createRoot, type Root } from "react-dom/client";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { ProductionReadPage } from "./route";

// Real backend responses (see tests/integration/lab/api/test_frontend_contract_fixtures.py).
const fixtures = import.meta.glob("../../api/__fixtures__/production/*.json", {
  eager: true,
  import: "default",
}) as Record<string, any>;
const fx = (name: string) =>
  structuredClone(fixtures[`../../api/__fixtures__/production/${name}.json`]);

let container: HTMLDivElement;
let root: Root;
let routes: Record<string, () => Response>;
let fetcher: ReturnType<typeof vi.fn>;

const json = (body: unknown, status = 200) => () => new Response(JSON.stringify(body), { status });

beforeEach(() => {
  vi.stubGlobal("IS_REACT_ACT_ENVIRONMENT", true);
  container = document.createElement("div");
  document.body.append(container);
  root = createRoot(container);
  routes = {
    "/api/v1/production/overview": json(fx("overview")),
    "/api/v1/production/command-state": json(fx("command-state")),
    "/api/v1/production/adoption": json(fx("adoption-pending")),
    "/api/v1/production/portfolio": json(fx("portfolio")),
  };
  fetcher = vi.fn(async (url: string) => {
    const handler = routes[url];
    if (!handler) throw new Error(`unexpected request ${url}`);
    return handler();
  });
  vi.stubGlobal("fetch", fetcher);
});
afterEach(async () => {
  await act(async () => root.unmount());
  container.remove();
  vi.unstubAllGlobals();
});

const render = async () =>
  act(async () => root.render(<ProductionReadPage label="Operations" now={new Date()} />));
const urls = () => fetcher.mock.calls.map(([url]) => url as string);
const text = () => container.textContent ?? "";

describe("Operations control state comes from the backend", () => {
  it("loads fences, adoption and account balances and feeds them to the panel", async () => {
    await render();
    expect(urls()).toEqual(
      expect.arrayContaining([
        "/api/v1/production/overview",
        "/api/v1/production/command-state",
        "/api/v1/production/adoption",
        "/api/v1/production/portfolio",
      ]),
    );
    expect(text()).toContain("Command revision 1");
    expect(text()).toContain("Adoption revision 0");
    expect(text()).toContain("not durable");
    const pending = fx("adoption-pending").data.pending_proposals[0];
    expect(text()).toContain(pending.proposal_id);
    expect(text()).toContain(pending.proposal_hash);
  });

  it("uses the backend revision rather than a constant", async () => {
    const state = fx("command-state");
    state.data.command_revision = 9;
    routes["/api/v1/production/command-state"] = json(state);
    await render();
    expect(text()).toContain("Command revision 9");
    expect(text()).not.toContain("Command revision 1 ");
  });

  it("hides every control from an identity that cannot control", async () => {
    const state = fx("command-state");
    state.data.can_control = false;
    routes["/api/v1/production/command-state"] = json(state);
    await render();
    expect(text()).toContain("Operator controls unavailable for this identity");
    expect(container.querySelector('[aria-label="Operator reason"]')).toBeNull();
    expect([...container.querySelectorAll("button")].map((b) => b.textContent)).not.toContain("Pause Entry");
  });

  it("explains when the API runs without its command surface", async () => {
    const state = fx("command-state");
    state.status = "UNAVAILABLE";
    state.data.evidence.status = "UNAVAILABLE";
    state.data.evidence.reason = "COMMANDS_NOT_ENABLED";
    state.data.command_revision = null;
    state.data.can_control = false;
    routes["/api/v1/production/command-state"] = json(state);
    await render();
    expect(text()).toContain("Guarded commands are not enabled on this Production API");
  });

  it("does not render controls when the control state cannot be loaded", async () => {
    routes["/api/v1/production/command-state"] = json({ detail: { code: "UPSTREAM", message: "boom" } }, 500);
    await render();
    expect(text()).toContain("Could not load operator control state");
    expect(container.querySelector('[aria-label="Operator reason"]')).toBeNull();
  });

  it("keeps the rest of the console when only adoption data fails", async () => {
    routes["/api/v1/production/adoption"] = json({ detail: { code: "UPSTREAM", message: "boom" } }, 500);
    await render();
    expect(text()).toContain("Command revision 1");
    expect(text()).toContain("Adoption data could not be loaded");
    expect(container.querySelector('[aria-label="Operator reason"]')).not.toBeNull();
  });

  it("offers adoption only for balances the account reports as available", async () => {
    routes["/api/v1/production/adoption"] = json(fx("adoption-empty"));
    await render();
    const labels = [...container.querySelectorAll("[aria-label]")].map((el) => el.getAttribute("aria-label"));
    expect(labels).toContain("Adopt BTC");
    expect(labels).not.toContain("Adopt IDR");
  });

  it("does not read control state on other Production pages", async () => {
    routes["/api/v1/production/portfolio"] = json(fx("portfolio"));
    await act(async () => root.render(<ProductionReadPage label="Portfolio" now={new Date()} />));
    expect(urls().some((url) => url.includes("command-state"))).toBe(false);
    expect(urls()).toContain("/api/v1/production/portfolio");
  });
});
