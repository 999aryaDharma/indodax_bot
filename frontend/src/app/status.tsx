import { useEffect, useState } from "react";
import { CheckCircle, Eye, WarningCircle } from "@phosphor-icons/react";
import { getProductionOverview, getProductionReconciliation, getProductionRisk } from "../api/client";
import type { ProductionOverview, ReconciliationView, RiskView } from "../api/types";
import { formatAge, formatWitaTimestamp } from "./time";

const POLL_MS = 15000;

export type ProductionStatus = {
  overview: ProductionOverview | null;
  reconciliation: ReconciliationView | null;
  risk: RiskView | null;
  observedAt: Date | null;
};

const EMPTY: ProductionStatus = { overview: null, reconciliation: null, risk: null, observedAt: null };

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
      const [overview, reconciliation, risk] = await Promise.allSettled([
        getProductionOverview(controller.signal),
        getProductionReconciliation(controller.signal),
        getProductionRisk(controller.signal),
      ]);
      if (controller.signal.aborted) return;
      setStatus((current) => ({
        overview: overview.status === "fulfilled" ? overview.value.data : current.overview,
        reconciliation: reconciliation.status === "fulfilled" ? reconciliation.value.data : current.reconciliation,
        risk: risk.status === "fulfilled" ? risk.value.data : current.risk,
        observedAt: new Date(),
      }));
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
  level: "critical" | "warning";
  title: string;
  message: string;
  detail: string;
  action: { label: string; path: string };
} | null;

/** Highest-priority condition first (DESIGN.md §12). Unknown inputs never produce a banner. */
export function safetyState(status: ProductionStatus): SafetyState {
  const { overview, reconciliation, risk } = status;
  if (risk?.kill_switch_active === true)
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
  if (overview?.risk_status === "CRITICAL")
    return {
      level: "warning",
      title: "RISK LIMIT BREACH",
      message: "An observed utilization is at or over its policy limit.",
      detail: "The Production risk engine enforces limits; this console only reports them.",
      action: { label: "Inspect risk", path: "/production/risk" },
    };
  return null;
}

export function SafetyBanner({ state, onNavigate }: { state: SafetyState; onNavigate: (path: string) => void }) {
  if (!state) return null;
  return (
    <section className={`safety-banner ${state.level === "critical" ? "is-critical" : "is-warning"} global-safety`} role="alert">
      <WarningCircle size={22} weight="bold" aria-hidden="true" />
      <div>
        <strong>{state.title}</strong>
        <span> {state.message}</span>
        <p>{state.detail}</p>
      </div>
      <button type="button" className="console-button console-button--sm" onClick={() => onNavigate(state.action.path)}>
        {state.action.label}
      </button>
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
        {failed ? <WarningCircle size={13} weight="bold" aria-hidden="true" /> : <CheckCircle size={13} aria-hidden="true" />}
        {failed ? "Recon failed " : healthy ? "Recon " : "Recon unavailable"}
        {rec?.evidence.source_updated_at && (healthy || failed) ? formatAge(rec.evidence.source_updated_at, now) : ""}
      </span>
    </>
  );
}
