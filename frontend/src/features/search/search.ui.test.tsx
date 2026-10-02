// @vitest-environment jsdom
import { act } from "react";
import { createRoot, type Root } from "react-dom/client";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { CommandPalette } from "./CommandPalette";
import { GlobalSearchPage } from "./GlobalSearchPage";

const fixtures = import.meta.glob("../../api/__fixtures__/production/*.json", {
  eager: true,
  import: "default",
}) as Record<string, any>;
const fx = (name: string) => structuredClone(fixtures[`../../api/__fixtures__/production/${name}.json`]);

let container: HTMLDivElement;
let root: Root;

beforeEach(() => {
  vi.stubGlobal("IS_REACT_ACT_ENVIRONMENT", true);
  container = document.createElement("div");
  document.body.append(container);
  root = createRoot(container);
});
afterEach(async () => {
  await act(async () => root.unmount());
  container.remove();
  vi.unstubAllGlobals();
});

const text = () => document.body.textContent ?? "";
const input = () => document.body.querySelector<HTMLInputElement>("input")!;
const setValue = async (el: HTMLInputElement, value: string) =>
  act(async () => {
    const view = el.ownerDocument.defaultView!;
    Object.getOwnPropertyDescriptor(view.HTMLInputElement.prototype, "value")!.set!.call(el, value);
    el.dispatchEvent(new view.Event("input", { bubbles: true }));
  });
const press = async (key: string, el: Element = input()) =>
  act(async () => {
    el.dispatchEvent(new KeyboardEvent("keydown", { key, bubbles: true }));
  });
const options = () => [...document.body.querySelectorAll<HTMLElement>('[role="option"]')];

describe("CommandPalette", () => {
  const renderPalette = async (props: Partial<React.ComponentProps<typeof CommandPalette>> = {}) => {
    const onClose = vi.fn();
    const onNavigate = vi.fn();
    await act(async () =>
      root.render(<CommandPalette open onClose={onClose} onNavigate={onNavigate} {...props} />),
    );
    return { onClose, onNavigate };
  };

  it("renders nothing while closed", async () => {
    await act(async () => root.render(<CommandPalette open={false} onClose={() => {}} onNavigate={() => {}} />));
    expect(document.body.querySelector('[role="dialog"]')).toBeNull();
  });

  it("opens focused with the design's placeholder, the default shortcuts and its footer", async () => {
    await renderPalette();
    const dialog = document.body.querySelector('[role="dialog"]')!;
    expect(dialog.getAttribute("aria-label")).toBe("Command palette");
    expect(input().placeholder).toBe(
      "Search orders, agents, candidates, releases, incidents, experiments, datasets",
    );
    expect(document.activeElement).toBe(input());
    expect(options().map((o) => o.textContent)).toEqual([
      "System Overview",
      "Orders",
      "Positions",
      "Portfolio",
      "Risk",
      "Reconciliation",
    ]);
    expect(text()).toContain("Up/Down move · Enter open · Esc close");
    expect(text()).toContain("Navigation and lookup only. Guarded actions are not available from the palette.");
  });

  it("filters every route by label and never offers a guarded action", async () => {
    await renderPalette();
    await setValue(input(), "fills");
    expect(options().map((o) => o.textContent)).toContain("Fills");
    await setValue(input(), "kill");
    const actions = options().filter(
      (o) => !o.textContent?.startsWith("Search ") && /kill|pause|resume|drain|halt/i.test(o.textContent ?? ""),
    );
    expect(actions).toEqual([]);
    expect(document.body.querySelector("button")).toBeNull();
  });

  it("offers one lookup per entity kind once a query is typed", async () => {
    await renderPalette();
    await setValue(input(), "ORD-194");
    const lookups = options().map((o) => o.textContent).filter((t) => t?.startsWith("Search "));
    expect(lookups).toEqual([
      "Search orders for “ORD-194”",
      "Search agents for “ORD-194”",
      "Search candidates for “ORD-194”",
      "Search releases for “ORD-194”",
      "Search incidents for “ORD-194”",
      "Search experiments for “ORD-194”",
      "Search datasets for “ORD-194”",
    ]);
  });

  it("moves with the arrow keys and opens with Enter", async () => {
    const { onNavigate, onClose } = await renderPalette();
    await press("ArrowDown");
    expect(options()[1].getAttribute("aria-selected")).toBe("true");
    await press("Enter");
    expect(onNavigate).toHaveBeenCalledWith("/production/orders");
    expect(onClose).toHaveBeenCalled();
  });

  it("opens the search page with the typed query and kind", async () => {
    const { onNavigate } = await renderPalette();
    await setValue(input(), "cand-btc");
    const candidates = options().find((o) => o.textContent === "Search candidates for “cand-btc”")!;
    await act(async () => candidates.click());
    expect(onNavigate).toHaveBeenCalledWith("/search?q=cand-btc&kind=candidates");
  });

  it("closes on Escape and says when nothing matches", async () => {
    const { onClose } = await renderPalette();
    await setValue(input(), "zzzz-no-such-page");
    expect(options().filter((o) => !o.textContent?.startsWith("Search "))).toEqual([]);
    expect(text()).toContain("No page matches");
    await press("Escape");
    expect(onClose).toHaveBeenCalled();
  });
});

