import { useEffect, useRef, useState } from "react";
import { getSystemRead } from "../api/system";
import { Pulse, ArrowClockwise, Circle, Compass, Gauge, ListBullets, ShieldCheck, ShieldWarning, CaretRight, ChartBar, SidebarSimple, Sun, Moon, MagnifyingGlass, Robot, ChartLineUp, Plugs, Wrench, Gear, DotsThree, BookOpen } from "@phosphor-icons/react";
import { Sidebar } from "@cloudflare/kumo";
import { Button } from "../components/Button";
import { Segmented, SelectField } from "../components/primitives";
import { ControlPlaneError, getProductionApprovals, getProductionEquityHistory, getProductionLedger, getProductionRiskLimits, getProductionSnapshot, getProductionValuation, overviewDataForDisplay, snapshotResource } from "../api/client";
import type { ApiEnvelope, ProductionOverview } from "../api/types";
import { canReadProduction, capabilityState, entryPathFor, environmentForRoute, environments, mobileRoutes, navigationFor, routeForPath, routes, type Environment } from "./context";
import { formatAge, formatWitaClock, formatWitaTimestamp } from "./time";
import { AgentsPage } from "../features/production/AgentsPage";
import { VenueHealthPage } from "../features/production/VenueHealthPage";
import { ApprovalsPage } from "../features/production/approvals";
import { TournamentArena } from "../features/research/TournamentArena";
import { ScoutPage } from "../features/research/ScoutPage";
import { BacktestDetailPage, BacktestsPage } from "../features/research/Backtests";
import { ProductionReadPage } from "../features/production/route";
import { DashboardContent, type DashboardResources, type HistoryRange } from "../features/production/Dashboard";
import { ResearchReadPage } from "../features/research/ReadPages";
import { DatasetsPage, ModelsPage, PipelinesPage, StrategiesPage } from "../features/research/Registries";
import { GlossaryPage } from "../features/research/GlossaryPage";
import { AgentsResearchPage, CandidatesPage, ExperimentsPage, PortfolioShadowPage, PromotionsPage } from "../features/research/ResearchPages";
import { WorkbenchPage } from "../features/research/Workbench";
import { FactorsPage } from "../features/research/FactorsPage";
import { QualificationPage } from "../features/research/QualificationPage";
import { ComposerPage } from "../features/research/Composer";
import { CommandPalette } from "../features/search/CommandPalette";
import { GlobalSearchPage } from "../features/search/GlobalSearchPage";
import { SettingsPage, SettingsTabs, isSettingsSection } from "../features/settings/SettingsPage";
import { ContextStatus, SafetyBanner, safetyState, useProductionStatus, type ProductionStatus } from "./status";
import { TodaySection } from "../features/production/Today";
import { applyPreferences, loadPreferences, savePreferences, type Preferences } from "./preferences";
import { SystemReadPage } from "../features/system/ReadPages";
import { InfrastructurePage, LogsPage, MarketDataPage, ShadowHealthPage } from "../features/system/SystemPages";
import type { ResearchCollection } from "../api/research";
import type { SystemPage } from "../api/system";

type ViewState = "loading" | "ready" | "unavailable" | "error" | "empty" | "denied";
const GROUP_ICONS: Record<string, typeof Gauge> = { Overview: Gauge, Agents: Robot, Trading: ChartLineUp, Risk: ShieldCheck, Venue: Plugs, Operations: Wrench, System: Gear };

const icons: Record<string, typeof Gauge> = {
  "System Overview": Gauge, Operations: Pulse, Portfolio: Circle, Positions: ListBullets, Orders: ListBullets, Fills: ListBullets, Ledger: BookOpen,
  "Live Agents": Pulse, Approvals: ShieldCheck, Risk: ShieldCheck, Reconciliation: Compass, Releases: Gauge, "Audit Trail": ShieldCheck, Workbench: Compass, Strategies: ListBullets, Factors: ListBullets, "Candidate Exit": ListBullets, Qualification: ShieldCheck, Models: Circle,
  Experiments: Pulse, Candidates: ShieldCheck, Tournament: Gauge, "Market Data": Pulse,
  Infrastructure: Gauge, Logs: ListBullets, "System Audit": ShieldCheck, Promotions: Compass,
};

