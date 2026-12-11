import { useState, type ReactNode } from "react";
import { Notice } from "../../components/Notice";
import { Input } from "@cloudflare/kumo";
import { ArrowClockwise, CheckCircle, MinusCircle, Warning, XCircle } from "@phosphor-icons/react";
import { getSystemRead, type SystemItem, type SystemPage, type SystemView } from "../../api/system";
import { useApi } from "../../api/useApi";
import { Button } from "../../components/Button";
import { GridTable, MetricStrip, Panel, StatusBadge, type Tone } from "../../components/primitives";
import { formatWitaTimestamp } from "../../app/time";

type Source = SystemView["sources"][number];

const source = (view: SystemView | undefined, name: string): Source | undefined =>
  view?.sources.find((entry) => entry.evidence.source === name);
const items = (entry: Source | undefined): SystemItem[] => (entry?.evidence.status === "AVAILABLE" ? entry.items : []);
const find = (list: SystemItem[], id: string) => list.find((item) => item.id === id);
const reason = (entry: Source | undefined) => (entry?.evidence.reason ?? "SOURCE_UNCONFIGURED").replaceAll("_", " ");

function Unavailable({ entry, label }: { entry: Source | undefined; label: string }) {
  return (
    <div className="panel-body">
      <p className="panel-note">
        {label} is UNAVAILABLE: {reason(entry)}. No value is estimated.
      </p>
    </div>
  );
}

function useSystem(page: SystemPage, limit = 100) {
  return useApi((signal) => getSystemRead(page, { limit }, signal), [page, limit]);
}

function badgeFor(text: string): { tone: Tone; icon: ReactNode } {
  if (text.startsWith("UP") || text.startsWith("HEALTHY")) return { tone: "good", icon: <CheckCircle size={11} weight="bold" /> };
  if (text.startsWith("STALE") || text.startsWith("WARN")) return { tone: "warn", icon: <Warning size={11} weight="bold" /> };
  return { tone: "crit", icon: <XCircle size={11} weight="bold" /> };
}

