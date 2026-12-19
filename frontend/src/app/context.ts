export type AppContext = "Production Main" | "Research Workbench" | "System";

export type AppRoute = { path: string; label: string; group: string; context: AppContext };

export const routes: AppRoute[] = [
  { path: "/production/overview", label: "System Overview", group: "Overview", context: "Production Main" },
  { path: "/search", label: "Search", group: "Overview", context: "Production Main" },
  ...[
    ["Operations", "operations"], ["Candidate Exit", "candidate-exit"], ["Live Operations", "live"], ["Live Agents", "agents"], ["Approvals", "approvals"], ["Portfolio", "portfolio"], ["Positions", "positions"],
    ["Orders", "orders"], ["Fills", "fills"], ["Ledger", "ledger"], ["Risk", "risk"], ["Reconciliation", "reconciliation"], ["Indodax", "indodax"],
    ["Releases", "releases"], ["Audit Trail", "audit"], ["Incidents", "incidents"], ["Readiness Gates", "readiness"],
  ].map(([label, slug]) => ({ path: `/production/${slug}`, label, group: "Production", context: "Production Main" }) as AppRoute),
  ...[
    ["Workbench", "workbench"], ["Datasets", "datasets"], ["Pipelines", "pipelines"], ["Strategies", "strategies"], ["Models", "models"], ["Factors", "factors"],
    ["Experiments", "experiments"], ["Backtests", "backtests"], ["Candidates", "candidates"], ["Tournament", "tournament"], ["Scout", "scout"], ["Qualification", "qualification"], ["Agents", "agents"], ["Portfolio Shadow", "portfolio-shadow"], ["Promotions", "promotions"], ["Kamus Istilah", "glossary"],
  ].map(([label, slug]) => ({ path: `/research/${slug}`, label, group: "Research", context: "Research Workbench" }) as AppRoute),
  ...[
    ["System Diagnostics", "overview"], ["Market Data", "market-data"], ["Infrastructure", "infrastructure"], ["Shadow Health", "shadow"], ["Logs", "logs"], ["System Audit", "audit"], ["Settings", "settings"],
  ].map(([label, slug]) => ({ path: `/system/${slug}`, label, group: "System", context: "System" }) as AppRoute),
];

export function routeForPath(path: string): AppRoute {
  return routes.find((route) => route.path === path) ?? routes[0];
}

export function routeForLabel(label: string): AppRoute {
  return routes.find((route) => route.label === label) ?? routes[0];
}

const mobileTabs: Record<AppContext, string[]> = {
  "Production Main": ["/production/overview", "/production/approvals", "/production/positions", "/production/operations"],
  "Research Workbench": ["/research/workbench", "/research/experiments", "/research/backtests", "/research/tournament"],
  System: ["/system/overview", "/system/infrastructure", "/system/logs", "/system/settings"],
};

/** The four fixed bottom-bar tabs of a context; "More" (the command palette) reaches the rest. */
export function mobileRoutes(context: AppContext): AppRoute[] {
  return mobileTabs[context].map(routeForPath);
}

export function canReadProduction(route: AppRoute): boolean {
  return route.context === "Production Main";
}

export function capabilityState(code: string | null): "allowed" | "denied" | "unknown" {
  if (code === "CAPABILITY_REQUIRED" || code === "IDENTITY_REQUIRED" || code === "FORBIDDEN" || code === "PRODUCTION_READ_FORBIDDEN" || code === "PRODUCTION_CONTROL_FORBIDDEN") return "denied";
  if (code !== null) return "unknown";
  return "allowed";
}

export type Environment = "Production Main" | "Research Workbench";

export const environments: Environment[] = ["Production Main", "Research Workbench"];

/** A group that is always open (no disclosure) when `collapsible` is false. */
export type NavigationGroup = { name: string; labels: string[]; collapsible?: boolean };

const productionGroups: NavigationGroup[] = [
  { name: "Overview", labels: ["System Overview"] },
  { name: "Agents", labels: ["Live Operations", "Live Agents", "Approvals"] },
  { name: "Trading", labels: ["Portfolio", "Positions", "Orders", "Fills", "Ledger"] },
  { name: "Risk", labels: ["Risk"] },
  { name: "Venue", labels: ["Reconciliation", "Indodax", "Market Data"] },
  { name: "Operations", labels: ["Operations", "Candidate Exit", "Releases", "Incidents", "Readiness Gates", "Audit Trail"] },
];
const researchGroups: NavigationGroup[] = [
  { collapsible: false, name: "Research", labels: ["Workbench", "Datasets", "Pipelines", "Strategies", "Factors", "Models", "Experiments", "Backtests", "Candidates", "Tournament", "Scout", "Qualification", "Agents", "Portfolio Shadow", "Promotions", "Kamus Istilah"] },
];
const systemGroup: NavigationGroup = { name: "System", labels: ["System Diagnostics", "Infrastructure", "Shadow Health", "Logs", "System Audit", "Settings"] };

/** The sidebar of one environment. Production keeps the System console; Research is its own menu only. */
export function navigationFor(environment: Environment): NavigationGroup[] {
  return environment === "Production Main" ? [...productionGroups, systemGroup] : researchGroups;
}

/** System pages belong to no environment, so they keep whichever one the operator was in. */
export function environmentForRoute(route: AppRoute, previous: Environment): Environment {
  return route.context === "System" || route.path === "/search" ? previous : route.context;
}

const environmentHome: Record<Environment, string> = {
  "Production Main": "/production/overview",
  "Research Workbench": "/research/workbench",
};

/** Where the toggle lands: the page last visited in that environment, else its home. */
export function entryPathFor(environment: Environment, remembered: string | null): string {
  if (remembered !== null && routeForPath(remembered).path === remembered && routeForPath(remembered).context === environment) {
    return remembered;
  }
  return environmentHome[environment];
}
