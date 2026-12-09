// @vitest-environment jsdom
import { act } from "react";
import { createRoot, type Root } from "react-dom/client";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { GridTable } from "./primitives";

let container: HTMLDivElement, root: Root;
beforeEach(() => {
  vi.stubGlobal("IS_REACT_ACT_ENVIRONMENT", true);
  container = document.createElement("div"); document.body.append(container); root = createRoot(container);
});
afterEach(async () => { await act(async () => root.unmount()); container.remove(); vi.unstubAllGlobals(); });

const rows = (n: number) => Array.from({ length: n }, (_, i) => ({ pair: `coin${i + 1}_idr` }));
const table = (n: number, pageSize?: number) =>
  <GridTable columns={[{ label: "Pair", cell: (r: { pair: string }) => r.pair }]} rows={rows(n)} rowKey={(r) => r.pair} empty="none" pageSize={pageSize} />;
const bodyRows = () => container.querySelectorAll("tbody tr").length;

describe("GridTable paging", () => {
  it("shows one page of a long list and moves to the next", async () => {
    await act(async () => root.render(table(20, 8)));
    expect(bodyRows()).toBe(8);
    expect(container.textContent).toContain("1–8 of 20");
    const next = [...container.querySelectorAll<HTMLButtonElement>("button")].find((b) => /next/i.test(b.getAttribute("aria-label") ?? b.textContent ?? ""));
    await act(async () => next!.click());
    expect(container.textContent).toContain("9–16 of 20");
    expect(container.textContent).toContain("coin9_idr");
  });

  it("adds no pager when everything fits, and keeps a shrunk list on a real page", async () => {
    await act(async () => root.render(table(5, 8)));
    expect(bodyRows()).toBe(5);
    expect(container.textContent).not.toContain("of 5");
    await act(async () => root.render(table(20, 8)));
    const last = [...container.querySelectorAll<HTMLButtonElement>("button")].find((b) => /last/i.test(b.getAttribute("aria-label") ?? ""));
    if (last) await act(async () => last.click());
    await act(async () => root.render(table(3, 8)));
    expect(bodyRows()).toBe(3);
  });

  it("sorts numbers as numbers when a sortable header is clicked, and puts missing values last", async () => {
    type R = { id: string; pnl: string | null };
    const data: R[] = [{ id: "a", pnl: "9" }, { id: "b", pnl: null }, { id: "c", pnl: "10" }, { id: "d", pnl: "-2" }];
    await act(async () => root.render(
      <GridTable columns={[{ label: "Id", cell: (r: R) => r.id }, { label: "PnL", cell: (r: R) => r.pnl ?? "—", sort: (r: R) => r.pnl }]} rows={data} rowKey={(r) => r.id} empty="none" />,
    ));
    const order = () => [...container.querySelectorAll("tbody tr")].map((tr) => tr.firstElementChild?.textContent);
    expect(container.querySelectorAll("button.sort-head")).toHaveLength(1); // only the column with a sort key
    await act(async () => container.querySelector<HTMLButtonElement>("button.sort-head")!.click());
    expect(order()).toEqual(["d", "a", "c", "b"]);
    await act(async () => container.querySelector<HTMLButtonElement>("button.sort-head")!.click());
    expect(order()).toEqual(["c", "a", "d", "b"]);
  });
});