describe("GlobalSearchPage", () => {
  const research = (collection: string, items: Record<string, unknown>[]) => ({
    status: "AVAILABLE",
    data: { collection, items, next_cursor: null, total_count: items.length },
  });
  const install = () => {
    const routes: Record<string, unknown> = {
      "/api/v1/production/orders/page?offset=0&limit=200": fx("orders-page"),
      "/api/v1/production/release": fx("release"),
      "/api/v1/research/candidates?limit=50": research("candidates", [
        { id: "ord-candidate", name: "Order flow candidate", status: "RUNNING" },
      ]),
      "/api/v1/research/agents?limit=50": research("agents", []),
      "/api/v1/research/experiments?limit=50": research("experiments", []),
      "/api/v1/research/datasets?limit=50": research("datasets", []),
    };
    vi.stubGlobal(
      "fetch",
      vi.fn(async (url: string) => new Response(JSON.stringify(routes[url]))),
    );
  };
  const renderPage = async (query: string, kind: string | null = null) => {
    install();
    const onNavigate = vi.fn();
    await act(async () =>
      root.render(<GlobalSearchPage query={query} kind={kind} onNavigate={onNavigate} />),
    );
    await act(async () => {
      await new Promise((resolve) => setTimeout(resolve, 50));
    });
    return { onNavigate };
  };

  it("groups results by entity type, labels each hit and states the read scope", async () => {
    await renderPage("ord-0000");
    expect(text()).toContain("Orders");
    expect(text()).toContain("ORDER");
    expect(text()).toContain("ord-00001");
    expect(text()).toContain("ord-00002");
    expect(text()).toContain("Results are limited to this operator's read scope.");
    expect(text()).toContain("Entities outside it are neither listed nor counted.");
  });

  it("explains an unavailable source instead of showing zero", async () => {
    await renderPage("ord-0000");
    expect(text()).toContain("No incident source is configured on this console.");
    expect(text()).not.toMatch(/Incidents\s*0\b/);
  });

  it("asks for a longer query instead of calling the API", async () => {
    install();
    await act(async () => root.render(<GlobalSearchPage query="o" kind={null} onNavigate={() => {}} />));
    expect(text()).toContain("Type at least 2 characters");
    expect((fetch as unknown as ReturnType<typeof vi.fn>).mock.calls).toHaveLength(0);
  });

  it("opens a hit and lets the operator refine the query", async () => {
    const { onNavigate } = await renderPage("ord-0000");
    const hit = [...document.body.querySelectorAll<HTMLElement>("[data-hit]")].find((el) =>
      el.textContent?.includes("ord-00001"),
    )!;
    await act(async () => hit.click());
    expect(onNavigate).toHaveBeenCalledWith("/production/orders?order=ord-00001");

    await setValue(input(), "cand");
    await act(async () => {
      input().form!.dispatchEvent(new Event("submit", { bubbles: true, cancelable: true }));
    });
    expect(onNavigate).toHaveBeenCalledWith("/search?q=cand");
  });

  it("shows only the chosen kind when one is requested", async () => {
    await renderPage("ord", "orders");
    expect(text()).toContain("ord-00001");
    expect(text()).not.toContain("Candidates");
  });
});
