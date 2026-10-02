import { act } from "react";

const press = (el: Element) => {
  for (const type of ["pointerdown", "mousedown", "pointerup", "mouseup", "click"]) {
    const Event_ = type.startsWith("pointer") && typeof PointerEvent !== "undefined" ? PointerEvent : MouseEvent;
    el.dispatchEvent(new Event_(type, { bubbles: true, cancelable: true, button: 0 }));
  }
};

/** Pick an option of a Kumo (Base UI) Select by its visible text, the way a user would. */
export async function chooseOption(trigger: Element, optionText: string): Promise<void> {
  await act(async () => press(trigger));
  await act(async () => new Promise((resolve) => setTimeout(resolve, 0)));
  const option = [...document.body.querySelectorAll('[role="option"]')].find((el) => el.textContent?.trim() === optionText);
  if (!option) throw new Error(`Select option not found: ${optionText}`);
  await act(async () => press(option));
  await act(async () => new Promise((resolve) => setTimeout(resolve, 0)));
}

/** Pick an option by the value SelectField stamps on it (for options whose text is long or generated). */
export async function chooseValue(trigger: Element, value: string): Promise<void> {
  await act(async () => press(trigger));
  await act(async () => new Promise((resolve) => setTimeout(resolve, 0)));
  const owned = trigger.getAttribute("aria-controls");
  const scope = (owned && document.getElementById(owned)) || document.body;
  const marker = [...scope.querySelectorAll("[data-option-value]")].filter((el) => el.getAttribute("data-option-value") === value && el.closest('[role="option"]')).at(-1);
  if (!marker) throw new Error(`Select value not found: ${value}`);
  await act(async () => press(marker.closest('[role="option"]')!));
  await act(async () => new Promise((resolve) => setTimeout(resolve, 0)));
}
