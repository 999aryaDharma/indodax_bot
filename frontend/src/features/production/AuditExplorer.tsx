import { Fragment, useState, type ReactNode } from "react";
import { ArrowClockwise, CaretLeft, CaretRight, CheckCircle, Lock, ShieldCheck, Warning, WarningCircle, XCircle } from "@phosphor-icons/react";
import { getProductionAuditLog } from "../../api/client";
import type { AuditEntryView } from "../../api/types";
import { useApi } from "../../api/useApi";
import { Button } from "../../components/Button";
import { FilterSelect, MetricStrip, Panel, StatusBadge, type Tone } from "../../components/primitives";
import { formatWitaTimestamp } from "../../app/time";

const PAGE = 20;
const WINDOWS = [
  ["Last hour", 1],
  ["Last 24h", 24],
  ["Last 7d", 24 * 7],
  ["Last 30d", 24 * 30],
] as const;

const RESULT: Record<string, { tone: Tone; icon: ReactNode }> = {
  OK: { tone: "good", icon: <CheckCircle size={11} weight="bold" /> },
  WARN: { tone: "warn", icon: <Warning size={11} weight="bold" /> },
  FAILED: { tone: "crit", icon: <XCircle size={11} weight="bold" /> },
  BLOCKED: { tone: "warn", icon: <WarningCircle size={11} weight="bold" /> },
};

function Result({ value }: { value: string }) {
  const spec = RESULT[value] ?? { tone: "neutral" as Tone, icon: null };
  return <StatusBadge tone={spec.tone} icon={spec.icon}>{value}</StatusBadge>;
}

