import { routes } from "./context";

/** Presentation preferences only: they change what is rendered, never what is stored or sent. */
export type Preferences = {
  density: "comfortable" | "compact";
  reduceMotion: boolean;
  collapseSidebar: boolean;
  landingPath: string;
  defaultScope: "all" | "btc_idr" | "eth_idr";
};

export const PREFERENCES_KEY = "indodax-console-prefs";
export const DEFAULT_PREFERENCES: Preferences = {
  density: "comfortable",
  reduceMotion: false,
  collapseSidebar: false,
  landingPath: "/production/overview",
  defaultScope: "all",
};

const SCOPES = ["all", "btc_idr", "eth_idr"] as const;
const isRecord = (value: unknown): value is Record<string, unknown> =>
  typeof value === "object" && value !== null && !Array.isArray(value);

/** Only a known in-app route may be a landing page (never an arbitrary URL, never Search). */
export const isLandingPath = (value: unknown): value is string =>
  typeof value === "string" && routes.some((route) => route.path === value && route.path !== "/search");

export function loadPreferences(storage?: Storage): Preferences {
  let raw: string | null = null;
  try {
    raw = (storage ?? window.localStorage).getItem(PREFERENCES_KEY);
  } catch {
    return { ...DEFAULT_PREFERENCES };
  }
  if (raw === null) return { ...DEFAULT_PREFERENCES };
  let parsed: unknown;
  try {
    parsed = JSON.parse(raw);
  } catch {
    return { ...DEFAULT_PREFERENCES };
  }
  if (!isRecord(parsed)) return { ...DEFAULT_PREFERENCES };
  return {
    density: parsed.density === "compact" ? "compact" : "comfortable",
    reduceMotion: parsed.reduceMotion === true,
    collapseSidebar: parsed.collapseSidebar === true,
    landingPath: isLandingPath(parsed.landingPath) ? parsed.landingPath : DEFAULT_PREFERENCES.landingPath,
    defaultScope: SCOPES.find((scope) => scope === parsed.defaultScope) ?? DEFAULT_PREFERENCES.defaultScope,
  };
}

/** Returns false when the browser refuses storage so the UI can say so. */
export function savePreferences(preferences: Preferences, storage?: Storage): boolean {
  try {
    (storage ?? window.localStorage).setItem(PREFERENCES_KEY, JSON.stringify(preferences));
    return true;
  } catch {
    return false;
  }
}

export function applyPreferences(
  preferences: Preferences,
  root: HTMLElement = document.documentElement,
): void {
  root.dataset.density = preferences.density;
  root.dataset.reduceMotion = String(preferences.reduceMotion);
}
