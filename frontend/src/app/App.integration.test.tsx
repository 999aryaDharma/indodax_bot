// @vitest-environment jsdom
import { act } from "react";
import { createRoot, type Root } from "react-dom/client";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import { App } from "./App";
import { routes } from "./context";

let container: HTMLDivElement, root: Root;
beforeEach(() => {
  vi.stubGlobal("IS_REACT_ACT_ENVIRONMENT", true);
  window.history.replaceState({}, "", "/research/datasets");
  container = document.createElement("div"); document.body.append(container); root = createRoot(container);
});
afterEach(async () => { await act(async () => root.unmount()); container.remove(); vi.unstubAllGlobals(); window.localStorage.clear(); });
const render = async () => { await act(async () => root.render(<App />)); };
const button = (name: string) => [...container.querySelectorAll<HTMLButtonElement>("button")].find(b => b.textContent?.trim() === name);
it("opens Research deep links without issuing Production requests and exposes all read collections", async () => {
  const fetcher = vi.fn(async (url: string) => new Response(JSON.stringify({ status: "EMPTY", data: { collection: url.split("/").at(-1)?.split("?")[0], items: [], next_cursor: null, total_count: 0 } })));
  vi.stubGlobal("fetch", fetcher); await render();
  expect(container.querySelector("h1")?.textContent).toBe("Datasets");
  expect(fetcher).toHaveBeenCalled(); expect(fetcher.mock.calls.every(([url]) => url.startsWith("/api/v1/research/"))).toBe(true);
  for (const slug of ["datasets", "pipelines", "backtests", "agents", "portfolio-shadow"]) expect(routes.some(r => r.path === `/research/${slug}`)).toBe(true);
  await act(async () => button("Strategies")!.click());
  expect(window.location.pathname).toBe("/research/strategies"); expect(container.querySelector("h1")?.textContent).toBe("Strategies");
  await act(async () => { window.history.replaceState({}, "", "/research/datasets"); window.dispatchEvent(new PopStateEvent("popstate")); });
  expect(container.querySelector("h1")?.textContent).toBe("Datasets");
});
it("renders System routes and recovers read errors without substituting account truth", async () => {
  window.history.replaceState({}, "", "/system/settings?section=platform");
  const fetcher = vi.fn(async () => { throw new Error("test service unavailable"); }); vi.stubGlobal("fetch", fetcher);
  await render(); expect(container.querySelector("h1")?.textContent).toBe("Settings"); expect(container.textContent).toContain("System read could not be loaded");
  expect(fetcher.mock.calls.length).toBe(1); expect(container.textContent).not.toContain("Portfolio Equity");
  await act(async () => button("Refresh")!.click()); expect(fetcher.mock.calls.length).toBe(2);
  await act(async () => container.querySelector<HTMLButtonElement>('[aria-label="Switch to dark theme"]')!.click());
  expect(document.documentElement.dataset.theme).toBe("dark"); expect(window.localStorage.getItem("indodax-theme")).toBe("dark");
});
it("Fills deep link reads the real backend fill history and renders it with provenance", async () => {
  const fixtures = import.meta.glob("../api/__fixtures__/production/fills-page.json", { eager: true, import: "default" });
  const body = Object.values(fixtures)[0];
  window.history.replaceState({}, "", "/production/fills");
  const fetcher = vi.fn(async () => new Response(JSON.stringify(body)));
  vi.stubGlobal("fetch", fetcher);
  await render();
  // The context bar polls overview, reconciliation and risk; the page itself reads fills once.
  const urls = (fetcher.mock.calls as unknown as [string][]).map(([url]) => url);
  expect(urls.filter((url) => url.includes("/fills/page"))).toEqual(["/api/v1/production/fills/page?offset=0&limit=50"]);
  expect(urls.every((url) => url.startsWith("/api/v1/production/"))).toBe(true);
  expect(container.querySelector("h1")?.textContent).toBe("Fills");
  expect(container.textContent).toContain("fill-1");
  expect(container.textContent).toContain("BTC_IDR");
  expect(container.textContent).toContain("production.fill_history");
  expect(button("Fills")?.getAttribute("aria-current")).toBe("page");
});

const palette = () => document.body.querySelector<HTMLElement>('[role="dialog"][aria-label="Command palette"]');
const pressKey = (init: KeyboardEventInit) => act(async () => { window.dispatchEvent(new KeyboardEvent("keydown", { bubbles: true, ...init })); });
const typeInto = async (el: HTMLInputElement, value: string) => act(async () => {
  const view = el.ownerDocument.defaultView!;
  Object.getOwnPropertyDescriptor(view.HTMLInputElement.prototype, "value")!.set!.call(el, value);
  el.dispatchEvent(new view.Event("input", { bubbles: true }));
});
const offlineFetch = () => { const fetcher = vi.fn(async (_url: string) => { throw new Error("offline"); }); vi.stubGlobal("fetch", fetcher); return fetcher; };

