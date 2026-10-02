import { ArrowClockwise, CheckCircle, Copy, WarningCircle, XCircle } from "@phosphor-icons/react";
import { Notice } from "../../components/Notice";
import { getProductionReleaseDetail } from "../../api/client";
import type { ReleaseCheckView } from "../../api/types";
import { useApi } from "../../api/useApi";
import { Button } from "../../components/Button";
import { GridTable, MetricStrip, Panel, StatusBadge } from "../../components/primitives";
import { formatWitaTimestamp } from "../../app/time";

const short = (hash: string | null) => (hash ? `sha256:${hash.slice(0, 4)}…${hash.slice(-4)}` : "—");

function CheckBadge({ check }: { check: ReleaseCheckView }) {
  return check.status === "PASS" ? (
    <StatusBadge tone="good" icon={<CheckCircle size={11} weight="bold" />}>PASS</StatusBadge>
  ) : check.status === "FAIL" ? (
    <StatusBadge tone="crit" icon={<XCircle size={11} weight="bold" />}>FAIL</StatusBadge>
  ) : (
    <StatusBadge tone="neutral" icon={<WarningCircle size={11} weight="bold" />}>NOT VERIFIED</StatusBadge>
  );
}

export function ReleaseDetails({ now }: { now: Date }) {
  const state = useApi((signal) => getProductionReleaseDetail(signal), []);
  const view = state.data?.data;
  const available = view && view.evidence.status === "AVAILABLE";
  const identity: [string, string | null][] = view
    ? [
        ["release_id", view.release_id],
        ["git_sha", view.git_sha],
        ["candidate_id", view.candidate_id],
        ["strategy", view.strategy],
        ["model", view.model],
        ["config_hash", short(view.config_hash)],
        ["risk_policy", view.risk_policy],
        ["feature_schema", short(view.feature_schema)],
        ["bundle_digest", short(view.bundle_digest)],
        ["host", view.host],
        ["started_at", view.started_at],
      ]
    : [];

  return (
    <main className="workspace">
      <header className="page-heading">
        <div>
          <h1>Release Details</h1>
          <p>Immutable identity of the running build, read from the release bundle and re-verified against the files on disk at every read.</p>
        </div>
        <div className="heading-tools">
          {view?.release_id && (
            <Button variant="secondary" size="sm" onClick={() => void navigator.clipboard?.writeText(view.release_id ?? "")}>
              <Copy size={14} /> Copy release ID
            </Button>
          )}
          <Button variant="secondary" size="sm" onClick={state.reload}>
            <ArrowClockwise size={15} /> Re-verify now
          </Button>
        </div>
      </header>
      {state.error && (
        <Notice tone="critical" role="alert">
          <strong>Could not read the release</strong>
          <p>{state.error}</p>
        </Notice>
      )}
      {view && !available && (
        <Notice tone="info" role="status">
          <strong>No release identity</strong>
          <p>{(view.evidence.reason ?? "").replaceAll("_", " ")}. Nothing is shown as verified without a bundle to verify.</p>
        </Notice>
      )}
      {view && available && (
        <>
          <MetricStrip
            label="Release summary"
            items={[
              { label: "Release", value: view.release_id ?? "—" },
              { label: "Git commit", value: view.git_sha ? view.git_sha.slice(0, 10) : "—" },
              { label: "Candidate", value: view.candidate_id ?? "—" },
              { label: "Execution mode", value: view.mode ?? "UNAVAILABLE" },
              { label: "Verification", value: view.verified === true ? "VERIFIED" : view.verified === false ? "FAILED" : "INCOMPLETE", tone: view.verified === true ? "good" : view.verified === false ? "crit" : undefined, note: view.verified === null ? "some payloads not available" : undefined },
            ]}
          />
          <div className="risk-mid">
            <Panel title="Current runtime" meta="immutable · read from the release bundle">
              <dl className="kv-rows">
                {identity.map(([key, value]) => (
                  <div key={key}>
                    <dt>{key}</dt>
                    <dd title={value ?? "UNAVAILABLE"}>{value ?? "UNAVAILABLE"}</dd>
                  </div>
                ))}
              </dl>
            </Panel>
            <Panel title="Runtime verification" meta="recomputed on every read">
              <ul className="check-list">
                {view.checks.map((check) => (
                  <li key={check.key}>
                    <span>
                      <strong>{check.label}</strong>
                      <small>{check.detail}</small>
                    </span>
                    <CheckBadge check={check} />
                  </li>
                ))}
              </ul>
              <p className="panel-note panel-note--pad">
                Hashes are content-integrity checks, not signatures. A failed check is reported here and never auto-repaired.
                {view.packaged_at ? ` Packaged ${formatWitaTimestamp(view.packaged_at)} WITA by ${view.author ?? "unknown"}.` : ""}
              </p>
            </Panel>
          </div>
          <Panel title="Release lineage" meta={`previous ${Math.max(view.lineage.length - 1, 0)} releases`}>
            <GridTable
              rows={view.lineage}
              rowKey={(row) => row.release}
              empty="No lineage recorded for this release."
              rowClass={(row) => (row.release === view.release_id ? "is-current" : undefined)}
              columns={[
                { label: "Release", cell: (row) => <strong>{row.release}</strong> },
                { label: "Git", align: "mono", cell: (row) => row.git ?? "—" },
                { label: "Candidate", align: "mono", cell: (row) => row.candidate ?? "—" },
                { label: "Deployed (WITA)", align: "mono", cell: (row) => row.deployed_at ?? "—" },
                { label: "Mode", cell: (row) => (row.mode ? <StatusBadge tone="info">{row.mode}</StatusBadge> : "—") },
                { label: "Note", cell: (row) => row.note ?? "" },
              ]}
            />
          </Panel>
        </>
      )}
      <footer className="workspace-foot">Observed {now.toISOString().slice(11, 19)} UTC.</footer>
    </main>
  );
}
