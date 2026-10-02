import { act } from "react";

const press = (el: Element) => {
  for (const type of ["pointerdown", "mousedown", "pointerup", "mouseup", "click"]) {
    const Event_ = type.startsWith("pointer") && typeof PointerEvent !== "undefined" ? PointerEvent : MouseEvent;
    el.dispatchEvent(new Event_(type, { bubbles: true, cancelable: true, button: 0 }));
  }
};

const tick = () => act(async () => new Promise((resolve) => setTimeout(resolve, 0)));

/** The popup mounts asynchronously and slower under load, so poll for the option instead of assuming one tick. */
async function openAndFind(trigger: Element, find: (scope: ParentNode) => Element | undefined, what: string): Promise<Element> {
  await act(async () => press(trigger));
  for (let attempt = 0; attempt < 100; attempt += 1) {
    await tick();
    const owned = trigger.getAttribute("aria-controls");
    const scope = (owned && document.getElementById(owned)) || document.body;
    const found = find(scope);
    if (found) return found;
  }
  throw new Error(`Select option not found: ${what}`);
}

/** Pick an option of a Kumo (Base UI) Select by its visible text, the way a user would. */
export async function chooseOption(trigger: Element, optionText: string): Promise<void> {
  const option = await openAndFind(
    trigger,
    (scope) => [...scope.querySelectorAll('[role="option"]')].find((el) => el.textContent?.trim() === optionText),
    optionText,
  );
  await act(async () => press(option));
  await tick();
}

/** Pick an option by the value SelectField stamps on it (for options whose text is long or generated). */
export async function chooseValue(trigger: Element, value: string): Promise<void> {
  const option = await openAndFind(
    trigger,
    (scope) =>
      [...scope.querySelectorAll("[data-option-value]")]
        .filter((el) => el.getAttribute("data-option-value") === value && el.closest('[role="option"]'))
        .at(-1)
        ?.closest('[role="option"]') ?? undefined,
    value,
  );
  await act(async () => press(option));
  await tick();
}