function Status({ label, value }: { label: string; value: string | number | null }) {
  const text = value === null ? "UNAVAILABLE" : label === "Unknown orders" && typeof value === "number" && value > 0 ? `${value} UNKNOWN` : String(value);
  const tone = text === "HEALTHY" ? "good" : text === "CRITICAL" || text === "HALTED" || text === "MISMATCH" ? "critical" : text === "WARNING" || text === "STALE" || text === "PARTIAL" ? "warning" : text === "RECOVERY" ? "recovery" : text === "UNAVAILABLE" || text === "UNKNOWN" || text.endsWith(" UNKNOWN") ? "unknown" : "neutral";
  return <div className="status-cell"><span className="status-label">{label}</span><span className={`status-value ${tone}`} title={text}><i aria-hidden="true" />{text}</span></div>;
}

/** Last backup is owned by the System API (host-side), not by Production: read it separately, UNAVAILABLE if absent. */
function useLastBackup(): string | null {
  const [text, setText] = useState<string | null>(null);
  useEffect(() => {
    const controller = new AbortController();
    const load = () =>
      getSystemRead("infrastructure", {}, controller.signal)
        .then((result) => {
          const item = result.data.sources.flatMap((source) => source.items).find((entry) => entry.id === "last_backup");
          setText(item ? item.text : null);
        })
        .catch(() => setText(null));
    void load();
    const timer = window.setInterval(() => void load(), 60_000);
    return () => {
      controller.abort();
      window.clearInterval(timer);
    };
  }, []);
  return text;
}

function hasCriticalState(data: ProductionOverview | undefined): boolean {
  return data !== undefined && (data.mode === "HALTED" || data.risk_status === "HALTED"
    || [data.market_health, data.venue_health, data.reconciliation_status].some((state) => state === "CRITICAL")
    || (data.unknown_orders_count !== null && data.unknown_orders_count > 0));
}

