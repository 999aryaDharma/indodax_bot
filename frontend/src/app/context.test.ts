import { describe, expect, it } from "vitest";
import { canReadProduction, capabilityState, entryPathFor, environmentForRoute, mobileRoutes, navigationFor, routeForLabel, routeForPath, routes } from "./context";

describe("environment route boundary", () => {
  it("keeps Research routes separate from Production read models", () => {
    const research = routeForPath("/research/workbench");
    expect(research.context).toBe("Research Workbench");
    expect(research.group).toBe("Research");
    expect(canReadProduction(research)).toBe(false);
    expect(canReadProduction(routeForPath("/production/overview"))).toBe(true);
  });

  it("maps navigation labels to explicit route namespaces", () => {
    expect(routeForLabel("Portfolio").path).toBe("/production/portfolio");
    expect(routeForPath("/production/releases").context).toBe("Production Main");
    expect(routeForPath("/production/audit").path).toBe("/production/audit");
    expect(canReadProduction(routeForPath("/production/audit"))).toBe(true);
    expect(routeForLabel("Tournament").path).toBe("/research/tournament");
    expect(routeForPath("/not-a-route").path).toBe("/production/overview");
  });

  it("fails closed when the backend denies read capability", () => {
    expect(capabilityState("CAPABILITY_REQUIRED")).toBe("denied");
    expect(capabilityState("IDENTITY_REQUIRED")).toBe("denied");
    expect(capabilityState("PRODUCTION_READ_FORBIDDEN")).toBe("denied");
    expect(capabilityState(null)).toBe("allowed");
  });

  it("keeps every context route reachable in smartphone navigation", () => {
    expect(mobileRoutes("Production Main").map((route) => route.path)).toEqual([
      "/production/overview", "/production/operations", "/production/candidate-exit", "/production/live", "/production/agents", "/production/approvals", "/production/portfolio",
      "/production/positions", "/production/orders", "/production/fills", "/production/risk",
      "/production/reconciliation", "/production/indodax", "/production/releases", "/production/audit",
      "/production/incidents", "/production/readiness",
    ]);
    expect(mobileRoutes("Research Workbench")).toHaveLength(15);
    expect(mobileRoutes("System")).toHaveLength(6);
  });

  it("exposes Fills as a Production read route directly after Orders", () => {
    expect(routeForLabel("Fills")).toMatchObject({ path: "/production/fills", context: "Production Main", group: "Production" });
    const labels = routes.filter((route) => route.context === "Production Main").map((route) => route.label);
    expect(labels.indexOf("Fills")).toBe(labels.indexOf("Orders") + 1);
    expect(canReadProduction(routeForPath("/production/fills"))).toBe(true);
  });
});

describe("environment toggle", () => {
  const labelsOf = (env: "Production Main" | "Research Workbench") => navigationFor(env).flatMap((group) => group.labels);

  it("never lists Research pages in the Production sidebar, nor Production pages in Research", () => {
    const main = labelsOf("Production Main");
    const research = labelsOf("Research Workbench");
    expect(main).toContain("Orders");
    expect(main).not.toContain("Tournament");
    expect(main).not.toContain("Workbench");
    expect(research).toContain("Tournament");
    expect(research).not.toContain("Orders");
    expect(research).not.toContain("Fills");
  });

  it("keeps the System console in Production Main only; Research has its own menu", () => {
    expect(labelsOf("Production Main")).toEqual(expect.arrayContaining(["Infrastructure", "Settings"]));
    expect(labelsOf("Research Workbench")).not.toContain("Settings");
    expect(navigationFor("Research Workbench").every((group) => group.collapsible === false)).toBe(true);
  });

  it("lists every route exactly once across the two environments", () => {
    const all = [...labelsOf("Production Main"), ...labelsOf("Research Workbench")];
    const shared = routes.filter((r) => r.context === "System").map((r) => r.label);
    const uniqueWithoutSystem = all.filter((label) => !shared.includes(label));
    expect(new Set(uniqueWithoutSystem).size).toBe(uniqueWithoutSystem.length);
    const missing = routes.filter((r) => r.path !== "/search" && !all.includes(r.label));
    expect(missing).toEqual([]);
  });

  it("derives the environment from the route and keeps the previous one on System pages", () => {
    expect(environmentForRoute(routeForPath("/research/agents"), "Production Main")).toBe("Research Workbench");
    expect(environmentForRoute(routeForPath("/production/orders"), "Research Workbench")).toBe("Production Main");
    expect(environmentForRoute(routeForPath("/system/logs"), "Research Workbench")).toBe("Research Workbench");
  });

  it("enters each environment on its own home page unless a visited page is remembered", () => {
    expect(entryPathFor("Production Main", null)).toBe("/production/overview");
    expect(entryPathFor("Research Workbench", null)).toBe("/research/workbench");
    expect(entryPathFor("Research Workbench", "/research/tournament")).toBe("/research/tournament");
    expect(entryPathFor("Research Workbench", "/production/orders")).toBe("/research/workbench");
  });
});
