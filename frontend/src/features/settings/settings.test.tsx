// @vitest-environment jsdom
import { act } from "react";
import { createRoot, type Root } from "react-dom/client";
import { afterEach, beforeEach, describe, expect, it, vi, type Mock } from "vitest";
import {
  DEFAULT_PREFERENCES,
  PREFERENCES_KEY,
  applyPreferences,
  loadPreferences,
  savePreferences,
  type Preferences,
} from "../../app/preferences";
import { SettingsPage } from "./SettingsPage";

const fixtures = import.meta.glob("../../api/__fixtures__/production/*.json", {
  eager: true,
  import: "default",
}) as Record<string, any>;
const fx = (name: string) => structuredClone(fixtures[`../../api/__fixtures__/production/${name}.json`]);

describe("console preferences", () => {
  it("falls back to the defaults for missing, corrupt or hostile storage", () => {
    expect(loadPreferences({ getItem: () => null } as unknown as Storage)).toEqual(DEFAULT_PREFERENCES);
    expect(loadPreferences({ getItem: () => "{not json" } as unknown as Storage)).toEqual(DEFAULT_PREFERENCES);
    expect(loadPreferences({ getItem: () => { throw new Error("blocked"); } } as unknown as Storage)).toEqual(DEFAULT_PREFERENCES);
  });

  it("keeps valid fields and replaces invalid ones individually", () => {
    const stored = JSON.stringify({
      density: "compact",
      reduceMotion: "yes",
      collapseSidebar: true,
      landingPath: "https://evil.example/",
      defaultScope: "btc_idr",
    });
    expect(loadPreferences({ getItem: () => stored } as unknown as Storage)).toEqual({
      ...DEFAULT_PREFERENCES,
      density: "compact",
      collapseSidebar: true,
      defaultScope: "btc_idr",
    });
  });

  it("only accepts a known in-app route as the landing page", () => {
    const ok = JSON.stringify({ landingPath: "/research/experiments" });
    expect(loadPreferences({ getItem: () => ok } as unknown as Storage).landingPath).toBe("/research/experiments");
    for (const bad of ["/search", "//evil.example", "/nope", "javascript:alert(1)"]) {
      const raw = JSON.stringify({ landingPath: bad });
      expect(loadPreferences({ getItem: () => raw } as unknown as Storage).landingPath).toBe(DEFAULT_PREFERENCES.landingPath);
    }
  });

  it("reports when preferences cannot be saved instead of pretending", () => {
    const memory = new Map<string, string>();
    const working = { setItem: (k: string, v: string) => memory.set(k, v) } as unknown as Storage;
    expect(savePreferences({ ...DEFAULT_PREFERENCES, density: "compact" }, working)).toBe(true);
    expect(JSON.parse(memory.get(PREFERENCES_KEY)!)).toMatchObject({ density: "compact" });
    const blocked = { setItem: () => { throw new Error("quota"); } } as unknown as Storage;
    expect(savePreferences(DEFAULT_PREFERENCES, blocked)).toBe(false);
  });

  it("applies density and motion to the document root", () => {
    const root = document.createElement("div");
    applyPreferences({ ...DEFAULT_PREFERENCES, density: "compact", reduceMotion: true }, root);
    expect(root.dataset.density).toBe("compact");
    expect(root.dataset.reduceMotion).toBe("true");
    applyPreferences(DEFAULT_PREFERENCES, root);
    expect(root.dataset.density).toBe("comfortable");
    expect(root.dataset.reduceMotion).toBe("false");
  });
});

