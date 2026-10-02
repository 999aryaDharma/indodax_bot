// @vitest-environment jsdom
import { act } from "react";
import { createRoot, type Root } from "react-dom/client";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import { App } from "./App";

let container: HTMLDivElement, root: Root;
beforeEach(() => {
  vi.stubGlobal("IS_REACT_ACT_ENVIRONMENT", true);
  window.history.replaceState({}, "", "/research/workbench?editor=manifest");
  container = document.createElement("div"); document.body.append(container);
  root = createRoot(container);
});
afterEach(async () => {
  await act(async () => root.unmount()); container.remove();
  vi.unstubAllGlobals(); window.localStorage.clear();
});
const button = (name: string) => [...container.querySelectorAll<HTMLButtonElement>("button")].find(element => element.textContent?.trim() === name)!;
const emptySources = () => {
  const fetcher = vi.fn(async (url: string) => new Response(JSON.stringify({ status: "EMPTY", data: {
    collection: url.split("/").at(-1)!.split("?")[0], items: [], next_cursor: null, total_count: 0,
  } })));
  vi.stubGlobal("fetch", fetcher); return fetcher;
};
it("mounts the actual Workbench editor on deep links without Production requests or fabricated sources", async () => {
  const fetcher = emptySources(); await act(async () => root.render(<App />));
  expect(container.querySelector("h1")?.textContent).toBe("Workbench");
  expect(container.textContent).toContain("Isolated pipeline editing · WITA");
  expect(container.querySelector(".operator-avatar")?.textContent).toBe("LAB");
  expect(fetcher.mock.calls.every(([url]) => url.startsWith("/api/v1/research/"))).toBe(true);
  expect(fetcher.mock.calls.map(([url]) => url.split("/").at(-1)!.split("?")[0]).sort()).toEqual(["datasets", "models", "pipelines", "strategies"]);
  expect(container.textContent).toContain("No datasets records.");
  expect(container.textContent).toContain("Publication does not grant runtime or Production qualification.");
  await act(async () => button("New manifest").click());
  expect(container.querySelector<HTMLInputElement>('input[aria-label="pipeline_id"]')?.value).toBe("");
  expect(button("Save draft").disabled).toBe(true);
});
it("keeps Pipelines as its own read page and unmounts editor state across workspace navigation", async () => {
  emptySources(); await act(async () => root.render(<App />));
  await act(async () => button("New manifest").click());
  await act(async () => button("Pipelines").click());
  expect(window.location.pathname).toBe("/research/pipelines");
  expect(container.querySelector("h1")?.textContent).toBe("Pipelines");
  expect(container.querySelector('input[aria-label="pipeline_id"]')).toBeNull();
  await act(async () => { window.history.replaceState({}, "", "/research/workbench?editor=manifest"); window.dispatchEvent(new PopStateEvent("popstate")); });
  expect(container.querySelector("h1")?.textContent).toBe("Workbench");
  expect(container.querySelector('input[aria-label="pipeline_id"]')).toBeNull();
  await act(async () => container.querySelector<HTMLButtonElement>('[aria-label="Switch to dark theme"]')!.click());
  expect(document.documentElement.dataset.theme).toBe("dark");
});