export function ProductionOverviewPage({ snapshot, reload, state, message, now, scope, resources = {}, historyRange = "24h", onHistoryRange, status, onNavigate }: {
  snapshot: ApiEnvelope<ProductionOverview> | null; reload: () => void; state: ViewState; message: string | null; now: Date; scope: string; resources?: DashboardResources; historyRange?: HistoryRange; onHistoryRange?: (range: HistoryRange) => void;
  /** Cross-page status (mode, kill switch, pause) for the Today section; omitted in isolated renders. */
  status?: ProductionStatus; onNavigate?: (path: string) => void;
}) {
  const lastBackup = useLastBackup();
  const data = snapshot ? overviewDataForDisplay(snapshot) : undefined;
  const critical = hasCriticalState(data);
  return <main className="workspace">
    <div className="overview-heading"><h1 className="visually-hidden">System Overview</h1><span>Production Main · account-wide metrics</span>
      {state !== "denied" && <Button size="sm" onClick={reload} disabled={state === "loading"}><ArrowClockwise size={14} /> Refresh</Button>}
    </div>
    {critical && <section className="safety-line" aria-live="polite">
      <span className="safety-symbol critical"><ShieldCheck size={17} /></span>
      <div><strong className="critical">Critical Production state detected</strong>
        <p>Review the affected service state. Order authority remains controlled by the live backend safeguards.</p>
      </div>
    </section>}
    {status && onNavigate && state !== "denied" && <TodaySection resources={state === "ready" ? resources : {}} status={status} now={now} onNavigate={onNavigate} />}
    <section className="status-strip" aria-label="Production service status">
      <Status label="Execution mode" value={data?.mode ?? null} /><Status label="Venue" value={data?.venue_health ?? null} />
      <Status label="Market data" value={data?.market_health ?? null} /><Status label="Reconciliation" value={data?.reconciliation_status ?? null} />
      <Status label="Unknown orders" value={data?.unknown_orders_count ?? null} /><Status label="Risk" value={data?.risk_status ?? null} />
      <Status label="Release" value={data?.release_id ?? null} />
      <Status label="Last backup" value={lastBackup} />
    </section>
    {state === "loading" && <p className="notice" role="status">{snapshot ? "Refreshing Production state · Last reported service snapshot remains visible." : "Loading authoritative Production state…"}</p>}
    {state === "unavailable" && <section className="empty-state" role="status"><h2>Production read service unavailable</h2><p>Live account and service values remain hidden until the authoritative backend responds.</p></section>}
    {state === "empty" && <section className="empty-state" role="status"><h2>Production snapshot is empty</h2><p>The API explicitly reported an empty snapshot. No live account values were inferred.</p></section>}
    {state === "denied" && <section className="empty-state error-state" role="alert"><h2>Production read access denied</h2><p>The backend denied this identity. No account values or controls are available.</p></section>}
    {state === "error" && <section className="empty-state error-state" role="alert"><h2>Could not load Production state</h2><p>{message}</p><Button variant="secondary" onClick={reload}>Try again</Button></section>}
    {state !== "denied" && <DashboardContent resources={state === "ready" || (state === "loading" && data !== undefined) ? resources : {}} now={now} scope={scope} refreshing={state === "loading" && data !== undefined} mode={data?.mode ?? null} historyRange={historyRange} onHistoryRange={onHistoryRange} />}
    <section className="evidence-line"><span>Snapshot · WITA</span><span>{snapshot?.as_of ? `${formatWitaTimestamp(snapshot.as_of)} (age ${formatAge(snapshot.as_of, now)})` : "—"}</span><span>Source revision</span><span>{snapshot?.source_revision ?? "—"}</span><span>Request</span><span>{snapshot?.request_id ?? "—"}</span></section>
    <footer className="workspace-foot">Production backend owns live balances, orders, risk and reconciliation. Approvals, Halt and Resume go through guarded, audited backend commands.</footer>
  </main>;
}


const APPROVAL_FIRST_POLL_MS = 3000;
const APPROVAL_POLL_MS = 20000;

/** Pending-approval count for the menu badge. Silent on failure: a badge must never raise an alarm. */
function usePendingApprovals(enabled: boolean): number | null {
  const [count, setCount] = useState<number | null>(null);
  useEffect(() => {
    if (!enabled) { setCount(null); return; }
    const controller = new AbortController();
    const poll = async () => {
      try {
        const result = await getProductionApprovals(controller.signal);
        if (!controller.signal.aborted) setCount(result.data.evidence.status === "AVAILABLE" ? result.data.pending.length : null);
      } catch { if (!controller.signal.aborted) setCount(null); }
    };
    let timer = window.setTimeout(function tick() { void poll(); timer = window.setTimeout(tick, APPROVAL_POLL_MS); }, APPROVAL_FIRST_POLL_MS);
    return () => { controller.abort(); window.clearTimeout(timer); };
  }, [enabled]);
  return count;
}

const mobileLabels: Record<string, string> = {
  "System Overview": "Overview", Operations: "Ops · Halt", Reconciliation: "Recon", "System Diagnostics": "Diagnostics",
  "Market Data": "Market", Infrastructure: "Infra",
};