describe("SettingsPage", () => {
  let container: HTMLDivElement;
  let root: Root;
  let fetcher: ReturnType<typeof vi.fn>;
  let onSection: Mock<(section: string) => void>;
  let onPrefs: Mock<(next: Preferences) => void>;
  let onNavigate: Mock<(path: string) => void>;

  beforeEach(() => {
    vi.stubGlobal("IS_REACT_ACT_ENVIRONMENT", true);
    container = document.createElement("div");
    document.body.append(container);
    root = createRoot(container);
    fetcher = vi.fn(async (_url: string) => new Response(JSON.stringify(fx("session"))));
    vi.stubGlobal("fetch", fetcher);
    onSection = vi.fn<(section: string) => void>();
    onPrefs = vi.fn<(next: Preferences) => void>();
    onNavigate = vi.fn<(path: string) => void>();
  });
  afterEach(async () => {
    await act(async () => root.unmount());
    container.remove();
    vi.unstubAllGlobals();
  });

  const render = async (section: string | null, prefs: Preferences = DEFAULT_PREFERENCES, saved = true) => {
    await act(async () =>
      root.render(
        <SettingsPage section={section} onSectionChange={onSection} preferences={prefs} onPreferencesChange={onPrefs} saved={saved} onNavigate={onNavigate} />,
      ),
    );
    await act(async () => { await new Promise((resolve) => setTimeout(resolve, 20)); });
  };
  const text = () => container.textContent ?? "";
  const tab = (name: string) => [...container.querySelectorAll<HTMLElement>('[role="tab"]')].find((t) => t.textContent === name)!;

  it("offers the five sections of the design plus the platform source, marking the active one", async () => {
    await render("console");
    expect([...container.querySelectorAll('[role="tab"]')].map((t) => t.textContent)).toEqual([
      "Operator profile",
      "Notifications",
      "Console",
      "API access",
      "Security",
      "Platform",
    ]);
    expect(tab("Console").getAttribute("aria-selected")).toBe("true");
    await act(async () => tab("Security").click());
    expect(onSection).toHaveBeenCalledWith("security");
  });

  it("opens on the console section by default", async () => {
    await render(null);
    expect(tab("Console").getAttribute("aria-selected")).toBe("true");
  });

  it("changes real console preferences and says they stay in this browser", async () => {
    await render("console");
    expect(text()).toContain("Presentation preferences for this console");
    expect(text()).toContain("Asia/Makassar");
    expect(text()).toContain("stored in this browser only");

    const compact = [...container.querySelectorAll<HTMLElement>('[role="radio"]')].find((el) => (el.parentElement?.textContent ?? "").includes("Compact"))!;
    await act(async () => compact.click());
    expect(onPrefs).toHaveBeenLastCalledWith({ ...DEFAULT_PREFERENCES, density: "compact" });

    await act(async () => container.querySelector<HTMLElement>('[aria-label="Reduce motion"]')!.click());
    expect(onPrefs).toHaveBeenLastCalledWith({ ...DEFAULT_PREFERENCES, reduceMotion: true });

    await act(async () => container.querySelector<HTMLElement>('[aria-label="Collapse sidebar on load"]')!.click());
    expect(onPrefs).toHaveBeenLastCalledWith({ ...DEFAULT_PREFERENCES, collapseSidebar: true });
  });

  it("warns when the browser refuses to store preferences", async () => {
    await render("console", DEFAULT_PREFERENCES, false);
    expect(text()).toContain("could not be saved in this browser");
  });

  it("shows the identity the backend resolved and marks everything else unavailable", async () => {
    await render("operator-profile");
    expect(fetcher.mock.calls[0][0]).toBe("/api/v1/production/session");
    for (const value of ["operator-1", "operator", "production.control", "production.read"]) {
      expect(text()).toContain(value);
    }
    for (const label of ["Operator ID", "Last sign-in", "Session assurance", "Display name", "Language", "Alert email"]) {
      expect(text()).toContain(label);
    }
    expect((text().match(/UNAVAILABLE/g) ?? []).length).toBeGreaterThanOrEqual(6);
    expect(text()).toContain("cannot change them");
  });

  it("reports an unreachable identity source without inventing a user", async () => {
    fetcher.mockRejectedValueOnce(new Error("offline"));
    await render("operator-profile");
    expect(text()).toContain("Identity could not be read");
    expect(text()).not.toContain("operator-1");
  });

  const systemEnvelope = (items: object[], status = "AVAILABLE") => {
    const asOf = new Date().toISOString();
    const available = status === "AVAILABLE";
    return {
      request_id: "r1", as_of: asOf, source_revision: "rev", status: available ? "AVAILABLE" : "UNAVAILABLE",
      provenance: { source: "local.system-api", revision: "rev" },
      data: {
        page: "notifications", process: null,
        sources: [{
          evidence: { status, source: "local.notifications", source_revision: available ? "1" : null,
            as_of: available ? asOf : null, source_updated_at: available ? asOf : null,
            freshness: available ? "FRESH" : "UNKNOWN", reason: available ? null : "SOURCE_UNCONFIGURED" },
          items, next_cursor: null,
        }],
      },
    };
  };

  it("says no notification service exists when the System API has no source", async () => {
    fetcher.mockImplementation(async () => new Response(JSON.stringify(systemEnvelope([], "UNAVAILABLE"))));
    await render("notifications");
    expect(text()).toContain("No notification service is configured on this console.");
    for (const channel of ["Telegram", "Email", "In-app console"]) expect(text()).toContain(channel);
    expect(text()).toContain("NOT OFFERED · incident escalation goes to Telegram instead");
    expect(text()).toContain("no escalation policy source");
    expect(text()).not.toMatch(/verified|@indodax_ops|escalat\w+ after \d/i);
  });

  it("shows the approvals Telegram channel from the System API source and nothing invented beside it", async () => {
    const item = { id: "approvals_telegram", label: "Telegram approvals", text: "CONFIGURED", detail: "bot token set: yes · authorized chats: 2" };
    const policy = { id: "incident_escalation", label: "Incident escalation (Telegram)", text: "ENABLED", detail: "from CRITICAL: sent once, re-sent every 10 min" };
    fetcher.mockImplementation(async () => new Response(JSON.stringify(systemEnvelope([item, policy]))));
    await render("notifications");
    expect(text()).toContain("CONFIGURED · bot token set: yes · authorized chats: 2");
    expect(text()).toContain("ENABLED · from CRITICAL: sent once, re-sent every 10 min");
    expect(text()).not.toContain("No notification service is configured");
    expect(text()).not.toContain("no escalation policy source");
  });

  it("states the access policy as properties of the API, never lists keys, and cannot reveal one", async () => {
    await render("api-access");
    expect(text()).toContain("Key issuance and rotation are not provided by this console.");
    expect(text()).toContain("no order-submission route");
    expect(text()).toContain("no withdrawal route");
    expect(text()).not.toMatch(/pk_live|pk_test|ACTIVE\b/);
    expect(container.querySelector("button")?.textContent).not.toMatch(/rotate|revoke|reveal/i);
  });

  it("points guarded authority to the surface that owns it", async () => {
    await render("security");
    expect(text()).toContain("Governed elsewhere");
    await act(async () => [...container.querySelectorAll<HTMLButtonElement>("button")].find((b) => b.textContent === "Risk Monitor")!.click());
    expect(onNavigate).toHaveBeenCalledWith("/production/risk");
    await act(async () => [...container.querySelectorAll<HTMLButtonElement>("button")].find((b) => b.textContent === "Research governance")!.click());
    expect(onNavigate).toHaveBeenLastCalledWith("/research/promotions");
    expect(text()).toContain("UNAVAILABLE");
  });
});
