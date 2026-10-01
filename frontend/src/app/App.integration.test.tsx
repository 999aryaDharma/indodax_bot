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
  expect(container.querySelector("h1")?.textContent).toBe("datasets");
  expect(fetcher).toHaveBeenCalled(); expect(fetcher.mock.calls.every(([url]) => url.startsWith("/api/v1/research/"))).toBe(true);
  for (const slug of ["datasets", "pipelines", "backtests", "agents", "portfolio-shadow"]) expect(routes.some(r => r.path === `/research/${slug}`)).toBe(true);
  await act(async () => button("Strategies")!.click());
  expect(window.location.pathname).toBe("/research/strategies"); expect(container.querySelector("h1")?.textContent).toBe("strategies");
  await act(async () => { window.history.replaceState({}, "", "/research/datasets"); window.dispatchEvent(new PopStateEvent("popstate")); });
  expect(container.querySelector("h1")?.textContent).toBe("datasets");
});
it("renders System routes and recovers read errors without substituting account truth", async () => {
  window.history.replaceState({}, "", "/system/settings");
  const fetcher = vi.fn(async () => { throw new Error("test service unavailable"); }); vi.stubGlobal("fetch", fetcher);
  await render(); expect(container.querySelector("h1")?.textContent).toBe("Settings"); expect(container.textContent).toContain("System read could not be loaded");
  expect(fetcher.mock.calls.length).toBe(1); expect(container.textContent).not.toContain("Portfolio Equity");
  await act(async () => button("Refresh")!.click()); expect(fetcher.mock.calls.length).toBe(2);
  await act(async () => container.querySelector<HTMLButtonElement>('[aria-label="Switch to dark theme"]')!.click());
  expect(document.documentElement.dataset.theme).toBe("dark"); expect(window.localStorage.getItem("indodax-theme")).toBe("dark");
});
