import { useEffect, useState } from "react";
import { CheckCircle, Eye, Question, WarningCircle } from "@phosphor-icons/react";
import { Button } from "../components/Button";
import { getProductionCommandState, getProductionOverview, getProductionReconciliation, getProductionRisk } from "../api/client";
import type { CommandStateView, ProductionOverview, ReconciliationView, RiskView } from "../api/types";
import { formatAge, formatWitaTimestamp } from "./time";

const POLL_MS = 15000;
/** After this many failed polls in a row, old values are dropped and the banner says STALE. */
export const STALE_AFTER_FAILURES = 2;

export type ProductionStatus = {
  overview: ProductionOverview | null;
  reconciliation: ReconciliationView | null;
  risk: RiskView | null;
  command?: CommandStateView | null;
  /** Time of the last poll in which every read succeeded (never "now" on a failure). */
  observedAt: Date | null;
  /** Consecutive polls with at least one failed read. */
  failures?: number;
};

const EMPTY: ProductionStatus = { overview: null, reconciliation: null, risk: null, command: null, observedAt: null, failures: 0 };

/** Cross-page Production status for the context bar and safety banner. Silent on failure. */
export function useProductionStatus(enabled: boolean): ProductionStatus {
  const [status, setStatus] = useState<ProductionStatus>(EMPTY);
  useEffect(() => {
    if (!enabled) {
      setStatus(EMPTY);
      return;
    }
    const controller = new AbortController();
    const poll = async () => {
      const [overview, reconciliation, risk, command] = await Promise.allSettled([
        getProductionOverview(controller.signal),
        getProductionReconciliation(controller.signal),
        getProductionRisk(controller.signal),
        getProductionCommandState(controller.signal),
      ]);
      if (controller.signal.aborted) return;
      const allRead = [overview, reconciliation, risk, command].every((r) => r.status === "fulfilled");
      setStatus((current) => {
        const failures = allRead ? 0 : (current.failures ?? 0) + 1;
        const keep = failures < STALE_AFTER_FAILURES; // one blip keeps the last values; two drop them
        const pick = <T,>(result: PromiseSettledResult<{ data: T }>, old: T | null | undefined): T | null =>
          result.status === "fulfilled" ? result.value.data : keep ? old ?? null : null;
        return {
          overview: pick(overview, current.overview),
          reconciliation: pick(reconciliation, current.reconciliation),
          risk: pick(risk, current.risk),
          command: pick(command, current.command),
          observedAt: allRead ? new Date() : current.observedAt,
          failures,
        };
      });
    };
    void poll();
    const timer = window.setInterval(() => void poll(), POLL_MS);
    return () => {
      controller.abort();
      window.clearInterval(timer);
    };
  }, [enabled]);
  return status;
}

export type SafetyState = {
  level: "critical" | "warning" | "recovery";
  title: string;
  message: string;
  detail: string;
  action: { label: string; path: string };
} | null;

/** Highest-priority condition first (DESIGN.md §12): CRITICAL > HALTED > UNKNOWN > RECON MISMATCH >
 * STALE > RISK > RECOVERY > PAUSED. Unknown inputs never produce a banner, except unreadable status. */