export function InfrastructurePage({ now }: { now: Date }) {
  const state = useSystem("infrastructure");
  const view = state.data?.data;
  const host = source(view, "local.host");
  const clock = source(view, "local.clock");
  const backup = source(view, "local.backup");
  const services = source(view, "local.infrastructure");
  const hostItems = items(host);
  const cell = (id: string, fallback = "UNAVAILABLE") => {
    const item = find(hostItems, id);
    return { value: item?.text ?? fallback, note: item?.detail };
  };
  const ntp = find(items(clock), "ntp_offset");
  const unsafe = find(items(clock), "clock_state")?.text === "UNSAFE";
  const lastBackup = find(items(backup), "last_backup");
  const serviceList = items(services);
  const down = serviceList.filter((entry) => entry.text !== "UP").length;

  return (
    <main className="workspace">
      <header className="page-heading">
        <div>
          <h1>Infrastructure</h1>
          <p>Runtime health, host capacity and service supervision as the System API measured them. Read-only; nothing here changes the host.</p>
        </div>
        <div className="heading-tools">
          <Button variant="secondary" size="sm" onClick={state.reload}>
            <ArrowClockwise size={15} /> Refresh
          </Button>
        </div>
      </header>
      {state.error && (
        <Notice tone="critical" role="alert">
          <strong>Could not read the System API</strong>
          <p>{state.error}</p>
        </Notice>
      )}
      {view && (
        <>
          <MetricStrip
            label="Host summary"
            items={[
              { label: "CPU load (1m)", ...cell("cpu_load") },
              { label: "Memory", ...cell("memory") },
              { label: "Disk", ...cell("disk") },
              { label: "NTP offset", value: ntp?.text ?? "UNAVAILABLE", note: ntp ? (unsafe ? "UNSAFE · over the 250 ms limit" : "within the 250 ms limit") : reason(clock), tone: unsafe ? "crit" : undefined },
              { label: "Host uptime", ...cell("uptime") },
              { label: "Last backup", value: lastBackup?.text ?? "UNAVAILABLE", note: lastBackup?.detail ?? reason(backup) },
            ]}
          />
          <div className="risk-mid">
            <Panel title="Host runtime">
              {hostItems.length === 0 ? (
                <Unavailable entry={host} label="Host telemetry" />
              ) : (
                <dl className="kv-rows kv-rows--num">
                  {["host", "os", "kernel", "machine", "timezone", "python", "network"].map((id) => {
                    const item = find(hostItems, id);
                    return item ? (
                      <div key={id}>
                        <dt>{item.label}</dt>
                        <dd title={item.detail ?? item.text}>{item.text}</dd>
                      </div>
                    ) : null;
                  })}
                </dl>
              )}
            </Panel>
            <Panel title="Service health" meta={serviceList.length ? `${serviceList.length - down} of ${serviceList.length} up` : undefined}>
              {serviceList.length === 0 ? (
                <Unavailable entry={services} label="Service supervision" />
              ) : (
                <GridTable
                  rows={serviceList}
                  rowKey={(row) => row.id}
                  empty="No services."
                  columns={[
                    { label: "Service", cell: (row) => (<><strong>{row.label}</strong><small className="block muted">{row.detail}</small></>) },
                    {
                      label: "Status",
                      cell: (row) => {
                        const spec = badgeFor(row.text);
                        return <StatusBadge tone={spec.tone} icon={spec.icon}>{row.text}</StatusBadge>;
                      },
                    },
                  ]}
                />
              )}
              <p className="panel-note panel-note--pad">
                Only services this System API is configured to probe are listed (SYSTEM_SERVICE_PROBES, loopback URLs). Others are not inferred.
              </p>
            </Panel>
          </div>
          <Panel title="Runtime signals" meta="needs a retained time series">
            <div className="panel-body">
              <p className="panel-note">
                UNAVAILABLE. The System API reads current values only; CPU, memory, fsync and NTP history are not retained, so no sparkline is drawn.
              </p>
            </div>
          </Panel>
        </>
      )}
      <footer className="workspace-foot">
        Observed {view ? formatWitaTimestamp(state.data?.as_of ?? now.toISOString()) : "—"} WITA · process {view?.process ? `pid ${view.process.pid}` : "unknown"}.
      </footer>
    </main>
  );
}

export function MarketDataPage({ now }: { now: Date }) {
  const state = useSystem("market-data");
  const view = state.data?.data;
  const production = source(view, "production.market-data");
  const research = source(view, "research.market-data");
  const rows = items(production);
  const healthy = rows.length > 0 && rows.every((row) => row.text.startsWith("HEALTHY"));
  const parse = (item: SystemItem) => {
    const [stateWord, age] = item.text.split(" · ");
    return { state: stateWord, age };
  };

  return (
    <main className="workspace">
      <header className="page-heading">
        <div>
          <h1>Market Data</h1>
          <p>Public market feed health for the Indodax ticker, as read right now. Stale data is shown as stale, never as a last known good.</p>
        </div>
        <div className="heading-tools">
          <Button variant="secondary" size="sm" onClick={state.reload}>
            <ArrowClockwise size={15} /> Refresh
          </Button>
        </div>
      </header>
      {state.error && (
        <Notice tone="critical" role="alert">
          <strong>Could not read the System API</strong>
          <p>{state.error}</p>
        </Notice>
      )}
      {view && (
        <>
          <MetricStrip
            label="Feed summary"
            items={[
              { label: "Connection", value: rows.length ? (healthy ? "HEALTHY" : "DEGRADED") : "UNAVAILABLE", tone: healthy ? "good" : rows.length ? "crit" : undefined, note: rows.length ? undefined : reason(production) },
              { label: "Pairs monitored", value: String(rows.length) },
              { label: "Oldest event", value: rows.length ? `${Math.max(...rows.map((row) => Number(parse(row).age?.replace(" s", "") ?? 0))).toFixed(1)} s` : "—" },
              { label: "Research feed", value: research?.evidence.status === "AVAILABLE" ? "AVAILABLE" : "UNAVAILABLE", note: research?.evidence.status === "AVAILABLE" ? undefined : reason(research) },
            ]}
          />
          <Panel title="Pair feed" meta="public ticker · one request per read">
            {rows.length === 0 ? (
              <Unavailable entry={production} label="The public ticker" />
            ) : (
              <GridTable
                rows={rows}
                rowKey={(row) => row.id}
                empty="No pairs."
                columns={[
                  { label: "Pair", cell: (row) => <strong>{row.label}</strong> },
                  { label: "Event age", align: "num", cell: (row) => parse(row).age },
                  { label: "Detail", align: "muted", cell: (row) => row.detail ?? "" },
                  {
                    label: "Status",
                    cell: (row) => {
                      const spec = badgeFor(parse(row).state);
                      return <StatusBadge tone={spec.tone} icon={spec.icon}>{parse(row).state}</StatusBadge>;
                    },
                  },
                ]}
              />
            )}
            <p className="panel-note panel-note--pad">
              Gaps, duplicates, sequence order and rate-limit counts need a retained candle stream; they are not measured here and are not shown as zero.
            </p>
          </Panel>
        </>
      )}
      <footer className="workspace-foot">Observed {now.toISOString().slice(11, 19)} UTC.</footer>
    </main>
  );
}

