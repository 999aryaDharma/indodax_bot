import { useCallback, useEffect, useRef, useState } from "react";
import { ControlPlaneError, getProductionVenueHealth } from "../../api/client";
import type { VenueHealthView } from "../../api/types";
import { formatAge, formatWitaTimestamp } from "../../app/time";
import { Evidence, PageLayout, Table, type ReadState } from "./pages";

const UNAVAILABLE = "UNAVAILABLE";

function rate(value: string | null): string {
  if (value === null) return "NO OBSERVATIONS";
  return `${(Number(value) * 100).toFixed(2).replace(".", ",")}%`;
}

function millis(value: number | null): string {
  return value === null ? "NO OBSERVATIONS" : `${Math.round(value)} ms`;
}

/** Request health of the Indodax connection as this process observed it. Not a probe. */
export function VenueHealthPage({ now }: { now: Date }) {
  const [view, setView] = useState<VenueHealthView | null>(null);
  const [state, setState] = useState<ReadState>("loading");
  const [message, setMessage] = useState<string | null>(null);
  const generation = useRef(0);

  const load = useCallback(async (signal?: AbortSignal) => {
    const current = ++generation.current;
    setState("loading");
    try {
      const result = await getProductionVenueHealth(signal);
      if (signal?.aborted || current !== generation.current) return;
      setView(result.data);
      setState("ready");
    } catch (error) {
      if (signal?.aborted || current !== generation.current) return;
      setState("error");
      setMessage(error instanceof ControlPlaneError ? `${error.message} Request ${error.requestId ?? "unknown"}.` : "Unexpected API error.");
    }
  }, []);

  useEffect(() => {
    const controller = new AbortController();
    void load(controller.signal);
    return () => controller.abort();
  }, [load]);

  const when = (value: string | null) => (value === null ? "NEVER IN WINDOW" : `${formatWitaTimestamp(value)} WITA · ${formatAge(value, now)} ago`);
  const facts: [string, string][] = view
    ? [
        ["Requests observed", String(view.requests_total)],
        ["Errors", String(view.errors_total)],
        ["Error rate", rate(view.error_rate)],
        ["Latency p50", millis(view.latency_p50_ms)],
        ["Latency p95", millis(view.latency_p95_ms)],
        ["Last success", when(view.last_success_at)],
        ["Last error", view.last_error_kind ? `${view.last_error_kind} · ${when(view.last_error_at)}` : "NONE IN WINDOW"],
        ["Key permission scope", view.permission_scope],
      ]
    : [];

  return (
    <PageLayout
      title="Indodax"
      summary="Request health observed by this process while reading your account · no extra calls are made to measure it"
      state={state}
      message={message}
      reload={() => void load()}
    >
      {view && (
        <Evidence evidence={view.evidence} now={now}>
          <p className="read-notice" role="note">
            These figures are observed by this process over the last {view.window_seconds === null ? "?" : Math.round(view.window_seconds / 60)} minutes of its own calls. An idle window shows NO OBSERVATIONS, not a healthy score.
          </p>
          <dl className="resource-facts">
            {facts.map(([label, value]) => (
              <div key={label} data-fact={label}>
                <dt>{label}</dt>
                <dd>{value}</dd>
              </div>
            ))}
          </dl>
          {view.permission_scope === UNAVAILABLE && view.permission_scope_reason && <p className="muted">{view.permission_scope_reason}</p>}
          <Table
            columns={[
              { label: "Method", value: (row) => row.method },
              { label: "Calls", value: (row) => row.count, numeric: true },
              { label: "Errors", value: (row) => row.errors, numeric: true },
              { label: "Last call · WITA", value: (row) => formatWitaTimestamp(row.last_at) },
            ]}
            rows={view.by_method}
            rowKey={(row) => row.method}
            emptyLabel="No calls observed in this window."
          />
        </Evidence>
      )}
    </PageLayout>
  );
}
