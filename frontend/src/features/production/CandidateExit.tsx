import { useState } from "react";
import { formatAmount } from "../../lib/format";
import { Input, InputArea } from "@cloudflare/kumo";
import { ArrowClockwise } from "@phosphor-icons/react";
import {
  getProductionOverview,
  getProductionPositions,
  getProductionReconciliation,
  getProductionReleaseDetail,
  getProductionRisk,
  getProductionValuation,
} from "../../api/client";
import { useApi } from "../../api/useApi";
import { formatAge } from "../../app/time";
import { Button } from "../../components/Button";
import { Notice } from "../../components/Notice";
import { GridTable, MetricStrip, Panel, StatusBadge } from "../../components/primitives";

const pair = (value: string) => value.toUpperCase().replace("_", "/");
const idr = (value: number) => formatAmount(value);

type Check = { label: string; state: "PASS" | "FAIL" | "UNAVAILABLE"; detail: string };

/**
 * Candidate Exit (frame 40), read-only: the drain plan and the evidence an exit requires.
 * Exiting is a production mutation, so this page never sends one; the guarded drain workflow in
 * Operations is the only place that does, and it keeps its own confirmation and audit.
 */
export function CandidateExit({ now, onNavigate }: { now: Date; onNavigate?: (path: string) => void }) {
  const release = useApi((signal) => getProductionReleaseDetail(signal), []);
  const positions = useApi((signal) => getProductionPositions(signal), []);
  const valuation = useApi((signal) => getProductionValuation(signal), []);
  const reconciliation = useApi((signal) => getProductionReconciliation(signal), []);
  const overview = useApi((signal) => getProductionOverview(signal), []);
  const risk = useApi((signal) => getProductionRisk(signal), []);
  const [reason, setReason] = useState("");
  const [typed, setTyped] = useState("");
  const reloadAll = () => [release, positions, valuation, reconciliation, overview, risk].forEach((state) => state.reload());

  const detail = release.data?.data;
  const candidate = detail?.candidate_id ?? null;
  const phrase = candidate ? `EXIT ${candidate}` : "";
  const marks = new Map(
    (valuation.data?.data.evidence.status === "AVAILABLE" ? valuation.data.data.assets : []).map((asset) => [asset.currency, asset.mark_price == null ? null : Number(asset.mark_price)]),
  );
  const plan = (positions.data?.data.data ?? [])
    .map((position) => {
      const qty = Number(position.base_qty);
      const mark = marks.get(position.pair.split("_")[0]) ?? null;
      return { pair: position.pair, base: position.pair.split("_")[0].toUpperCase(), qty, estimate: mark == null ? null : qty * mark };
    })
    .filter((row) => row.qty > 0);
  const priced = plan.filter((row) => row.estimate != null);
  const total = priced.reduce((sum, row) => sum + (row.estimate ?? 0), 0);

  const recon = reconciliation.data?.data;
  const unknown = overview.data?.data.unknown_orders_count ?? null;
  const market = overview.data?.data.market_health;
  const riskView = risk.data?.data;
  const checks: Check[] = [
    {
      label: "Reconciliation healthy",
      state: !recon || recon.healthy === null ? "UNAVAILABLE" : recon.healthy ? "PASS" : "FAIL",
      detail: recon?.evidence.as_of ? formatAge(recon.evidence.as_of, now) : "no reconciliation reading",
    },
    { label: "UNKNOWN orders", state: unknown === null ? "UNAVAILABLE" : unknown === 0 ? "PASS" : "FAIL", detail: unknown === null ? "not reported" : String(unknown) },
    {
      label: "Market data healthy",
      state: !market || market === "UNKNOWN" ? "UNAVAILABLE" : market === "HEALTHY" ? "PASS" : "FAIL",
      detail: market ?? "not reported",
    },
    {
      label: "Risk state recovered",
      state: !riskView || riskView.kill_switch_active === null ? "UNAVAILABLE" : riskView.kill_switch_active ? "FAIL" : "PASS",
      detail: riskView ? (riskView.kill_switch_active ? "kill switch active" : "kill switch disarmed") : "not reported",
    },
  ];
  const satisfied = checks.every((check) => check.state === "PASS");
  const confirmed = phrase !== "" && typed === phrase;

  return (
    <main className="workspace">
      <header className="page-heading">
        <div>
          <h1>Candidate exit</h1>
          <p>
            {candidate ? `Drain ${candidate} from ${detail?.release_id ?? "the release"}. ` : "No candidate is bound to the running release. "}
            Exiting keeps the candidate, its evidence and its audit history.
          </p>
        </div>
        <div className="heading-tools">
          <Button size="sm" onClick={reloadAll}>
            <ArrowClockwise size={15} /> Refresh
          </Button>
        </div>
      </header>
      <Notice tone="info" role="note">
        <strong>Read-only plan.</strong>
        <p>Exit is a production mutation and is refused while any required evidence is unsatisfied. This page prepares the plan; the guarded drain workflow in Operations performs it, with its own confirmation and audit record.</p>
      </Notice>
      <MetricStrip
        label="Candidate exit context"
        items={[
          { label: "Release", value: detail?.release_id ?? "UNAVAILABLE" },
          { label: "Candidate", value: candidate ?? "UNAVAILABLE" },
          { label: "Strategy", value: detail?.strategy ?? "UNAVAILABLE" },
          { label: "Forward evidence", value: "UNAVAILABLE", note: "Production holds no forward-evidence record" },
        ]}
      />
      <Panel title="Drain plan" meta="positions the exit would close">
        <GridTable
          rows={plan}
          rowKey={(row) => row.pair}
          empty="No open position: nothing to drain."
          columns={[
            { label: "Pair", align: "mono", cell: (row) => pair(row.pair) },
            { label: "Quantity", align: "num", cell: (row) => `${row.qty} ${row.base}` },
            { label: "Estimate (IDR)", align: "num", cell: (row) => (row.estimate == null ? "UNAVAILABLE" : idr(row.estimate)) },
            { label: "Fee", align: "num", cell: () => "UNAVAILABLE" },
          ]}
        />
        <p className="panel-note panel-note--pad">
          Estimates use the latest mark and are not a fill price. The fee column is UNAVAILABLE because no venue fee schedule is read by this console; the ledger settles the final cost.
          {priced.length > 0 && ` Priced total: Rp ${idr(total)}${priced.length < plan.length ? " (excludes unpriced pairs)" : ""}.`}
        </p>
      </Panel>
      <Panel title="Required evidence" meta={satisfied ? "all satisfied" : "exit refused while unsatisfied"}>
        <GridTable
          rows={checks}
          rowKey={(check) => check.label}
          empty=""
          columns={[
            { label: "Evidence", cell: (check) => check.label },
            { label: "State", cell: (check) => <StatusBadge tone={check.state === "PASS" ? "good" : check.state === "FAIL" ? "crit" : "warn"}>{check.state}</StatusBadge> },
            { label: "Reading", align: "muted", cell: (check) => check.detail },
          ]}
        />
      </Panel>
      <Panel title="Reason and confirmation" meta="recorded with actor, reason and correlation ID by the guarded workflow">
        <InputArea label="Reason" value={reason} rows={2} onChange={(event) => setReason(event.target.value)} placeholder="Why is this candidate leaving the release?" />
        <Input label={phrase ? `Type ${phrase} to confirm` : "Confirmation phrase"} value={typed} disabled={!candidate} onChange={(event) => setTyped(event.target.value)} placeholder={phrase || "No candidate bound"} />
        <div className="action-bar">
          <StatusBadge tone={confirmed ? "good" : "neutral"}>{confirmed ? "CONFIRMATION MATCHES" : "NOT CONFIRMED"}</StatusBadge>
          <Button variant="primary" size="sm" disabled={!satisfied || !confirmed || reason.trim() === ""} onClick={() => onNavigate?.("/production/operations")}>
            Continue in guarded Operations
          </Button>
        </div>
      </Panel>
    </main>
  );
}
