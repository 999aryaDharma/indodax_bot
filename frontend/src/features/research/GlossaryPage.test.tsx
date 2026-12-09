// @vitest-environment jsdom
import { act } from "react";
import { createRoot, type Root } from "react-dom/client";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import { GLOSSARY, GLOSSARY_CATEGORIES } from "./glossary";
import { GlossaryPage } from "./GlossaryPage";

let container: HTMLDivElement, root: Root;
beforeEach(() => { vi.stubGlobal("IS_REACT_ACT_ENVIRONMENT", true); container = document.createElement("div"); document.body.append(container); root = createRoot(container); });
afterEach(async () => { await act(async () => root.unmount()); container.remove(); vi.unstubAllGlobals(); });

it("has one entry per term and fills every category", () => {
  expect(new Set(GLOSSARY.map((e) => e.term.toLowerCase())).size).toBe(GLOSSARY.length);
  for (const category of GLOSSARY_CATEGORIES) expect(GLOSSARY.some((e) => e.category === category.id), category.id).toBe(true);
});

it("finds a term by its name, an alias or its explanation, and narrows by category", async () => {
  await act(async () => root.render(<GlossaryPage />));
  expect(container.querySelectorAll(".gl-entry")).toHaveLength(GLOSSARY.length);

  const input = container.querySelector<HTMLInputElement>('input[aria-label="Cari istilah"]')!;
  const type = async (value: string) => {
    const setter = Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, "value")!.set!;
    await act(async () => { setter.call(input, value); input.dispatchEvent(new Event("input", { bubbles: true })); });
  };
  await type("MANUAL_APPROVAL");  // an alias of "Mode trading"
  expect([...container.querySelectorAll(".gl-entry dt a")].map((a) => a.textContent)).toContain("Mode trading");
  await type("tidak ada kata seperti ini");
  expect(container.textContent).toContain("Tidak ada istilah yang cocok");

  await type("");
  const button = [...container.querySelectorAll(".gl-cats button")].find((b) => b.textContent?.startsWith("Kode strategi"))!;
  await act(async () => (button as HTMLButtonElement).click());
  const shown = container.querySelectorAll(".gl-entry");
  expect(shown).toHaveLength(GLOSSARY.filter((e) => e.category === "strategi").length);
  expect(container.textContent).toContain("Mean reversion");
});
