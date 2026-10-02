// @vitest-environment jsdom
import { act } from "react";
import { createRoot, type Root } from "react-dom/client";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { ResearchReadPage } from "./ReadPages";

const list = (collection: string, items: Record<string, unknown>[]) =>
  JSON.stringify({
    status: items.length ? "AVAILABLE" : "EMPTY",
    data: { collection, items, next_cursor: null, total_count: items.length },
  });

let container: HTMLDivElement;
let root: Root;
let datasets: Record<string, unknown>[];
let pipelines: Record<string, unknown>[];
let experiments: Record<string, unknown>[];

beforeEach(() => {
  vi.stubGlobal("IS_REACT_ACT_ENVIRONMENT", true);
  container = document.createElement("div");
  document.body.append(container);
  root = createRoot(container);
  datasets = [];
  pipelines = [];
  experiments = [];
  vi.stubGlobal(
    "fetch",
    vi.fn(async (url: string) => {
      if (url.startsWith("/api/v1/research/datasets")) return new Response(list("datasets", datasets));
      if (url.startsWith("/api/v1/research/pipelines")) return new Response(list("pipelines", pipelines));
      if (url.startsWith("/api/v1/research/experiments")) return new Response(list("experiments", experiments));
      throw new Error(`unexpected ${url}`);
    }),
  );
  window.history.replaceState({}, "", "/research/experiments");
});
afterEach(async () => {
  await act(async () => root.unmount());
  container.remove();
  vi.unstubAllGlobals();
});

const render = async (collection: "experiments" | "datasets" = "experiments") => {
  await act(async () => root.render(<ResearchReadPage collection={collection} />));
  await act(async () => { await new Promise((resolve) => setTimeout(resolve, 40)); });
};
const text = () => container.textContent ?? "";

describe("First run guide (30)", () => {
  it("guides an empty workspace through dataset, pipeline, experiment", async () => {
    await render();
    expect(text()).toContain("Research workspace is empty");
    expect(text()).toContain("Begin with a verified historical dataset.");
    const steps = [...container.querySelectorAll<HTMLElement>("[data-step]")].map((el) => [el.dataset.step, el.dataset.state]);
    expect(steps).toEqual([["Dataset", "START HERE"], ["Pipeline", "WAITING"], ["Experiment", "WAITING"]]);
    expect(text()).toContain("No action here writes real venue orders.");
  });

  it("derives each step from what really exists", async () => {
    datasets = [{ id: "ds_1", status: "READY" }];
    await render();
    let steps = [...container.querySelectorAll<HTMLElement>("[data-step]")].map((el) => el.dataset.state);
    expect(steps).toEqual(["DONE", "START HERE", "WAITING"]);

    await act(async () => root.unmount());
    root = createRoot(container);
    pipelines = [{ id: "pipe_1", status: "PUBLISHED" }];
    await render();
    steps = [...container.querySelectorAll<HTMLElement>("[data-step]")].map((el) => el.dataset.state);
    expect(steps).toEqual(["DONE", "DONE", "START HERE"]);
  });

  it("opens the Dataset Lab from the first step", async () => {
    const pop = vi.fn();
    window.addEventListener("popstate", pop);
    await render();
    const open = [...container.querySelectorAll<HTMLButtonElement>("button")].find((b) => b.textContent === "Open Dataset Lab")!;
    await act(async () => open.click());
    expect(window.location.pathname).toBe("/research/datasets");
    expect(pop).toHaveBeenCalled();
    window.removeEventListener("popstate", pop);
  });

  it("is not shown once an experiment exists or on other collections", async () => {
    experiments = [{ id: "exp_1", experiment_id: "exp_1", name: "run", status: "VALIDATED" }];
    await render();
    expect(text()).not.toContain("Research workspace is empty");
    await act(async () => root.unmount());
    root = createRoot(container);
    experiments = [];
    await render("datasets");
    expect(text()).not.toContain("Research workspace is empty");
  });

  it("says the counts could not be read instead of guessing a step", async () => {
    (fetch as unknown as ReturnType<typeof vi.fn>).mockImplementation(async (url: string) => {
      if (url.startsWith("/api/v1/research/experiments")) return new Response(list("experiments", []));
      throw new Error("offline");
    });
    await render();
    expect(text()).toContain("Research workspace is empty");
    const states = [...container.querySelectorAll<HTMLElement>("[data-step]")].map((el) => el.dataset.state);
    expect(states).toEqual(["UNKNOWN", "UNKNOWN", "WAITING"]);
  });
});
