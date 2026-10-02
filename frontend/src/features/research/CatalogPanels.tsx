import { useEffect, useState } from "react";
import { GridTable, Panel, StatusBadge, type Tone } from "../../components/primitives";
import { Empty, short } from "./Registries";

type StrategyRow = { strategy_id: string; family?: string | null; universe_tier?: string | null; timeframes?: string[]; state: string; reason: string | null };
type ModelRow = {
  model_id: string;
  artifact: string;
  pair: string | null;
  oos_auc: number | null;
  calibrated: boolean;
  files: { name: string; sha256: string; bytes: number }[];
  state: string;
  reason: string | null;
};
type Catalog = { strategies: StrategyRow[]; models: ModelRow[] };

async function loadCatalog(signal: AbortSignal): Promise<Catalog | { unavailable: string }> {
  const response = await fetch("/api/v1/research/catalog", { headers: { Accept: "application/json" }, credentials: "omit", cache: "no-store", signal });
  if (response.status === 404) throw new Error("The running Research API does not serve research/catalog. It was started before this build; restart the local stack to load the current API.");
  if (!response.ok) throw new Error(`Catalog request failed (${response.status}).`);
  const body: unknown = await response.json();
  if (typeof body !== "object" || body === null) throw new Error("Catalog returned malformed data.");
  const record = body as { status?: string; reason?: string; data?: Catalog };
  return record.status === "AVAILABLE" && record.data ? record.data : { unavailable: record.reason ?? "CATALOG_UNAVAILABLE" };
}

function useCatalog() {
  const [catalog, setCatalog] = useState<Catalog | { unavailable: string } | null>(null);
  const [error, setError] = useState<string | null>(null);
  useEffect(() => {
    const controller = new AbortController();
    loadCatalog(controller.signal)
      .then(setCatalog)
      .catch((failure: unknown) => {
        if (!controller.signal.aborted) setError(failure instanceof Error ? failure.message : "Catalog is unreachable.");
      });
    return () => controller.abort();
  }, []);
  return { catalog, error };
}

const TONE: Record<string, Tone> = { REGISTERED: "good", RUNNABLE: "good", REGISTERED_NOT_RUNNABLE: "warn", CONVERTIBLE_NOT_REGISTERED: "warn", NOT_CONVERTED: "neutral", EXECUTABLE_NOT_REGISTERED: "warn", TRAINED_NOT_REGISTERED: "warn", CATALOG_ONLY: "neutral", INVALID: "crit" };
const label = (state: string) => state.replaceAll("_", " ");

/** Every strategy spec on disk and whether the Research runtime can run it: the full picture, not only what is registered. */
export function StrategyCatalogPanel() {
  const { catalog, error } = useCatalog();
  if (error) return <Panel title="Strategy catalog"><Empty title="Catalog unavailable" text={error} /></Panel>;
  if (!catalog) return null;
  if ("unavailable" in catalog) return <Panel title="Strategy catalog"><Empty title="Catalog unavailable" text={catalog.unavailable} /></Panel>;
  const registered = catalog.strategies.filter((row) => row.state === "REGISTERED").length;
  return (
    <Panel title="Strategy catalog" meta={`${registered} of ${catalog.strategies.length} registered`}>
      <GridTable
        rows={catalog.strategies}
        rowKey={(row) => row.strategy_id}
        empty=""
        columns={[
          { label: "Component", align: "mono", cell: (row) => row.strategy_id },
          { label: "Family", cell: (row) => label(row.family ?? "—") },
          { label: "Tier", align: "muted", cell: (row) => label(row.universe_tier ?? "—") },
          { label: "State", cell: (row) => <StatusBadge tone={TONE[row.state] ?? "neutral"}>{label(row.state)}</StatusBadge> },
          { label: "Why", align: "muted", cell: (row) => row.reason ?? "published and runnable" },
        ]}
      />
      <p className="panel-note panel-note--pad">Only components with an approved built-in implementation can run in the Research runtime. The rest are specifications waiting for an implementation; nothing is pretended to be runnable.</p>
    </Panel>
  );
}

/** Trained artifacts found on disk, each with a byte hash, and the exact reason it is not in the governed registry. */
export function ModelCatalogPanel() {
  const { catalog, error } = useCatalog();
  if (error) return <Panel title="Trained artifacts"><Empty title="Catalog unavailable" text={error} /></Panel>;
  if (!catalog) return null;
  if ("unavailable" in catalog) return <Panel title="Trained artifacts"><Empty title="Catalog unavailable" text={catalog.unavailable} /></Panel>;
  const rows = catalog.models;
  return (
    <Panel title="Trained artifacts" meta={`${rows.length} exported · ${rows.filter((row) => row.state === "REGISTERED").length} registered`}>
      {rows.length === 0 ? (
        <Empty title="No exported artifact found" text="Train a model and export it; it will be listed here before it can be registered." />
      ) : (
        <GridTable
          rows={rows}
          rowKey={(row) => row.artifact}
          empty=""
          columns={[
            { label: "Artifact", align: "mono", cell: (row) => row.artifact },
            { label: "Model", align: "mono", cell: (row) => row.model_id },
            { label: "Pair", cell: (row) => (row.pair ? row.pair.toUpperCase().replace("_", "/") : "BTC/IDR (1h)") },
            { label: "OOS AUC", align: "num", cell: (row) => (row.oos_auc == null ? "—" : row.oos_auc.toFixed(3)) },
            { label: "Weights", align: "mono", cell: (row) => (row.files[0] ? `${row.files[0].name.split(".").pop()} · ${short(row.files[0].sha256, 6)}` : "none") },
            { label: "State", cell: (row) => <StatusBadge tone={TONE[row.state] ?? "neutral"}>{label(row.state)}</StatusBadge> },
            { label: "Why", align: "muted", cell: (row) => row.reason ?? "registered and runnable" },
          ]}
        />
      )}
      <p className="panel-note panel-note--pad">
        The governed registry loads only pinned, hash-verified, non-pickle formats (portable JSON, native XGBoost bytes, tree JSON, ONNX). These artifacts are listed from disk with their hashes; each row says whether it is runnable and, if not, exactly why.
      </p>
    </Panel>
  );
}