it("opens the command palette with Ctrl+K and Cmd+K and navigates with Enter", async () => {
  window.history.replaceState({}, "", "/system/settings");
  offlineFetch(); await render();
  expect(palette()).toBeNull();
  await pressKey({ key: "k", ctrlKey: true });
  expect(palette()).not.toBeNull();
  await pressKey({ key: "k", ctrlKey: true });
  expect(palette()).toBeNull();
  await pressKey({ key: "K", metaKey: true });
  expect(palette()).not.toBeNull();
  const input = palette()!.querySelector("input")!;
  await typeInto(input, "fills");
  await act(async () => { input.dispatchEvent(new KeyboardEvent("keydown", { key: "Enter", bubbles: true })); });
  expect(window.location.pathname).toBe("/production/fills");
  expect(palette()).toBeNull();
});

it("has a visible search button in the header", async () => {
  window.history.replaceState({}, "", "/system/settings");
  offlineFetch(); await render();
  const trigger = container.querySelector<HTMLButtonElement>('[aria-label="Search (Ctrl K)"]');
  expect(trigger).not.toBeNull();
  await act(async () => trigger!.click());
  expect(palette()).not.toBeNull();
});

it("runs a lookup from the palette on the Search page and keeps the query in the URL", async () => {
  window.history.replaceState({}, "", "/system/settings");
  const fetcher = offlineFetch(); await render();
  await pressKey({ key: "k", ctrlKey: true });
  const input = palette()!.querySelector("input")!;
  await typeInto(input, "cand-btc");
  const option = [...palette()!.querySelectorAll<HTMLElement>('[role="option"]')].find(o => o.textContent === "Search candidates for “cand-btc”")!;
  await act(async () => option.click());
  expect(window.location.pathname + window.location.search).toBe("/search?q=cand-btc&kind=candidates");
  expect(container.querySelector("h1")?.textContent).toBe("Search");
  expect(fetcher.mock.calls.some(([url]) => String(url).startsWith("/api/v1/research/candidates"))).toBe(true);
  expect(container.querySelector<HTMLInputElement>('[aria-label="Search entities"]')!.value).toBe("cand-btc");
  await act(async () => { window.history.replaceState({}, "", "/search?q=ord-1"); window.dispatchEvent(new PopStateEvent("popstate")); });
  expect(container.querySelector<HTMLInputElement>('[aria-label="Search entities"]')!.value).toBe("ord-1");
});

it("opens the record named by ?selected= when a Research collection loads", async () => {
  window.history.replaceState({}, "", "/research/candidates?selected=cand-btc-c07-042");
  const fetcher = vi.fn(async (_url: string) => new Response(JSON.stringify({ status: "EMPTY", data: { collection: "candidates", items: [], next_cursor: null, total_count: 0 } })));
  vi.stubGlobal("fetch", fetcher); await render();
  expect(fetcher.mock.calls.some(([url]) => url === "/api/v1/research/candidates/cand-btc-c07-042")).toBe(true);
});

it("renders the Settings sections and keeps platform system evidence one tab away", async () => {
  window.history.replaceState({}, "", "/system/settings");
  offlineFetch(); await render();
  expect(container.querySelector("h1")?.textContent).toBe("Settings");
  const tabs = () => [...container.querySelectorAll<HTMLElement>('[aria-label="Settings sections"] [role="tab"]')];
  expect(tabs().map(t => t.textContent)).toEqual(["Operator profile", "Notifications", "Console", "API access", "Security", "Platform"]);
  expect(tabs().find(t => t.textContent === "Console")!.getAttribute("aria-selected")).toBe("true");
  await act(async () => tabs().find(t => t.textContent === "Security")!.click());
  expect(window.location.search).toBe("?section=security");
  expect(container.textContent).toContain("Governed elsewhere");
  await act(async () => tabs().find(t => t.textContent === "Platform")!.click());
  expect(window.location.search).toBe("?section=platform");
  expect(container.textContent).toContain("System read could not be loaded");
  expect(container.querySelector('[role="tablist"]')).not.toBeNull();
});

const compactRadio = () => [...container.querySelectorAll<HTMLElement>('[role="radio"]')].find((el) => (el.parentElement?.textContent ?? "").includes("Compact"))!;

it("applies and persists console preferences, and restores them on the next load", async () => {
  window.history.replaceState({}, "", "/system/settings?section=console");
  offlineFetch(); await render();
  expect(document.documentElement.dataset.density).toBe("comfortable");
  await act(async () => compactRadio().click());
  expect(document.documentElement.dataset.density).toBe("compact");
  expect(JSON.parse(window.localStorage.getItem("indodax-console-prefs")!)).toMatchObject({ density: "compact" });
  await act(async () => root.unmount());
  root = createRoot(container);
  await render();
  expect(document.documentElement.dataset.density).toBe("compact");
  expect(compactRadio().getAttribute("aria-checked")).toBe("true");
});

