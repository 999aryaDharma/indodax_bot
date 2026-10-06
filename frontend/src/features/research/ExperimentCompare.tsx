import { IconButton } from "../../components/primitives";
import { Table } from "@cloudflare/kumo";
import { Sparkline } from "../../components/charts";
import { Notice } from "../../components/Notice";
import { useEffect, useState } from "react";
import { X } from "@phosphor-icons/react";
import {
  compareExperiments,
  ResearchError,
  type ExperimentComparison,
  type ExperimentEvidence,
  type ResearchItem,
} from "../../api/research";

const UNREPORTED = "UNAVAILABLE";
const short = (value: unknown) =>
  typeof value === "string" && value.length > 16 ? `${value.slice(0, 12)}…` : String(value ?? UNREPORTED);
const record = (value: unknown): value is Record<string, unknown> =>
  typeof value === "object" && value !== null && !Array.isArray(value);

function orderCount(item: ResearchItem): string {
  const result = item.result;
  if (!record(result) || !Array.isArray(result.children)) return UNREPORTED;
  return String(
    result.children.reduce(
      (total: number, child: unknown) =>
        total + (record(child) && Array.isArray(child.order_ids) ? child.order_ids.length : 0),
      0,
    ),
  );
}

type PanelState =
  | { status: "loading" }
  | { status: "ready"; data: ExperimentComparison }
  | { status: "refused"; message: string };

const experimentKey = (item: ResearchItem): string => String(item.id ?? item.experiment_id ?? UNREPORTED);

function evidenceFor(data: ExperimentComparison, item: ResearchItem): ExperimentEvidence | null {
  if (!data.evidence) return null;
  return data.evidence[experimentKey(item)] ?? null;
}

function GrossCell({ evidence }: { evidence: ExperimentEvidence | null }) {
  const performance = evidence?.performance;
  if (!performance) return <>{UNREPORTED}</>;
  if (performance.status !== "AVAILABLE") return <>{`UNAVAILABLE${performance.reason ? ` (${performance.reason})` : ""}`}</>;
  const pnl = record(performance.gross_pnl) ? String(performance.gross_pnl.value ?? UNREPORTED) : UNREPORTED;
  return <>{`${pnl} · ${String(performance.basis ?? "GROSS")}`}</>;
}

function SharpeCell({ evidence }: { evidence: ExperimentEvidence | null }) {
  const sharpe = evidence?.performance && record(evidence.performance.sharpe) ? evidence.performance.sharpe : null;
  if (!sharpe) return <>{UNREPORTED}</>;
  return <>{`${String(sharpe.status ?? UNREPORTED)}${sharpe.reason ? ` · ${String(sharpe.reason)}` : ""}`}</>;
}

function EquityCell({ evidence, label }: { evidence: ExperimentEvidence | null; label: string }) {
  const curve = evidence?.equity_curve;
  if (!curve) return <>{UNREPORTED}</>;
  if (curve.status !== "AVAILABLE" || curve.points.length < 2) {
    return <>{curve.status === "AVAILABLE" ? "One observation so far; a line needs at least two." : `UNAVAILABLE${curve.reason ? ` (${curve.reason})` : ""}`}</>;
  }
  const values = curve.points.map((point) => Number(point.equity)).filter((value) => Number.isFinite(value));
  if (values.length < 2) return <>{`UNAVAILABLE (non-numeric equity points)`}</>;
  const first = curve.points[0];
  const last = curve.points[curve.points.length - 1];
  return (
    <span>
      <Sparkline values={values} label={label} /> {first.equity} → {last.equity} · {curve.points.length} points
    </span>
  );
}

