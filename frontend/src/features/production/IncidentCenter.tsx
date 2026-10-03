import { useState, type ReactNode } from "react";
import { Notice } from "../../components/Notice";
import { Input } from "@cloudflare/kumo";
import { ArrowClockwise, CaretDown, CaretRight, CheckCircle, Copy, Gear, Info, MagnifyingGlass, WarningCircle, Warning } from "@phosphor-icons/react";
import { getProductionIncidents } from "../../api/client";
import type { IncidentEventView, IncidentSeverity, IncidentView } from "../../api/types";
import { useApi } from "../../api/useApi";
import { Button } from "../../components/Button";
import { FilterSelect, MetricStrip, Panel, StatusBadge, type Tone } from "../../components/primitives";
import { formatWitaTimestamp } from "../../app/time";

const SEVERITY: Record<IncidentSeverity, { tone: Tone; icon: ReactNode }> = {
  INFO: { tone: "info", icon: <Info size={11} weight="bold" /> },
  CONTROL: { tone: "research", icon: <Gear size={11} weight="bold" /> },
  WARN: { tone: "warn", icon: <Warning size={11} weight="bold" /> },
  CRITICAL: { tone: "crit", icon: <WarningCircle size={11} weight="bold" /> },
  HALT: { tone: "crit", icon: <WarningCircle size={11} weight="bold" /> },
};
const DAYS = [
  ["24 hours", 1],
  ["7 days", 7],
  ["30 days", 30],
  ["90 days", 90],
] as const;

const duration = (seconds: number | null) => {
  if (seconds == null) return "—";
  if (seconds < 60) return `${seconds}s`;
  const minutes = Math.floor(seconds / 60);
  if (minutes < 60) return `${minutes}m ${String(seconds % 60).padStart(2, "0")}s`;
  return `${Math.floor(minutes / 60)}h ${String(minutes % 60).padStart(2, "0")}m`;
};
const clock = (iso: string) => formatWitaTimestamp(iso).slice(12);

function Severity({ value }: { value: IncidentSeverity }) {
  const spec = SEVERITY[value];
  return <StatusBadge tone={spec.tone} icon={spec.icon}>{value}</StatusBadge>;
}

function EventRow({ event, incident }: { event: IncidentEventView; incident: IncidentView }) {
  const [open, setOpen] = useState(false);
  const raw = JSON.stringify(event.payload, null, 2);
  return (
    <li className="event-row">
      <Button variant="ghost" type="button" className="event-line" aria-expanded={open} onClick={() => setOpen(!open)}>
        <span className="mono">{clock(event.at)}</span>
        <Severity value={event.severity} />
        <span className="mono muted">{event.subsystem}</span>
        <span>{event.message}</span>
        {open ? <CaretDown size={12} aria-hidden="true" /> : <CaretRight size={12} aria-hidden="true" />}
      </Button>
      {open && (
        <div className="event-detail">
          <pre aria-label={`Raw event for ${incident.id}`}>{raw}</pre>
          <div className="event-actions">
            <Button variant="ghost" type="button" className="link-button" onClick={() => void navigator.clipboard?.writeText(raw)}>
              <Copy size={12} /> Copy event JSON
            </Button>
          </div>
        </div>
      )}
    </li>
  );
}

function IncidentRow({ incident }: { incident: IncidentView }) {
  const [open, setOpen] = useState(false);
  return (
    <li className={`incident-row ${open ? "is-open" : ""}`}>
      <Button variant="ghost" type="button" className="incident-line" aria-expanded={open} onClick={() => setOpen(!open)}>
        {open ? <CaretDown size={12} aria-hidden="true" /> : <CaretRight size={12} aria-hidden="true" />}
        <span className="mono muted">{incident.id}</span>
        <strong>{incident.title}</strong>
        <Severity value={incident.severity} />
        <span className="incident-when">
          {formatWitaTimestamp(incident.started_at).slice(0, 17)} WITA ·{" "}
          {incident.resolved_at ? `resolved in ${duration(incident.duration_seconds)}` : "ongoing"}
        </span>
        {incident.telegram.state !== "NOT_SENT" && (
          <span className="muted" title="Telegram delivery evidence for this incident">
            Telegram {incident.telegram.state === "ACKED" ? `acked by ${incident.telegram.acked_by}` : incident.telegram.state === "ESCALATED" ? `escalated ×${incident.telegram.escalations}` : "sent"}
          </span>
        )}
        {incident.resolved_at ? (
          <StatusBadge tone="good" icon={<CheckCircle size={11} weight="bold" />}>RESOLVED</StatusBadge>
        ) : (
          <StatusBadge tone="crit" icon={<WarningCircle size={11} weight="bold" />}>OPEN</StatusBadge>
        )}
      </Button>
      {open && (
        <ul className="event-list">
          {incident.events.map((event, index) => (
            <EventRow key={`${event.at}-${index}`} event={event} incident={incident} />
          ))}
        </ul>
      )}
    </li>
  );
}