it("opens the preferred landing page only when the app is opened at the root", async () => {
  window.localStorage.setItem("indodax-console-prefs", JSON.stringify({ landingPath: "/research/datasets" }));
  window.history.replaceState({}, "", "/");
  vi.stubGlobal("fetch", vi.fn(async () => new Response(JSON.stringify({ status: "EMPTY", data: { collection: "datasets", items: [], next_cursor: null, total_count: 0 } }))));
  await render();
  expect(window.location.pathname).toBe("/research/datasets");
  await act(async () => root.unmount());
  root = createRoot(container);
  window.history.replaceState({}, "", "/production/orders");
  offlineFetch(); await render();
  expect(window.location.pathname).toBe("/production/orders");
});

it("starts with the sidebar collapsed when the preference says so", async () => {
  window.localStorage.setItem("indodax-console-prefs", JSON.stringify({ collapseSidebar: true }));
  window.history.replaceState({}, "", "/system/settings");
  offlineFetch(); await render();
  expect(container.querySelector(".app-shell")!.classList.contains("sidebar-collapsed")).toBe(true);
});

const toggle = (name: string) => [...container.querySelectorAll<HTMLButtonElement>('[aria-label="Environment"] button')].find(b => b.textContent === name)!;
const navLabels = () => [...container.querySelectorAll<HTMLElement>('nav[aria-label="Main navigation"] .nav-item')].map(b => b.textContent?.trim());

it("shows only the active environment in the sidebar and switches with the toggle", async () => {
  window.history.replaceState({}, "", "/production/orders");
  offlineFetch(); await render();
  expect(toggle("Main").getAttribute("aria-selected")).toBe("true");
  expect(toggle("Research").getAttribute("aria-selected")).toBe("false");
  expect(navLabels()).toContain("Orders");
  expect(navLabels()).not.toContain("Tournament");

  await act(async () => toggle("Research").click());
  expect(window.location.pathname).toBe("/research/workbench");
  expect(toggle("Research").getAttribute("aria-selected")).toBe("true");
  expect(navLabels()).toContain("Tournament");
  expect(navLabels()).not.toContain("Orders");
  expect(container.querySelector(".app-shell")?.getAttribute("data-environment")).toBe("Research Workbench");

  await act(async () => button("Tournament")!.click());
  await act(async () => toggle("Main").click());
  expect(window.location.pathname).toBe("/production/orders");
  await act(async () => toggle("Research").click());
  expect(window.location.pathname).toBe("/research/tournament");
});

it("keeps the environment while visiting shared System pages and search", async () => {
  window.history.replaceState({}, "", "/research/agents");
  offlineFetch(); await render();
  expect(button("Settings")).toBeUndefined();
  await act(async () => { window.history.pushState({}, "", "/system/settings"); window.dispatchEvent(new PopStateEvent("popstate")); });
  expect(window.location.pathname).toBe("/system/settings");
  expect(toggle("Research").getAttribute("aria-selected")).toBe("true");
  expect(navLabels()).toContain("Tournament");
  expect(navLabels()).not.toContain("Orders");
});

it("jumping to a Production page from the palette flips the toggle to Main", async () => {
  window.history.replaceState({}, "", "/research/agents");
  offlineFetch(); await render();
  await pressKey({ key: "k", ctrlKey: true });
  const input = palette()!.querySelector("input")!;
  await typeInto(input, "fills");
  await act(async () => { input.dispatchEvent(new KeyboardEvent("keydown", { key: "Enter", bubbles: true })); });
  expect(toggle("Main").getAttribute("aria-selected")).toBe("true");
  expect(navLabels()).toContain("Fills");
});

it("shows the number of pending approvals on the Approvals menu item, only in Main", async () => {
  vi.useFakeTimers();
  try {
    const fixtures = import.meta.glob("../api/__fixtures__/production/approvals.json", { eager: true, import: "default" });
    const approvals = Object.values(fixtures)[0];
    window.history.replaceState({}, "", "/production/orders");
    const fetcher = vi.fn(async (url: string) => String(url).includes("/production/approvals")
      ? new Response(JSON.stringify(approvals)) : (() => { throw new Error("offline"); })());
    vi.stubGlobal("fetch", fetcher);
    await render();
    await act(async () => { await vi.advanceTimersByTimeAsync(3500); });
    const item = [...container.querySelectorAll<HTMLButtonElement>('nav[aria-label="Main navigation"] .nav-item')].find(b => b.textContent?.startsWith("Approvals"))!;
    expect(item.querySelector(".nav-badge")?.textContent).toBe("2");
    expect(item.getAttribute("aria-label")).toBe("Approvals, 2 pending");

    const before = fetcher.mock.calls.length;
    await act(async () => toggle("Research").click());
    await act(async () => { await vi.advanceTimersByTimeAsync(25000); });
    expect(fetcher.mock.calls.slice(before).some(([url]) => String(url).includes("/production/approvals"))).toBe(false);
  } finally {
    vi.useRealTimers();
  }
});
