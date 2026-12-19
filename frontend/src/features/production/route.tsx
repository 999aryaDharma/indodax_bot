import { useCallback, useEffect, useRef, useState } from "react";
import { ControlPlaneError, getProductionAudit, getProductionFillsPage, getProductionOrdersPage, getProductionOverview, getProductionPortfolio, getProductionPositions, getProductionReconciliation, getProductionRelease, getProductionRisk } from "../../api/client";
import type { ApiEnvelope, AuditView, FillsView, OrdersView, PortfolioView, PositionsView, ProductionOverview, ReconciliationView, ReleaseView, RiskView } from "../../api/types";
import { capabilityState } from "../../app/context";
import { useControlState } from "./controlState";
import { RiskMonitor } from "./RiskMonitor";
import { ReconciliationMonitor } from "./ReconciliationMonitor";
import { PositionsMonitor } from "./PositionsMonitor";
import { PortfolioMonitor } from "./PortfolioMonitor";
import { LedgerPage } from "./LedgerPage";
import { IncidentCenter } from "./IncidentCenter";
import { ReleaseDetails } from "./ReleaseDetails";
import { AuditExplorer } from "./AuditExplorer";
import { ReadinessGates } from "./ReadinessGates";
import { LiveOperations } from "./LiveOperations";
import { CandidateExit } from "./CandidateExit";
import { AuditPage, FillsPage, OperationsPage, OrdersPage, PortfolioPage, PositionsPage, ReconciliationPage, ReleasesPage, RiskPage } from "./pages";
import type { ReadState } from "./pages";

type Data = PortfolioView | PositionsView | OrdersView | FillsView | ReconciliationView | RiskView | ReleaseView | AuditView | ProductionOverview;
type Envelope = ApiEnvelope<Data>;

export function ProductionReadPage({ label, now, onNavigate }: { label: string; now: Date; onNavigate?: (path: string) => void }) {
  if (label === "Risk") return <RiskMonitor now={now} onNavigate={onNavigate} />;
  if (label === "Reconciliation") return <ReconciliationMonitor now={now} />;
  if (label === "Positions") return <PositionsMonitor now={now} />;
  if (label === "Portfolio") return <PortfolioMonitor now={now} />;
  if (label === "Ledger") return <LedgerPage now={now} />;
  if (label === "Incidents") return <IncidentCenter now={now} />;
  if (label === "Releases") return <ReleaseDetails now={now} />;
  if (label === "Audit Trail") return <AuditExplorer now={now} onNavigate={onNavigate} />;
  if (label === "Readiness Gates") return <ReadinessGates now={now} />;
  if (label === "Live Operations") return <LiveOperations now={now} />;
  if (label === "Candidate Exit") return <CandidateExit now={now} onNavigate={onNavigate} />;
  return <ReadPageInner label={label} now={now} />;
}

function ReadPageInner({ label, now }: { label: string; now: Date }) {
  const [response, setResponse] = useState<Envelope | null>(null);
  const [state, setState] = useState<ReadState>("loading");
  const [message, setMessage] = useState<string | null>(null);
  const [loadingMore, setLoadingMore] = useState(false);
  const generation = useRef(0);
  const control = useControlState(label === "Operations");

  const load = useCallback(async (signal?: AbortSignal) => {
    const currentGeneration = ++generation.current;
    setResponse(null); setMessage(null); setLoadingMore(false); setState("loading");
    try {
      const result = label === "Operations" ? await getProductionOverview(signal)
        : label === "Portfolio" ? await getProductionPortfolio(signal)
          : label === "Positions" ? await getProductionPositions(signal)
            : label === "Orders" ? await getProductionOrdersPage(0, 50, signal)
              : label === "Fills" ? await getProductionFillsPage(0, 50, signal)
              : label === "Reconciliation" ? await getProductionReconciliation(signal)
                : label === "Risk" ? await getProductionRisk(signal)
                  : label === "Releases" ? await getProductionRelease(signal) : await getProductionAudit(signal);
      if (signal?.aborted || currentGeneration !== generation.current) return;
      setResponse(result as Envelope);
      setState(result.status === "UNAVAILABLE" ? "unavailable" : result.status === "EMPTY" ? "empty" : "ready");
    } catch (error) {
      if (signal?.aborted || currentGeneration !== generation.current) return;
      const code = error instanceof ControlPlaneError ? error.code : null;
      setState(capabilityState(code) === "denied" ? "denied" : "error");
      setMessage(error instanceof ControlPlaneError ? `${error.message} Request ${error.requestId ?? "unknown"}.` : "Unexpected API error.");
    }
  }, [label]);

  useEffect(() => {
    const controller = new AbortController();
    void load(controller.signal);
    return () => controller.abort();
  }, [load]);

  async function loadMore() {
    const view = response?.data;
    if ((label !== "Orders" && label !== "Fills") || !view || !("total" in view) || view.total === undefined || view.total === null) return;
    const currentGeneration = generation.current;
    const sourceRevision = view.evidence.source_revision;
    if (sourceRevision === null) {
      setMessage(`The ${label} source did not provide a stable revision. Refresh before loading another page.`);
      return;
    }
    setLoadingMore(true);
    try {
      const page = label === "Fills" ? await getProductionFillsPage(view.data.length, 50) : await getProductionOrdersPage(view.data.length, 50);
      if (currentGeneration !== generation.current) return;
      if (page.data.evidence.source_revision !== sourceRevision) {
        setMessage(`The ${label} snapshot changed during pagination. Refresh to load a consistent page.`);
        return;
      }
      setResponse((current) => current && "total" in current.data && current.data.evidence.source_revision === sourceRevision
        ? { ...page, data: { ...page.data, data: [...current.data.data, ...page.data.data] } as Data } : current);
    } catch (error) {
      if (currentGeneration !== generation.current) return;
      setMessage(error instanceof ControlPlaneError ? `${error.message} Request ${error.requestId ?? "unknown"}.` : `Could not load more ${label.toLowerCase()}.`);
    } finally { if (currentGeneration === generation.current) setLoadingMore(false); }
  }

  const common = { response, state, message, now, reload: () => void load() };
  if (label === "Operations") return <OperationsPage {...common} response={response as ApiEnvelope<ProductionOverview> | null} control={control.state} reloadControl={control.reload} />;
  if (label === "Portfolio") return <PortfolioPage {...common} response={response as ApiEnvelope<PortfolioView> | null} />;
  if (label === "Positions") return <PositionsPage {...common} response={response as ApiEnvelope<PositionsView> | null} />;
  if (label === "Orders") return <OrdersPage {...common} response={response as ApiEnvelope<OrdersView> | null} loadMore={() => void loadMore()} loadingMore={loadingMore} />;
  if (label === "Fills") return <FillsPage {...common} response={response as ApiEnvelope<FillsView> | null} loadMore={() => void loadMore()} loadingMore={loadingMore} />;
  if (label === "Reconciliation") return <ReconciliationPage {...common} response={response as ApiEnvelope<ReconciliationView> | null} />;
  if (label === "Risk") return <RiskPage {...common} response={response as ApiEnvelope<RiskView> | null} />;
  if (label === "Releases") return <ReleasesPage {...common} response={response as ApiEnvelope<ReleaseView> | null} />;
  return <AuditPage {...common} response={response as ApiEnvelope<AuditView> | null} />;
}
