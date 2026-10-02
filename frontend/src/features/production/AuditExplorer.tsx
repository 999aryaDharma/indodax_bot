import { Fragment, useState, type ReactNode } from "react";
import { Table } from "@cloudflare/kumo";
import { Notice } from "../../components/Notice";
import { ArrowClockwise, CaretLeft, CaretRight, CheckCircle, Lock, ShieldCheck, Warning, WarningCircle, XCircle } from "@phosphor-icons/react";
import { getProductionAuditLog } from "../../api/client";
import type { AuditEntryView } from "../../api/types";
import { useApi } from "../../api/useApi";
import { Button } from "../../components/Button";
import { FilterSelect, IconButton, MetricStrip, Panel, StatusBadge, TabStrip, type Tone } from "../../components/primitives";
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
      <TabStrip label="Log type" value="audit" options={[{ value: "audit", label: "Audit events" }, { value: "logs", label: "Service logs" }]} onChange={(next) => { if (next === "logs") onNavigate?.("/system/logs"); }} />
      {state.error && (
        <Notice tone="critical" role="alert">
          <strong>Could not read the audit log</strong>
          <p>{state.error}</p>
        </Notice>
      )}
      {view?.evidence.status === "UNAVAILABLE" && (
        <Notice tone="info" role="status">
          <strong>No audit log</strong>
          <p>{(view.evidence.reason ?? "").replaceAll("_", " ")}. The console does not show an empty trail as a clean one.</p>
        </Notice>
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
              <Table className="grid-table">
                <Table.Header>
                  <Table.Row>
                    <Table.Head>Timestamp (WITA)</Table.Head>
                    <Table.Head>Actor</Table.Head>
                    <Table.Head>Action</Table.Head>
                    <Table.Head>Resource</Table.Head>
                    <Table.Head>Reason</Table.Head>
                    <Table.Head>Result</Table.Head>
                  </Table.Row>
                </Table.Header>
                <Table.Body>
                  {view.entries.length === 0 && (
                    <Table.Row className="empty-row">
                      <Table.Cell colSpan={6}>No entries match these filters in this window.</Table.Cell>
                    </Table.Row>
                  )}
                  {view.entries.map((entry: AuditEntryView) => (
                    <Fragment key={entry.seq}>
                      <Table.Row data-clickable="true" aria-selected={openSeq === entry.seq} onClick={() => setOpenSeq(openSeq === entry.seq ? null : entry.seq)}>
                        <Table.Cell className="mono">{formatWitaTimestamp(entry.at)}</Table.Cell>
                        <Table.Cell className={entry.actor_class === "operator" ? undefined : "mono muted"}>{entry.actor}</Table.Cell>
                        <Table.Cell className="mono">{entry.action}</Table.Cell>
                        <Table.Cell className="mono">{entry.resource}</Table.Cell>
                        <Table.Cell>{entry.reason}</Table.Cell>
                        <Table.Cell><Result value={entry.result} /></Table.Cell>
                      </Table.Row>
                      {openSeq === entry.seq && (
                        <Table.Row className="raw-row">
                          <Table.Cell colSpan={6}>
                            <pre aria-label={`Raw audit entry ${entry.seq}`}>{JSON.stringify(entry, null, 2)}</pre>
                          </Table.Cell>
                        </Table.Row>
                      )}
                    </Fragment>
                  ))}
                </Table.Body>
              </Table>
            </div>
            <div className="table-note">
              <span>
                Showing {view.entries.length === 0 ? 0 : view.offset + 1}–{view.offset + view.entries.length} of {view.total.toLocaleString("en-US")} entries
              </span>
              <span className="pager">
                <IconButton label="Newer entries" disabled={offset === 0} onClick={() => setOffset(Math.max(0, offset - PAGE))}>
                  <CaretLeft size={14} />
                </IconButton>
                <IconButton label="Older entries" disabled={offset + PAGE >= view.total} onClick={() => setOffset(offset + PAGE)}>
                  <CaretRight size={14} />
                </IconButton>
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