export function safetyState(status: ProductionStatus, now: Date = new Date()): SafetyState {
  const { overview, reconciliation, risk, command } = status;
  if (risk?.kill_switch_active === true || command?.kill_switch_active === true)
    return {
      level: "critical",
      title: "HALTED",
      message: "The kill switch is armed. New order submission is blocked.",
      detail: "Existing venue orders have not been modified. Reset is a guarded workflow.",
      action: { label: "Open guarded controls", path: "/production/operations" },
    };
  if (overview?.mode === "HALTED" || risk?.status === "HALTED")
    return {
      level: "critical",
      title: "HALTED",
      message: "Production reports a halted state. New order submission is disabled.",
      detail: "Inspect the risk state for the reason.",
      action: { label: "Inspect risk", path: "/production/risk" },
    };
  if ((overview?.unknown_orders_count ?? 0) > 0)
    return {
      level: "critical",
      title: "UNKNOWN ORDER STATE",
      message: `${overview?.unknown_orders_count} order(s) have unresolved venue truth.`,
      detail: "Financial state is unknown until the OMS resolves them.",
      action: { label: "Inspect orders", path: "/production/orders" },
    };
  if (reconciliation?.evidence.status === "AVAILABLE" && (reconciliation.healthy === false || (reconciliation.mismatch_count ?? 0) > 0))
    return {
      level: "critical",
      title: "RECONCILIATION MISMATCH",
      message: "The internal ledger and the venue disagree.",
      detail: `${reconciliation.mismatch_count ?? "?"} mismatch(es) · observed ${reconciliation.evidence.source_updated_at ? `${formatWitaTimestamp(reconciliation.evidence.source_updated_at)} WITA` : "time unavailable"}`,
      action: { label: "Inspect reconciliation", path: "/production/reconciliation" },
    };
  if ((status.failures ?? 0) >= STALE_AFTER_FAILURES)
    return {
      level: "warning",
      title: "STATUS STALE",
      message: "The console cannot read Production status; values are hidden instead of shown as current.",
      detail: status.observedAt
        ? `Last successful read ${formatWitaTimestamp(status.observedAt.toISOString())} WITA (${formatAge(status.observedAt.toISOString(), now)}).`
        : "No successful read since this page opened.",
      action: { label: "Open Operations", path: "/production/operations" },
    };
  if (overview?.risk_status === "CRITICAL")
    return {
      level: "warning",
      title: "RISK LIMIT BREACH",
      message: "An observed utilization is at or over its policy limit.",
      detail: "The Production risk engine enforces limits; this console only reports them.",
      action: { label: "Inspect risk", path: "/production/risk" },
    };
  if (overview?.mode === "RECOVERY")
    return {
      level: "recovery",
      title: "RECOVERY",
      message: "Production restarted into RECOVERY. No new orders until an operator resumes.",
      detail: "Resume checks reconciliation, UNKNOWN orders, the kill switch and the release first.",
      action: { label: "Go to Resume", path: "/production/operations" },
    };
  if (command?.entries_paused === true)
    return {
      level: "warning",
      title: "ENTRIES PAUSED",
      message: "New entries are paused. Open positions and their stop/target exits stay active.",
      detail: "Resume is a guarded workflow on the Operations page.",
      action: { label: "Go to Resume", path: "/production/operations" },
    };
  return null;
}

export function SafetyBanner({ state, onNavigate }: { state: SafetyState; onNavigate: (path: string) => void }) {
  if (!state) return null;
  return (
    <section className={`safety-banner is-${state.level} global-safety`} role={state.level === "critical" ? "alert" : "status"}>
      <WarningCircle size={22} weight="bold" aria-hidden="true" />
      <div>
        <strong>{state.title}</strong>
        <span> {state.message}</span>
        <p>{state.detail}</p>
      </div>
      <Button size="sm" onClick={() => onNavigate(state.action.path)}>
        {state.action.label}
      </Button>
    </section>
  );
}

/** Mode badge and reconciliation age for the context bar (DESIGN.md §5). */
export function ContextStatus({ status, now }: { status: ProductionStatus; now: Date }) {
  const mode = status.overview?.mode ?? null;
  const rec = status.reconciliation;
  const healthy = rec?.evidence.status === "AVAILABLE" && rec.healthy === true;
  const failed = rec?.evidence.status === "AVAILABLE" && rec.healthy === false;
  return (
    <>
      <span className="environment-badge" title="Execution mode reported by Production">
        <Eye size={12} aria-hidden="true" /> {mode ?? "MODE UNAVAILABLE"}
      </span>
      <span className={`recon-pill ${failed ? "is-failed" : healthy ? "is-ok" : ""}`} title="Reconciliation observed by the console">
        {failed ? <WarningCircle size={13} weight="bold" aria-hidden="true" /> : healthy ? <CheckCircle size={13} aria-hidden="true" /> : <Question size={13} aria-hidden="true" />}
        {failed ? "Recon failed " : healthy ? "Recon " : "Recon unavailable"}
        {rec?.evidence.source_updated_at && (healthy || failed) ? formatAge(rec.evidence.source_updated_at, now) : ""}
      </span>
    </>
  );
}