export function LogsPage({ now }: { now: Date }) {
  const [filter, setFilter] = useState("");
  const [applied, setApplied] = useState("");
  const state = useApi((signal) => getSystemRead("logs", { limit: 100, filter: applied }, signal), [applied]);
  const entry = source(state.data?.data, "local.logs");
  const rows = items(entry);

  return (
    <main className="workspace">
      <header className="page-heading">
        <div>
          <h1>Service logs</h1>
          <p>Recent diagnostic output of this System API process, newest first. Secrets are redacted before they leave the server.</p>
        </div>
        <div className="heading-tools">
          <Button variant="secondary" size="sm" onClick={state.reload}>
            <ArrowClockwise size={15} /> Refresh
          </Button>
        </div>
      </header>
      <form
        className="filter-bar"
        role="search"
        onSubmit={(event) => {
          event.preventDefault();
          setApplied(filter);
        }}
      >
        <label className="filter-search">
          <Input type="search" value={filter} maxLength={128} placeholder="Filter log lines" aria-label="Filter log lines" onChange={(event) => setFilter(event.target.value)} />
        </label>
        <Button variant="secondary" size="sm" type="submit">Apply filter</Button>
      </form>
      {state.error && (
        <Notice tone="critical" role="alert">
          <p>{state.error}</p>
        </Notice>
      )}
      <Panel title="Log lines" meta={entry?.evidence.status === "AVAILABLE" ? `${rows.length} shown` : undefined}>
        {entry?.evidence.status === "AVAILABLE" ? (
          <GridTable
            rows={rows}
            rowKey={(row) => row.id}
            empty="No log lines match."
            columns={[
              { label: "Time · level · logger", align: "mono", cell: (row) => row.label },
              { label: "Message", cell: (row) => row.text },
            ]}
          />
        ) : (
          <Unavailable entry={entry} label="The log buffer" />
        )}
      </Panel>
      <footer className="workspace-foot">Observed {now.toISOString().slice(11, 19)} UTC.</footer>
    </main>
  );
}

/** Shadow fleet words (`research.shadow-health`) -> badge; the word itself is always shown. */
function shadowBadge(word: string) {
  const [tone, icon]: [Tone, ReactNode] = ["OK", "HEALTHY", "RUNNING"].includes(word)
    ? ["good", <CheckCircle size={11} weight="bold" />]
    : ["HALTED", "UNAVAILABLE"].includes(word)
      ? ["crit", <XCircle size={11} weight="bold" />]
      : ["WARN", "STALE", "NO_BAR", "UNKNOWN", "PAUSED"].includes(word)
        ? ["warn", <Warning size={11} weight="bold" />]
        : ["neutral", <MinusCircle size={11} weight="bold" />];
  return <StatusBadge tone={tone} icon={icon}>{word}</StatusBadge>;
}

