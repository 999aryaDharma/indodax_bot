// @vitest-environment jsdom
// Opt-in smoke test against a RUNNING local stack (see docs/implementation/LOCAL-RUN.md):
//   python scripts/dev_stack.py --production demo      (in another terminal)
//   LIVE_STACK_URL=http://127.0.0.1:5177 npm test -- live-smoke
// Skipped everywhere else, so CI and offline runs are unaffected.
import { act } from "react";
import { createRoot, type Root } from "react-dom/client";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { App } from "./App";
import { routes } from "./context";

const base = process.env.LIVE_STACK_URL?.replace(/\/$/, "");
const FAILURE = /could not|failed|malformed|unreachable|denied|unexpected|invalid_response|not found/i;

let container: HTMLDivElement;
let root: Root;

beforeEach(() => {
  vi.stubGlobal("IS_REACT_ACT_ENVIRONMENT", true);
  const realFetch = globalThis.fetch;
  vi.stubGlobal("fetch", (input: RequestInfo | URL, init?: RequestInit) =>
    realFetch(typeof input === "string" && input.startsWith("/") ? `${base}${input}` : input, init),
  );
  container = document.createElement("div");
  document.body.append(container);
  root = createRoot(container);
});
afterEach(async () => {
  await act(async () => root.unmount());
  container.remove();
  vi.unstubAllGlobals();
  window.localStorage.clear();
});

const settle = async () => {
  for (let attempt = 0; attempt < 60; attempt += 1) {
    await act(async () => {
      await new Promise((resolve) => setTimeout(resolve, 250));
    });
    const text = container.textContent ?? "";
    if (container.querySelector("h1") && !/Loading/i.test(text)) return;
  }
};

describe.skipIf(!base)("live local stack renders every route without errors", () => {
  for (const route of routes) {
    it(`${route.context} · ${route.label} (${route.path})`, async () => {
      window.history.replaceState({}, "", route.path);
      await act(async () => root.render(<App />));
      await settle();

      const text = container.textContent ?? "";
      expect(container.querySelector("h1"), "page heading").not.toBeNull();
      const failure = text.match(FAILURE);
      expect(failure, `error text on ${route.path}: ${failure?.[0]}`).toBeNull();
    }, 30_000);
  }
});