/** Reproducibility comparison. It never ranks experiments or declares a winner. */
export function ExperimentComparePanel({ ids, onClose }: { ids: string[]; onClose: () => void }) {
  const [state, setState] = useState<PanelState>({ status: "loading" });
  const key = ids.join("|");

  useEffect(() => {
    const controller = new AbortController();
    setState({ status: "loading" });
    compareExperiments(ids, controller.signal)
      .then((result) => {
        if (!controller.signal.aborted && result.data) setState({ status: "ready", data: result.data });
      })
      .catch((error: unknown) => {
        if (controller.signal.aborted) return;
        setState({
          status: "refused",
          message: error instanceof ResearchError ? error.message : "The comparison could not be completed.",
        });
      });
    return () => controller.abort();
    // `ids` is represented by `key`; this avoids re-running on a new array identity.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [key]);

  return (
    <section className="compare-panel" aria-label="Experiment comparison">
      <header className="drawer-head">
        <div>
          <h2>Compare experiments</h2>
          <p className="muted">
            Shared assumption and result checks before interpreting differences; no automatic winner.
          </p>
        </div>
        <IconButton label="Close comparison" onClick={onClose}>
          <X size={16} />
        </IconButton>
      </header>
      {state.status === "loading" && <p className="muted">Comparing {ids.length} experiments…</p>}
      {state.status === "refused" && (
        <Notice tone="critical" role="alert">
          <strong>Comparison refused</strong> · {state.message}
        </Notice>
      )}
      {state.status === "ready" && (
        <>
          <div className="table-scroll">
            <Table className="read-table">
              <Table.Header>
                <Table.Row>
                  <Table.Head>Experiment</Table.Head>
                  <Table.Head>Status</Table.Head>
                  <Table.Head>Pairs</Table.Head>
                  <Table.Head className="numeric">Capital</Table.Head>
                  <Table.Head>Result digest</Table.Head>
                  <Table.Head>Plan digest</Table.Head>
                  <Table.Head className="numeric">Orders</Table.Head>
                </Table.Row>
              </Table.Header>
              <Table.Body>
                {state.data.experiments.map((item, index) => {
                  const manifest = record(item.manifest) ? item.manifest : {};
                  const result = record(item.result) ? item.result : {};
                  return (
                    <Table.Row key={String(item.id ?? index)}>
                      <Table.Cell>{String(item.id ?? item.experiment_id ?? UNREPORTED)}</Table.Cell>
                      <Table.Cell>{String(item.status ?? UNREPORTED)}</Table.Cell>
                      <Table.Cell>{Array.isArray(manifest.pairs) ? manifest.pairs.join(", ") : UNREPORTED}</Table.Cell>
                      <Table.Cell className="numeric">{String(manifest.capital ?? UNREPORTED)}</Table.Cell>
                      <Table.Cell title={String(result.result_digest ?? "")}>{short(result.result_digest)}</Table.Cell>
                      <Table.Cell title={String(item.plan_digest ?? "")}>{short(item.plan_digest)}</Table.Cell>
                      <Table.Cell className="numeric">{orderCount(item)}</Table.Cell>
                    </Table.Row>
                  );
                })}
              </Table.Body>
            </Table>
          </div>
          <h3>Comparability checks</h3>
          <ul className="check-list">
            {state.data.assumptions.map((check) => (
              <li key={check.assumption}>
                <span className={`badge-chip ${check.matched ? "badge-active" : "badge-warning"}`}>
                  {check.matched ? "MATCHED" : "DIVERGED"}
                </span>{" "}
                {check.assumption}
              </li>
            ))}
          </ul>
          {state.data.reasons.length > 0 && (
            <ul className="issue-list" aria-label="Why results differ">
              {state.data.reasons.map((reason) => (
                <li key={reason}>{reason}</li>
              ))}
            </ul>
          )}
          {state.data.evidence ? (
          <>
          <Notice tone="info" role="note">
            <strong>Gross performance, realized only</strong> · return and drawdown below come from closed
            trades; fees are unknown until a verified cost schedule binds, so nothing here is net. Sharpe stays
            unavailable (gross-only, 30-day minimum window).
          </Notice>
          <div className="table-scroll">
            <Table className="read-table">
              <Table.Header>
                <Table.Row>
                  <Table.Head>Experiment</Table.Head>
                  <Table.Head className="numeric">Gross PnL</Table.Head>
                  <Table.Head>Sharpe</Table.Head>
                  <Table.Head>Equity curve (gross realized)</Table.Head>
                </Table.Row>
              </Table.Header>
              <Table.Body>
                {state.data.experiments.map((item, index) => {
                  const key = experimentKey(item);
                  const evidence = evidenceFor(state.data, item);
                  return (
                    <Table.Row key={String(item.id ?? index)}>
                      <Table.Cell>{key}</Table.Cell>
                      <Table.Cell className="numeric"><GrossCell evidence={evidence} /></Table.Cell>
                      <Table.Cell><SharpeCell evidence={evidence} /></Table.Cell>
                      <Table.Cell><EquityCell evidence={evidence} label={`Gross realized equity for ${key}`} /></Table.Cell>
                    </Table.Row>
                  );
                })}
              </Table.Body>
            </Table>
          </div>
          <div className="sandbox-banner" role="note">
            <strong>NO AUTOMATIC WINNER</strong>
            <span>
              Interpret, do not auto-select. A comparison creates evidence; it does not qualify or promote a
              candidate.
            </span>
          </div>
          </>
          ) : (
          <>
          <Notice tone="info" role="note">
            <strong>Performance metrics unavailable</strong> · experiment results carry order traces and
            digests only; return, drawdown and risk-adjusted ratios are not computed by the backend, so none are
            shown.
          </Notice>
          <div className="sandbox-banner" role="note">
            <strong>NO AUTOMATIC WINNER</strong>
            <span>
              Interpret, do not auto-select. A comparison creates evidence; it does not qualify or promote a
              candidate.
            </span>
          </div>
          </>
          )}
        </>
      )}
    </section>
  );
}