const stateWord = (item: SystemItem) => item.text.split(" · ")[0];
const lastBar = (item: SystemItem) => {
  const at = /last closed bar (\S+)/.exec(item.detail ?? "")?.[1];
  return at && Number.isFinite(Date.parse(at)) ? `${formatWitaTimestamp(at)} WITA` : "no bar yet";
};

export function ShadowHealthPage({ now }: { now: Date }) {
  const state = useSystem("shadow");
  const view = state.data?.data;
  const entry = source(view, "research.shadow-health");
  const rows = items(entry);
  const summary = find(rows, "shadow_health");
  const feeds = rows.filter((row) => row.id.startsWith("feed:"));
  const agents = rows.filter((row) => row.id.startsWith("agent:"));
  const fleet = summary?.text ?? "UNAVAILABLE";

  return (
    <main className="workspace">
      <header className="page-heading">
        <div>
          <h1>Shadow health</h1>
          <p>Forward shadow agents and the public feed that drives them, read from the Research host. Read-only; nothing here starts, stops or repairs an agent.</p>
        </div>
        <div className="heading-tools">
          <Button variant="secondary" size="sm" onClick={state.reload}>
            <ArrowClockwise size={15} /> Refresh
          </Button>
        </div>
      </header>
      {state.error && (
        <Notice tone="critical" role="alert">
          <strong>Could not read the System API</strong>
          <p>{state.error}</p>
        </Notice>
      )}
      {view && (
        <>
          <MetricStrip
            label="Shadow fleet summary"
            items={[
              { label: "Fleet", value: fleet, tone: fleet === "HEALTHY" || fleet === "OK" ? "good" : undefined, note: summary ? undefined : reason(entry) },
              { label: "Feeds", value: summary ? String(feeds.length) : "—" },
              { label: "Agents", value: summary ? String(agents.length) : "—" },
              { label: "Observed · WITA", value: entry?.evidence.as_of ? formatWitaTimestamp(entry.evidence.as_of) : "UNAVAILABLE" },
            ]}
          />
          {summary && fleet !== "HEALTHY" && fleet !== "OK" && summary.detail && (
            <Notice tone="warn" role="status">
              <strong>Fleet {fleet}</strong>
              <p>{summary.detail}</p>
            </Notice>
          )}
          {!summary ? (
            <Panel title="Shadow fleet">
              <Unavailable entry={entry} label="Shadow health" />
            </Panel>
          ) : (
            <>
              <Panel title="Feeds" meta="WARN when a pair with a RUNNING agent has no new closed bar for two intervals">
                <GridTable
                  rows={feeds}
                  rowKey={(row) => row.id}
                  empty="No feed has been read yet."
                  columns={[
                    { label: "Pair", cell: (row) => <strong>{row.id.slice(5).toUpperCase().replace("_", "/")}</strong> },
                    { label: "State", cell: (row) => shadowBadge(stateWord(row)) },
                    { label: "Last closed bar", align: "num", cell: (row) => lastBar(row) },
                    { label: "Detail", align: "muted", cell: (row) => row.text.split(" · ").slice(1).join(" · ") || row.detail || "" },
                  ]}
                />
              </Panel>
              <Panel title="Agents" meta={`${agents.length} registered`}>
                <GridTable
                  rows={agents}
                  rowKey={(row) => row.id}
                  empty="No shadow agent is registered."
                  columns={[
                    { label: "Agent", cell: (row) => <strong>{row.label}</strong> },
                    { label: "Lifecycle", cell: (row) => shadowBadge(row.text) },
                    { label: "Incidents · coverage", align: "muted", cell: (row) => row.detail ?? "" },
                  ]}
                />
              </Panel>
            </>
          )}
        </>
      )}
      <footer className="workspace-foot">Rendered {formatWitaTimestamp(now.toISOString())} WITA · source research.shadow-health.</footer>
    </main>
  );
}
