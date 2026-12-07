import { useState } from "react";
import { Table } from "@cloudflare/kumo";
import { Notice } from "../../components/Notice";
import { ArrowClockwise, CheckCircle, Clock, GitCommit, Timer, WarningCircle } from "@phosphor-icons/react";
import { getProductionReconciliationDetail } from "../../api/client";
import type { ReconCheckView, ReconDetailView } from "../../api/types";
import { useApi } from "../../api/useApi";
import { Button } from "../../components/Button";
import { Panel, Segmented, StatusBadge } from "../../components/primitives";
import { formatAge, formatWitaClock, formatWitaTimestamp } from "../../app/time";

const resultBadge = (result: string) =>
  result === "MATCH" ? (
    <StatusBadge tone="good" icon={<CheckCircle size={11} weight="bold" />}>MATCH</StatusBadge>
  ) : result === "MISMATCH" ? (
    <StatusBadge tone="crit" icon={<WarningCircle size={11} weight="bold" />}>MISMATCH</StatusBadge>
  ) : (
    <StatusBadge tone="neutral">UNAVAILABLE</StatusBadge>
  );

function DurationBars({ runs }: { runs: ReconDetailView["runs"] }) {
  const ordered = [...runs].reverse();
  const peak = Math.max(...ordered.map((run) => run.duration_ms), 1);
  return (
    <div className="duration-bars" role="img" aria-label={`Duration of the last ${ordered.length} runs, up to ${peak} ms`}>
      {ordered.map((run) => (
        <i
          key={run.revision}
          className={run.result === "MATCH" ? undefined : run.result === "MISMATCH" ? "is-fail" : "is-unavailable"}
          style={{ height: `${Math.max(8, (run.duration_ms / peak) * 100)}%` }}
          title={`rev ${run.revision} · ${run.duration_ms} ms · ${run.result}`}
        />
      ))}
    </div>
  );
}

function Summary({ detail, now }: { detail: ReconDetailView; now: Date }) {
  const failing = detail.result === "MISMATCH";
  return (
    <section className="summary-strip" aria-label="Reconciliation summary">
      <div>
        <span>Reconciliation</span>
        <strong className={failing ? "critical-text" : detail.result === "MATCH" ? "good-text" : ""}>
          {detail.result === "MATCH" ? "HEALTHY" : detail.result === "MISMATCH" ? "MISMATCH" : "UNAVAILABLE"}
        </strong>
      </div>
      <div>
        <span>Action taken</span>
        <strong title="This console observes only; any halt is the Production reconciler's action">— none (observer)</strong>
      </div>
      <div>
        <span>Last completed</span>
        <strong><Clock size={13} /> {detail.last_run_at ? formatAge(detail.last_run_at, now) : "—"}</strong>
      </div>
      <div>
        <span>Cursor</span>
        <strong><GitCommit size={13} /> {detail.revision != null ? `revision ${detail.revision}` : "—"}</strong>
      </div>
      <div>
        <span>Duration</span>
        <strong><Timer size={13} /> {detail.duration_ms != null ? `${detail.duration_ms} ms` : "—"}</strong>
      </div>
      <div>
        <span>Consecutive OK</span>
        <strong>{detail.consecutive_ok ?? "—"}</strong>
      </div>
    </section>
  );
}