export function AuditExplorer({ now, onNavigate }: { now: Date; onNavigate?: (path: string) => void }) {
  const [hours, setHours] = useState(24);
  const [actor, setActor] = useState("All");
  const [action, setAction] = useState("All");
  const [result, setResult] = useState("All");
  const [offset, setOffset] = useState(0);
  const [openSeq, setOpenSeq] = useState<number | null>(null);
  const state = useApi(
    (signal) =>
      getProductionAuditLog(
        { limit: PAGE, offset, hours, actor: actor === "All" ? undefined : actor, action: action === "All" ? undefined : action, result: result === "All" ? undefined : result },
        signal,
      ),
    [hours, actor, action, result, offset],
  );
  const view = state.data?.data;
  const reset = (apply: () => void) => {
    apply();
    setOffset(0);
    setOpenSeq(null);
  };

  return (
    <main className="workspace">
      <header className="page-heading">
        <div>
          <h1>Logs & Audit</h1>
          <p>Append-only audit record of operator and system actions. Switch to Service logs for diagnostic output.</p>
        </div>
        <div className="heading-tools">
          <FilterSelect
            label="Window"
            value={WINDOWS.find(([, value]) => value === hours)?.[0] ?? "Last 24h"}
            options={WINDOWS.map(([label]) => label)}
            onChange={(label) => reset(() => setHours(WINDOWS.find(([text]) => text === label)?.[1] ?? 24))}
          />
          <Button variant="secondary" size="sm" onClick={state.reload}>
            <ArrowClockwise size={15} /> Refresh
          </Button>
        </div>
      </header>
      <div className="tabs" role="tablist" aria-label="Log type">
        <button type="button" role="tab" aria-selected="true">Audit events</button>
        <button type="button" role="tab" aria-selected="false" onClick={() => onNavigate?.("/system/logs")}>Service logs</button>
      </div>
      {state.error && (
        <div className="read-notice is-critical" role="alert">
          <strong>Could not read the audit log</strong>
          <p>{state.error}</p>
        </div>
      )}
      {view?.evidence.status === "UNAVAILABLE" && (
        <div className="read-notice" role="status">
          <strong>No audit log</strong>
          <p>{(view.evidence.reason ?? "").replaceAll("_", " ")}. The console does not show an empty trail as a clean one.</p>
        </div>
      )}
      {view && view.evidence.status !== "UNAVAILABLE" && (
        <>
          <MetricStrip
            label="Audit summary"
            items={[
              { label: `Entries (${WINDOWS.find(([, value]) => value === hours)?.[0].toLowerCase() ?? `${hours} h`})`, value: view.summary_entries.toLocaleString("en-US") },
              { label: "Operator actions", value: String(view.summary_operator) },
              { label: "System actions", value: view.summary_system.toLocaleString("en-US") },
              { label: "Failed actions", value: String(view.summary_failed), tone: view.summary_failed > 0 ? "crit" : undefined },
              {
                label: "Chain integrity",
                value: (
                  <span className={view.chain_integrity === "VERIFIED" ? "good-text" : view.chain_integrity === "BROKEN" ? "critical-text" : ""}>
                    <ShieldCheck size={14} /> {view.chain_integrity.toLowerCase()}
                  </span>
                ),
                note: view.chain_integrity === "BROKEN" ? `broken at entry ${view.chain_broken_at}` : `${view.chain_checked} entries checked`,
              },
            ]}
          />
          <Panel
            title="Audit log"
            meta="append-only · newest first"
            actions={
              <div className="filter-bar">
                <FilterSelect label="Actor" value={actor} options={["All", ...view.actors]} onChange={(value) => reset(() => setActor(value))} />
                <FilterSelect label="Action" value={action} options={["All", ...view.actions]} onChange={(value) => reset(() => setAction(value))} />
                <FilterSelect label="Result" value={result} options={["All", ...view.results]} onChange={(value) => reset(() => setResult(value))} />
              </div>
            }
          >
            <div className="grid-table-scroll">
              <table className="grid-table">
                <thead>
                  <tr>
                    <th scope="col">Timestamp (WITA)</th>
                    <th scope="col">Actor</th>
                    <th scope="col">Action</th>
                    <th scope="col">Resource</th>
                    <th scope="col">Reason</th>
                    <th scope="col">Result</th>
                  </tr>
                </thead>
                <tbody>
                  {view.entries.length === 0 && (
                    <tr className="empty-row">
                      <td colSpan={6}>No entries match these filters in this window.</td>
                    </tr>
                  )}
                  {view.entries.map((entry: AuditEntryView) => (
                    <Fragment key={entry.seq}>
                      <tr data-clickable="true" aria-selected={openSeq === entry.seq} onClick={() => setOpenSeq(openSeq === entry.seq ? null : entry.seq)}>
                        <td className="mono">{formatWitaTimestamp(entry.at)}</td>
                        <td className={entry.actor_class === "operator" ? undefined : "mono muted"}>{entry.actor}</td>
                        <td className="mono">{entry.action}</td>
                        <td className="mono">{entry.resource}</td>
                        <td>{entry.reason}</td>
                        <td><Result value={entry.result} /></td>
                      </tr>
                      {openSeq === entry.seq && (
                        <tr className="raw-row">
                          <td colSpan={6}>
                            <pre aria-label={`Raw audit entry ${entry.seq}`}>{JSON.stringify(entry, null, 2)}</pre>
                          </td>
                        </tr>
                      )}
                    </Fragment>
                  ))}
                </tbody>
              </table>
            </div>
            <div className="table-note">
              <span>
                Showing {view.entries.length === 0 ? 0 : view.offset + 1}–{view.offset + view.entries.length} of {view.total.toLocaleString("en-US")} entries
              </span>
              <span className="pager">
                <button type="button" className="icon-button" aria-label="Newer entries" disabled={offset === 0} onClick={() => setOffset(Math.max(0, offset - PAGE))}>
                  <CaretLeft size={14} />
                </button>
                <button type="button" className="icon-button" aria-label="Older entries" disabled={offset + PAGE >= view.total} onClick={() => setOffset(offset + PAGE)}>
                  <CaretRight size={14} />
                </button>
              </span>
            </div>
          </Panel>
          <section className="append-only-note">
            <Lock size={16} aria-hidden="true" />
            <div>
              <strong>Append-only record</strong>
              <p>Each entry is hash-chained to the previous one. This console reads and filters the trail but has no control to edit or delete an entry. The chain is an integrity check, not a signature.</p>
            </div>
          </section>
        </>
      )}
      <footer className="workspace-foot">Observed {now.toISOString().slice(11, 19)} UTC.</footer>
    </main>
  );
}