export function IncidentCenter({ now }: { now: Date }) {
  const [days, setDays] = useState(30);
  const [severity, setSeverity] = useState("All");
  const [subsystem, setSubsystem] = useState("All");
  const [query, setQuery] = useState("");
  const state = useApi((signal) => getProductionIncidents(days, signal), [days]);
  const view = state.data?.data;
  const incidents = view?.incidents ?? [];
  const subsystems = ["All", ...Array.from(new Set(incidents.map((i) => i.subsystem))).sort()];
  const needle = query.trim().toLowerCase();
  const rows = incidents.filter(
    (i) =>
      (severity === "All" || i.severity === severity) &&
      (subsystem === "All" || i.subsystem === subsystem) &&
      (!needle || i.id.toLowerCase().includes(needle) || i.title.toLowerCase().includes(needle) || i.events.some((e) => e.message.toLowerCase().includes(needle))),
  );

  return (
    <main className="workspace">
      <header className="page-heading">
        <div>
          <h1>Incident Center</h1>
          <p>Operational conditions this console observed, grouped by incident. Drill from an incident to its events and raw detail.</p>
        </div>
        <div className="heading-tools">
          <Button variant="secondary" size="sm" onClick={state.reload}>
            <ArrowClockwise size={15} /> Refresh
          </Button>
        </div>
      </header>
      <div className="filter-bar" role="search" aria-label="Incident filters">
        <FilterSelect label="Severity" value={severity} options={["All", ...(["HALT", "CRITICAL", "WARN", "CONTROL", "INFO"] as const)]} onChange={setSeverity} />
        <FilterSelect label="Subsystem" value={subsystem} options={subsystems} onChange={setSubsystem} />
        <FilterSelect
          label="Time"
          value={DAYS.find(([, value]) => value === days)?.[0] ?? "30 days"}
          options={DAYS.map(([label]) => label)}
          onChange={(label) => setDays(DAYS.find(([text]) => text === label)?.[1] ?? 30)}
        />
        <label className="filter-search">
          <MagnifyingGlass size={14} aria-hidden="true" />
          <Input type="search" value={query} placeholder="Search incident or event" aria-label="Search incident or event" onChange={(event) => setQuery(event.target.value)} />
        </label>
      </div>
      {state.error && (
        <Notice tone="critical" role="alert">
          <strong>Could not read incidents</strong>
          <p>{state.error}</p>
        </Notice>
      )}
      {view?.evidence.status === "UNAVAILABLE" && (
        <Notice tone="info" role="status">
          <strong>No incident source</strong>
          <p>{(view.evidence.reason ?? "").replaceAll("_", " ")}. Absence of incidents is not shown as "no incidents".</p>
        </Notice>
      )}
      {view && view.evidence.status !== "UNAVAILABLE" && (
        <>
          <MetricStrip
            label="Incident summary"
            items={[
              { label: "Open incidents", value: String(view.open), tone: view.open > 0 ? "crit" : undefined },
              { label: "Last 24 h", value: String(view.last_24h) },
              { label: `Last ${days} days`, value: String(view.window_count) },
              { label: "Median time to resolve", value: duration(view.median_resolve_seconds) },
              { label: "Last HALT", value: view.last_halt_at ? formatWitaTimestamp(view.last_halt_at).slice(0, 10) : "none observed" },
            ]}
          />
          <Panel title="Timeline" meta={view.observed_since ? `observed since ${formatWitaTimestamp(view.observed_since).slice(0, 17)} WITA` : "no observations yet"}>
            {rows.length === 0 ? (
              <div className="panel-body">
                <h3>{incidents.length === 0 ? "No incidents observed" : "No incidents match these filters"}</h3>
                <p>
                  {incidents.length === 0
                    ? "This console has not seen a condition turn on in this window. History starts at its first observation; it is not the account's full past."
                    : "Widen the time range or clear a filter."}
                </p>
              </div>
            ) : (
              <ul className="incident-list">
                {rows.map((incident) => (
                  <IncidentRow key={incident.id} incident={incident} />
                ))}
              </ul>
            )}
          </Panel>
        </>
      )}
      <footer className="workspace-foot">Events are observed by this console, not authored by the Production runtime. Observed {now.toISOString().slice(11, 19)} UTC.</footer>
    </main>
  );
}