export function ReconciliationMonitor({ now }: { now: Date }) {
  const detailState = useApi((signal) => getProductionReconciliationDetail(signal), []);
  const [view, setView] = useState<"live" | "history">("live");
  const detail = detailState.data?.data;
  const failing = detail?.result === "MISMATCH";
  const mismatched = detail?.checks.filter((check) => check.result === "MISMATCH") ?? [];
  const runs = detail?.runs ?? [];

  return (
    <main className="workspace">
      {failing && (
        <section className="safety-banner is-critical" role="alert">
          <WarningCircle size={22} weight="bold" aria-hidden="true" />
          <div>
            <strong>RECONCILIATION MISMATCH</strong>
            <span> The console observed a difference between the internal ledger and the venue.</span>
            <p>
              {mismatched.map((check) => check.label).join(", ")} · observed{" "}
              {detail?.last_run_at ? `${formatWitaTimestamp(detail.last_run_at)} WITA` : "—"} · last healthy{" "}
              {detail?.last_healthy_at ? `${formatWitaTimestamp(detail.last_healthy_at)} WITA` : "UNAVAILABLE"}
            </p>
            <p>New order submission is blocked by the Production reconciler, not by this console. Existing venue orders have not been modified.</p>
          </div>
        </section>
      )}
      <header className="page-heading">
        <div>
          <h1>Reconciliation</h1>
          <p>Internal ledger compared against the Indodax private API. The reconciler service is the authority; this view reports what the console observed.</p>
        </div>
        <div className="heading-tools">
          {detail?.cadence_seconds != null && <span className="panel__meta">cadence {detail.cadence_seconds} s</span>}
          <Segmented
            label="Run list"
            value={view}
            onChange={setView}
            options={[
              { value: "live", label: "Live" },
              { value: "history", label: "History" },
            ]}
          />
          <Button variant="secondary" size="sm" onClick={detailState.reload}>
            <ArrowClockwise size={15} /> Refresh
          </Button>
        </div>
      </header>

      {detailState.error && (
        <Notice tone="critical" role="alert">
          <strong>Could not read reconciliation</strong>
          <p>{detailState.error}</p>
        </Notice>
      )}
      {detail && detail.evidence.status === "UNAVAILABLE" && (
        <Notice tone="info" role="status">
          <strong>No comparison available</strong>
          <p>
            {(detail.evidence.reason ?? "UNKNOWN").replaceAll("_", " ")}. UNAVAILABLE is not a match: nothing is shown as reconciled until a ledger and the venue were compared.
          </p>
        </Notice>
      )}
      {detail && (detail.revision != null || detail.last_run_at != null) && <Summary detail={detail} now={now} />}

      {detail && detail.checks.length > 0 && (
        <Panel title="Internal vs Venue" meta={`${detail.checks.length} checks · ${mismatched.length} deltas`}>
          <Table className="grid-table">
            <Table.Header>
              <Table.Row>
                <Table.Head>Check</Table.Head>
                <Table.Head className="num">Internal</Table.Head>
                <Table.Head className="num">Venue</Table.Head>
                <Table.Head className="num">Delta</Table.Head>
                <Table.Head>Result</Table.Head>
              </Table.Row>
            </Table.Header>
            <Table.Body>
              {detail.checks.map((check: ReconCheckView) => (
                <Table.Row key={check.key} className={check.result === "MISMATCH" ? "is-unknown" : undefined}>
                  <Table.Cell>{check.label}</Table.Cell>
                  <Table.Cell className="num">{check.internal ?? "—"}</Table.Cell>
                  <Table.Cell className="num">{check.venue ?? "—"}</Table.Cell>
                  <Table.Cell className={`num ${check.result === "MISMATCH" ? "critical-text" : ""}`}>{check.delta ?? "—"}</Table.Cell>
                  <Table.Cell>{resultBadge(check.result)}</Table.Cell>
                </Table.Row>
              ))}
            </Table.Body>
          </Table>
          {mismatched.length > 0 && (
            <p className="panel-note">
              Only mismatched rows are flagged. No automatic correction is offered: ledger changes require a separate, audited backend procedure.
            </p>
          )}
        </Panel>
      )}

      {runs.length > 0 && (
        <div className="risk-mid">
          <Panel
            title={`Duration · last ${runs.length} runs`}
            meta={detail?.duration_p95_ms != null ? `p95 ${detail.duration_p95_ms} ms · max ${detail.duration_max_ms} ms` : undefined}
          >
            <div className="panel-body">
              <DurationBars runs={runs} />
              <div className="bars-axis">
                <span>{formatWitaClock(new Date(runs[runs.length - 1].at)).slice(0, 8)}</span>
                <span>{formatWitaClock(new Date(runs[0].at)).slice(0, 8)}</span>
              </div>
            </div>
          </Panel>
          <Panel title="Recent runs">
            <Table className="grid-table">
              <Table.Header>
                <Table.Row>
                  <Table.Head>Time (WITA)</Table.Head>
                  <Table.Head className="num">Revision</Table.Head>
                  <Table.Head className="num">Duration</Table.Head>
                  <Table.Head>Result</Table.Head>
                  <Table.Head>Deltas</Table.Head>
                </Table.Row>
              </Table.Header>
              <Table.Body>
                {(view === "live" ? runs.slice(0, 5) : runs).map((run) => (
                  <Table.Row key={run.revision}>
                    <Table.Cell className="mono">{formatWitaClock(new Date(run.at))}</Table.Cell>
                    <Table.Cell className="num">{run.revision}</Table.Cell>
                    <Table.Cell className="num">{run.duration_ms} ms</Table.Cell>
                    <Table.Cell>{resultBadge(run.result)}</Table.Cell>
                    <Table.Cell className={run.deltas.length ? "critical-text" : "muted"}>{run.deltas.length ? run.deltas.join(", ") : run.reason ? run.reason.replaceAll("_", " ") : "0"}</Table.Cell>
                  </Table.Row>
                ))}
              </Table.Body>
            </Table>
          </Panel>
        </div>
      )}
      <footer className="workspace-foot">
        Observed by this console (read-only). The Production reconciler remains the authority and owns any halt.
      </footer>
    </main>
  );
}