export function App() {
  const [preferences, setPreferences] = useState<Preferences>(() => loadPreferences());
  const [preferencesSaved, setPreferencesSaved] = useState(true);
  const [path, setPath] = useState(() => {
    if (window.location.pathname === "/") {
      window.history.replaceState({}, "", preferences.landingPath);
      return routeForPath(preferences.landingPath).path;
    }
    return routeForPath(window.location.pathname).path;
  });
  const [search, setSearch] = useState(() => window.location.search);
  const [paletteOpen, setPaletteOpen] = useState(false);
  const [snapshot, setSnapshot] = useState<ApiEnvelope<ProductionOverview> | null>(null);
  const [resources, setResources] = useState<DashboardResources>({});
  const [historyRange, setHistoryRange] = useState<HistoryRange>("24h");
  const [state, setState] = useState<ViewState>("loading");
  const [message, setMessage] = useState<string | null>(null);
  const [now, setNow] = useState(() => new Date());
  const [theme, setTheme] = useState<"light" | "dark">(() => {
    try { return window.localStorage.getItem("indodax-theme") === "dark" ? "dark" : "light"; } catch { return "light"; }
  });
  const [collapsed, setCollapsed] = useState(preferences.collapseSidebar);
  const [scope, setScope] = useState<string>(preferences.defaultScope);
  const overviewRequest = useRef<AbortController | null>(null);
  const active = routeForPath(path);
  const [lastEnvironment, setLastEnvironment] = useState<Environment>(() => environmentForRoute(routeForPath(path), "Production Main"));
  const lastPaths = useRef<Partial<Record<Environment, string>>>({});
  const environment = environmentForRoute(active, lastEnvironment);
  const pendingApprovals = usePendingApprovals(environment === "Production Main");
  const productionStatus = useProductionStatus(active.context === "Production Main" && canReadProduction(active));
  const banner = safetyState(productionStatus, now);
  // Pair scope from what the account actually holds or trades, never a hardcoded list.
  const scopePairs = [...new Set([...(resources.positions?.data.data ?? []), ...(resources.orders?.data.data ?? [])].map((row) => row.pair))].sort();
  useEffect(() => {
    setLastEnvironment(environment);
    if (active.context === environment && active.path !== "/search") lastPaths.current[environment] = active.path;
  }, [environment, active.path]);

  function switchEnvironment(next: Environment) {
    if (next !== environment) navigate(entryPathFor(next, lastPaths.current[next] ?? null));
  }

  function changePreferences(next: Preferences) {
    setPreferences(next);
    setPreferencesSaved(savePreferences(next));
  }

  function openSettingsSection(section: string) {
    navigate(`/system/settings?section=${section}`);
  }

  function navigate(nextPath: string) {
    const [pathname, query = ""] = nextPath.split("?", 2);
    const route = routeForPath(pathname);
    const nextSearch = query ? `?${query}` : "";
    window.history.pushState({}, "", `${route.path}${nextSearch}`);
    setPath(route.path);
    setSearch(nextSearch);
  }

  /** Valuation, equity history, limits and the bot ledger are observation read models; any may be missing. */
  async function loadInsight(signal: AbortSignal, range: HistoryRange) {
    const [valuation, history, limits, ledger] = await Promise.allSettled([getProductionValuation(signal), getProductionEquityHistory(range, signal), getProductionRiskLimits(signal), getProductionLedger(signal)]);
    if (signal.aborted) return;
    setResources((current) => ({
      ...current,
      valuation: valuation.status === "fulfilled" ? valuation.value : undefined,
      history: history.status === "fulfilled" ? history.value : undefined,
      limits: limits.status === "fulfilled" ? limits.value : undefined,
      ledger: ledger.status === "fulfilled" ? ledger.value : undefined,
    }));
  }

  function changeHistoryRange(range: HistoryRange) {
    setHistoryRange(range);
    const controller = new AbortController();
    getProductionEquityHistory(range, controller.signal)
      .then((history) => setResources((current) => ({ ...current, history })))
      .catch(() => setResources((current) => ({ ...current, history: undefined })));
  }

  async function reload() {
    if (!canReadProduction(active)) return;
    overviewRequest.current?.abort();
    const controller = new AbortController();
    overviewRequest.current = controller;
    setState("loading"); setMessage(null);
    try {
      const result = await getProductionSnapshot(controller.signal);
      if (controller.signal.aborted) return;
      setSnapshot({ ...result, data: result.data.overview });
      setResources({ portfolio: snapshotResource(result, result.data.portfolio), positions: snapshotResource(result, result.data.positions), orders: snapshotResource(result, { ...result.data.orders, data: result.data.orders.data.slice(0, 6) }), risk: snapshotResource(result, result.data.risk), reconciliation: snapshotResource(result, result.data.reconciliation), audit: snapshotResource(result, result.data.audit) });
      setState(result.status === "UNAVAILABLE" ? "unavailable" : result.status === "EMPTY" ? "empty" : "ready");
      void loadInsight(controller.signal, historyRange);
    } catch (error) {
      if (controller.signal.aborted) return;
      setSnapshot(null); setResources({});
      const code = error instanceof ControlPlaneError ? error.code : null;
      if (capabilityState(code) === "denied") setState("denied");
      else {
        setState("error");
        setMessage(error instanceof ControlPlaneError ? `${error.message} Request ${error.requestId ?? "unknown"}.` : "Unexpected API error.");
      }
    }
  }

  useEffect(() => {
    const onPopState = () => { setPath(routeForPath(window.location.pathname).path); setSearch(window.location.search); };
    const onKey = (event: KeyboardEvent) => {
      if ((event.ctrlKey || event.metaKey) && event.key.toLowerCase() === "k") {
        event.preventDefault();
        setPaletteOpen((open) => !open);
      }
    };
    window.addEventListener("keydown", onKey);
    window.addEventListener("popstate", onPopState);
    const timer = window.setInterval(() => setNow(new Date()), 1000);
    return () => { window.removeEventListener("popstate", onPopState); window.removeEventListener("keydown", onKey); window.clearInterval(timer); };
  }, []);

  useEffect(() => { applyPreferences(preferences); }, [preferences]);

  useEffect(() => {
    document.documentElement.dataset.theme = theme;
    document.documentElement.dataset.mode = theme;
    document.documentElement.classList.toggle("dark", theme === "dark");
    try { window.localStorage.setItem("indodax-theme", theme); } catch { /* Storage may be disabled. */ }
  }, [theme]);

  useEffect(() => {
    overviewRequest.current?.abort();
    setSnapshot(null); setResources({}); setMessage(null);
    if (active.label === "System Overview") void reload();
    else setState("unavailable");
    return () => overviewRequest.current?.abort();
  }, [path]);

  const quickRoutes = mobileRoutes(active.context);

  return <div className={`app-shell ${collapsed ? "sidebar-collapsed" : ""}`} data-theme={theme} data-environment={environment}>
    <a className="skip-link" href="#main-content">Skip to content</a>
    <aside className="sidebar">
      <div className="brand"><span className="brand-mark"><ChartBar size={17} /></span><span>INDODAX SYSTEMATIC<small>{active.context === "Research Workbench" ? "Research Workbench" : active.context === "System" ? "System Console" : "Production Console"}</small></span></div>
      <div className={`context-switch ${environment === "Research Workbench" ? "research-context" : ""}`}><span>Environment</span>
        <Segmented label="Environment" value={environment} onChange={(env) => switchEnvironment(env as Environment)} options={environments.map((env) => ({ value: env, label: env === "Production Main" ? "Main" : "Research" }))} /></div>
      <nav aria-label="Main navigation" className="main-nav"><Sidebar.Provider contained defaultOpen collapsible="none" className="kumo-sidebar-host">
        <Sidebar className="kumo-sidebar">
          <Sidebar.Content>
            {navigationFor(environment).map(({ name, labels, collapsible = true }) => {
              const entries = routes.filter(route => labels.includes(route.label));
              const badgeFor = (label: string) => (label === "Approvals" && pendingApprovals !== null && pendingApprovals > 0 ? pendingApprovals : null);
              if (collapsed && collapsible) {
                const GroupIcon = GROUP_ICONS[name] ?? Gauge;
                const first = entries[0];
                const inGroup = labels.includes(active.label);
                return (
                  <Sidebar.Group key={name}>
                    <Sidebar.Menu>
                      <Sidebar.MenuItem>
                        <Sidebar.MenuButton className="nav-item" icon={GroupIcon} active={inGroup} title={name} aria-label={name} aria-current={inGroup ? "page" : undefined} onClick={() => { if (first) navigate(first.path); }}>
                          <span className="nav-label">{name}</span>
                        </Sidebar.MenuButton>
                      </Sidebar.MenuItem>
                    </Sidebar.Menu>
                  </Sidebar.Group>
                );
              }
              if (entries.length === 1) {
                // A group of one page is just that page: no disclosure to open first.
                const [{ label, path: target }] = entries;
                const Icon = GROUP_ICONS[name] ?? icons[label] ?? Gauge;
                const current = active.label === label;
                return (
                  <Sidebar.Group key={name}>
                    <Sidebar.Menu>
                      <Sidebar.MenuItem>
                        <Sidebar.MenuButton className="nav-item nav-single" icon={Icon} active={current} onClick={() => navigate(target)} title={name} aria-current={current ? "page" : undefined}>
                          <span className="nav-label">{name}</span>
                        </Sidebar.MenuButton>
                      </Sidebar.MenuItem>
                    </Sidebar.Menu>
                  </Sidebar.Group>
                );
              }
              if (!collapsible) {
                return (
                  <Sidebar.Group key={name}>
                    <div className="nav-group-title">{name}</div>
                    <Sidebar.Menu>
                      {entries.map(({ label, path: target }) => {
                        const Icon = icons[label] ?? Gauge;
                        const badge = badgeFor(label);
                        return (
                          <Sidebar.MenuItem key={label}>
                            <Sidebar.MenuButton className="nav-item" icon={Icon} active={active.label === label} onClick={() => navigate(target)} title={label} aria-current={active.label === label ? "page" : undefined} aria-label={badge === null ? undefined : `${label}, ${badge} pending`}>
                              <span className="nav-label">{label}</span>
                              {badge !== null && <Sidebar.MenuBadge className="nav-badge">{badge}</Sidebar.MenuBadge>}
                            </Sidebar.MenuButton>
                          </Sidebar.MenuItem>
                        );
                      })}
                    </Sidebar.Menu>
                  </Sidebar.Group>
                );
              }
              return (
                <Sidebar.Group key={`${name}-${active.path}`}>
                  <Sidebar.Menu>
                    <Sidebar.MenuItem>
                      <Sidebar.Collapsible defaultOpen={labels.includes(active.label)}>
                        <Sidebar.CollapsibleTrigger render={<Sidebar.MenuButton className="nav-group-trigger">{name}<Sidebar.MenuChevron /></Sidebar.MenuButton>} />
                        <Sidebar.CollapsibleContent>
                          <Sidebar.MenuSub>
                            {entries.map(({ label, path: target }) => {
                              const badge = badgeFor(label);
                              const SubIcon = icons[label] ?? Gauge;
                              return (
                                <Sidebar.MenuSubItem key={label}>
                                  <Sidebar.MenuSubButton className="nav-item" active={active.label === label} onClick={() => navigate(target)} title={label} aria-current={active.label === label ? "page" : undefined} aria-label={badge === null ? undefined : `${label}, ${badge} pending`}>
                                    <SubIcon size={14} weight="regular" /><span className="nav-label">{label}</span>
                                    {badge !== null && <Sidebar.MenuBadge className="nav-badge">{badge}</Sidebar.MenuBadge>}
                                  </Sidebar.MenuSubButton>
                                </Sidebar.MenuSubItem>
                              );
                            })}
                          </Sidebar.MenuSub>
                        </Sidebar.CollapsibleContent>
                      </Sidebar.Collapsible>
                    </Sidebar.MenuItem>
                  </Sidebar.Menu>
                </Sidebar.Group>
              );
            })}
          </Sidebar.Content>
        </Sidebar>
      </Sidebar.Provider></nav>
      <div className="sidebar-footer"><strong>{active.context}</strong><span>{active.label === "Workbench" ? "Isolated pipeline editing · WITA" : active.context === "Production Main" ? "Monitoring · guarded controls · WITA" : "Monitoring · WITA"}</span><Button variant="ghost" className="collapse-control" type="button" aria-label={collapsed ? "Expand sidebar" : "Collapse sidebar"} onClick={() => setCollapsed(!collapsed)}><SidebarSimple size={15} /><span className="collapse-label">{collapsed ? "Expand sidebar" : "Collapse sidebar"}</span></Button></div>
    </aside>
    <nav className="mobile-nav" aria-label={`${active.context} quick navigation`}>
      {quickRoutes.map(({ label, path: target }) => {
        const Icon = label === "Operations" ? ShieldWarning : icons[label] ?? Gauge;
        const badge = label === "Approvals" && pendingApprovals !== null && pendingApprovals > 0 ? pendingApprovals : null;
        return <Button variant="ghost" type="button" key={label} className={active.label === label ? "active" : ""} onClick={() => navigate(target)} aria-current={active.label === label ? "page" : undefined} aria-label={badge === null ? undefined : `${label}, ${badge} pending`}><Icon size={18} /><span>{mobileLabels[label] ?? label}</span>{badge !== null && <span className="mobile-badge" aria-hidden="true">{badge}</span>}</Button>;
      })}
      <Button variant="ghost" type="button" onClick={() => setPaletteOpen(true)} aria-label="More pages"><DotsThree size={18} /><span>More</span></Button>
    </nav>
    <div className="main-column" id="main-content" tabIndex={-1}>
      <header className="global-bar"><div className="crumb"><span>{active.context === "Production Main" ? "Production Console" : active.context}</span><CaretRight size={12} /><strong>{active.label}</strong></div>
        <div className="mobile-context"><SelectField hideLabel size="sm" label="Workspace" value={active.context} onChange={next => navigate(next === "Research Workbench" ? "/research/workbench" : next === "System" ? "/system/infrastructure" : "/production/overview")} options={(active.context === "Research Workbench" ? ["Production Main", "Research Workbench"] : ["Production Main", "Research Workbench", "System"]).map(name => ({ value: name, label: name }))} /></div>
        {active.label === "System Overview" && scopePairs.length > 1 && <Segmented label="Positions and orders pair scope" value={scope} onChange={setScope} options={[{ value: "all", label: "All pairs" }, ...scopePairs.map((pair) => ({ value: pair, label: pair.toUpperCase().replace("_", "/") }))]} />}
        <div className="global-states"><Button variant="ghost" className="icon-button search-trigger" type="button" aria-label="Search (Ctrl K)" title="Search · Ctrl K" onClick={() => setPaletteOpen(true)}><MagnifyingGlass size={15} /><kbd>Ctrl K</kbd></Button><time aria-label={`WITA (UTC+8), ${formatWitaClock(now)}`} title="Asia/Makassar (UTC+8)">WITA {formatWitaClock(now)}</time>{active.context === "Production Main" ? <><ContextStatus status={productionStatus} now={now} /><Button variant="destructive" size="sm" className="halt-button" onClick={() => navigate("/production/operations")} aria-label="Halt: open Pause Entry and the kill switch" title="Opens Operations. Pause Entry stops new buys and keeps stop/target exits running; the kill switch also stops take-profit and strategy exits, but the protective stop-loss still fires."><ShieldWarning size={14} /> Halt</Button></> : <span className="environment-badge">{active.context === "Research Workbench" ? "ISOLATED" : "SYSTEM"}</span>}<Button variant="ghost" className="icon-button" type="button" onClick={() => setTheme(theme === "light" ? "dark" : "light")} aria-label={`Switch to ${theme === "light" ? "dark" : "light"} theme`} title={`Switch to ${theme === "light" ? "dark" : "light"} theme`}>{theme === "light" ? <Moon size={16} /> : <Sun size={16} />}</Button><span className="operator-avatar" title={active.label === "Workbench" ? "Research draft editing; no Production authority" : "Operator console; every control is a guarded backend command"}>{active.label === "Workbench" ? "LAB" : "OP"}</span></div></header>
      {active.context === "Production Main" && !(active.label === "Reconciliation" && banner?.title === "RECONCILIATION MISMATCH") && <SafetyBanner state={banner} onNavigate={navigate} />}
      {active.path === "/search"
        ? <GlobalSearchPage query={new URLSearchParams(search).get("q") ?? ""} kind={new URLSearchParams(search).get("kind")} onNavigate={navigate} />
        : canReadProduction(active)
        ? active.label === "System Overview"
          ? <ProductionOverviewPage snapshot={snapshot} reload={() => void reload()} state={state} message={message} now={now} scope={scope} resources={resources} historyRange={historyRange} onHistoryRange={changeHistoryRange} status={productionStatus} onNavigate={navigate} />
          : active.label === "Live Agents"
            ? <AgentsPage now={now} onNavigate={navigate} />
            : active.label === "Approvals"
              ? <ApprovalsPage now={now} />
              : active.label === "Indodax"
                ? <VenueHealthPage now={now} />
                : <ProductionReadPage label={active.label} now={now} onNavigate={navigate} />
        : active.context === "Research Workbench"
          ? active.label === "Workbench"
            ? new URLSearchParams(search).get("editor") === "manifest" ? <WorkbenchPage /> : <ComposerPage onNavigate={navigate} />
            : active.label === "Tournament" && new URLSearchParams(search).get("view") !== "registry" && new URLSearchParams(search).get("selected") === null
              ? <TournamentArena onOpenCohort={(id) => navigate(`/research/tournament?selected=${encodeURIComponent(id)}`)} onOpenRegistry={() => navigate("/research/tournament?view=registry")} onOpenAgent={(id) => navigate(`/research/agents?selected=${encodeURIComponent(id)}`)} onNavigate={navigate} />
              : active.path === "/research/strategies" ? <StrategiesPage />
              : active.path === "/research/models" ? <ModelsPage />
              : active.path === "/research/factors" ? <FactorsPage />
              : active.path === "/research/qualification" ? <QualificationPage onNavigate={navigate} />
              : active.path === "/research/datasets" ? <DatasetsPage />
              : active.path === "/research/pipelines" ? <PipelinesPage />
              : active.path === "/research/candidates" ? <CandidatesPage />
              : active.path === "/research/scout" ? <ScoutPage onNavigate={navigate} />
              : active.path === "/research/glossary" ? <GlossaryPage />
              : active.path === "/research/agents" ? <AgentsResearchPage />
              : active.path === "/research/portfolio-shadow" ? <PortfolioShadowPage />
              : active.path === "/research/promotions" ? <PromotionsPage />
              : active.path === "/research/experiments" ? <ExperimentsPage />
              : active.path === "/research/backtests"
                ? new URLSearchParams(search).get("selected") ? <BacktestDetailPage id={new URLSearchParams(search).get("selected")!} onNavigate={navigate} /> : <BacktestsPage onNavigate={navigate} />
              : <ResearchReadPage collection={active.path.split("/").at(-1) as ResearchCollection} />
          : active.path === "/system/settings"
            ? new URLSearchParams(search).get("section") === "platform"
              ? <>
                  <SettingsTabs active="platform" onChange={openSettingsSection} />
                  <SystemReadPage page="settings" />
                </>
              : <SettingsPage
                  section={isSettingsSection(new URLSearchParams(search).get("section")) ? new URLSearchParams(search).get("section") : null}
                  onSectionChange={openSettingsSection}
                  preferences={preferences}
                  onPreferencesChange={changePreferences}
                  saved={preferencesSaved}
                  onNavigate={navigate}
                />
            : active.path === "/system/infrastructure" ? <InfrastructurePage now={now} />
            : active.path === "/system/market-data" ? <MarketDataPage now={now} />
            : active.path === "/system/shadow" ? <ShadowHealthPage now={now} />
            : active.path === "/system/logs" ? <LogsPage now={now} />
            : <SystemReadPage page={active.path.split("/").at(-1) as SystemPage} />}
    </div>
    <CommandPalette open={paletteOpen} onClose={() => setPaletteOpen(false)} onNavigate={navigate} />
  </div>;
}
