import { useMemo, useState, type ReactNode } from "react";
import { Notice } from "../../components/Notice";
import { ArrowClockwise } from "@phosphor-icons/react";
import { ModelCatalogPanel, StrategyCatalogPanel } from "./CatalogPanels";
import { Collapsible, Empty as KumoEmpty } from "@cloudflare/kumo";
import {
  getResearchCollection,
  getResearchCoverage,
  getResearchDetail,
  researchIdentity,
  type ResearchCollection,
  type ResearchItem,
} from "../../api/research";
import { useApi } from "../../api/useApi";
import type { ApiEnvelope } from "../../api/types";
import { Button } from "../../components/Button";
import { GridTable, MetricStrip, Panel, StatusBadge, TabStrip, type Tone } from "../../components/primitives";

/** Deep links from search (`?selected=`) open the named record. */
export const initialSelected = (): string | null =>
  typeof window === "undefined" ? null : new URLSearchParams(window.location.search).get("selected");

/** A deep-linked record that is not on the loaded page is fetched by id. */
export function useDetail(collection: ResearchCollection, id: string | null, loaded: boolean): ResearchItem | undefined {
  const state = useApi<ResearchItem | null>(
    async (signal) => {
      if (!id || loaded) throw new Error("not needed");
      const result = await getResearchDetail(collection, id, signal);
      return {
        request_id: "d",
        as_of: new Date().toISOString(),
        source_revision: "d",
        status: "AVAILABLE",
        provenance: { source: "research-api", revision: "d" },
        data: result.data,
      } as unknown as ApiEnvelope<ResearchItem | null>;
    },
    [collection, id, loaded],
  );
  return loaded ? undefined : (state.data?.data ?? undefined);
}

export const obj = (value: unknown): Record<string, unknown> =>
  value && typeof value === "object" && !Array.isArray(value) ? (value as Record<string, unknown>) : {};
export const str = (value: unknown): string => (typeof value === "string" ? value : value == null ? "" : String(value));
export const list = (value: unknown): unknown[] => (Array.isArray(value) ? value : []);
export const short = (hash: unknown, size = 6) => {
  const text = str(hash);
  return text.length > size * 2 + 1 ? `sha256:${text.slice(0, size)}…${text.slice(-4)}` : text || "—";
};
export const day = (iso: unknown) => str(iso).slice(0, 10) || "—";

/** Research collections are read through the validated client and adapted to the research envelope. */
export function useCollection(collection: ResearchCollection) {
  return useApi<{ items: ResearchItem[]; total: number }>(
    async (signal) => {
      const result = await getResearchCollection(collection, null, signal);
      const envelope: ApiEnvelope<{ items: ResearchItem[]; total: number }> = {
        request_id: "research",
        as_of: new Date().toISOString(),
        source_revision: "research",
        status: result.status === "AVAILABLE" || result.status === "PARTIAL" ? "AVAILABLE" : "UNAVAILABLE",
        provenance: { source: "research-api", revision: "research" },
        data: { items: result.data?.items ?? [], total: result.data?.total_count ?? 0 },
      } as ApiEnvelope<{ items: ResearchItem[]; total: number }>;
      return envelope;
    },
    [collection],
  );
}

const STATUS_TONE: Record<string, Tone> = {
  PUBLISHED: "good",
  REGISTERED: "info",
  VERIFIED: "good",
  SUCCESS: "good",
  COMPLETED: "good",
  RUNNING: "info",
  QUEUED: "info",
  VALIDATED: "info",
  DRAFT: "neutral",
  FAILED: "crit",
  CANCELLED: "neutral",
  QUARANTINED: "warn",
  PENDING_REVIEW: "warn",
  SHADOW_REGISTER: "research",
  ACTIVE: "good",
  PAUSED: "warn",
  RETIRED: "neutral",
};
export const statusBadge = (status: string) => (
  <StatusBadge tone={STATUS_TONE[status] ?? "neutral"}>{status.replaceAll("_", " ")}</StatusBadge>
);

export function Facts({ rows }: { rows: [string, ReactNode][] }) {
  return (
    <dl className="kv-rows kv-rows--plain">
      {rows.map(([label, value]) => (
        <div key={label}>
          <dt>{label}</dt>
          <dd>{value === "" || value == null ? "—" : value}</dd>
        </div>
      ))}
    </dl>
  );
}

export function Shell({
  title,
  subtitle,
  onRefresh,
  error,
  children,
}: {
  title: string;
  subtitle: string;
  onRefresh: () => void;
  error: string | null;
  children: ReactNode;
}) {
  return (
    <main className="workspace research-workspace">
      <header className="page-heading">
        <div>
          <h1>{title}</h1>
          <p>{subtitle}</p>
        </div>
        <div className="heading-tools">
          <Button variant="secondary" size="sm" onClick={onRefresh}>
            <ArrowClockwise size={15} /> Refresh
          </Button>
        </div>
      </header>
      {error && (
        <Notice tone="critical" role="alert">
          <strong>Could not read the Research API</strong>
          <p>{error}</p>
        </Notice>
      )}
      {children}
      <footer className="workspace-foot">Research evidence only. Production authority remains isolated; nothing here is production-eligible.</footer>
    </main>
  );
}

export function Empty({ title, text }: { title: string; text: string }) {
  return <KumoEmpty size="sm" title={title} description={text} />;
}

// ---------------------------------------------------------------------------------------------
// Strategies
// ---------------------------------------------------------------------------------------------
export function StrategiesPage() {
  const strategies = useCollection("strategies");
  const pipelines = useCollection("pipelines");
  const experiments = useCollection("experiments");
  const candidates = useCollection("candidates");
  const [selectedId, setSelectedId] = useState<string | null>(initialSelected);
  const reload = () => [strategies, pipelines, experiments, candidates].forEach((state) => state.reload());
  const rows = strategies.data?.data.items ?? [];

  const usage = useMemo(() => {
    const byPipeline = new Map<string, Set<string>>();
    for (const pipeline of pipelines.data?.data.items ?? []) {
      const ids = new Set(list(obj(pipeline.manifest).component_refs).map((ref) => str(obj(ref).id)));
      byPipeline.set(str(obj(pipeline.manifest).pipeline_id), ids);
    }
    const count = (items: ResearchItem[], pipelineOf: (item: ResearchItem) => string) => {
      const out = new Map<string, number>();
      for (const item of items) {
        for (const strategyId of byPipeline.get(pipelineOf(item)) ?? []) out.set(strategyId, (out.get(strategyId) ?? 0) + 1);
      }
      return out;
    };
    return {
      experiments: count(experiments.data?.data.items ?? [], (item) => str(obj(obj(item.manifest).pipeline_ref).id)),
      candidates: count(candidates.data?.data.items ?? [], (item) => str(obj(item.pipeline_ref).id)),
    };
  }, [pipelines.data, experiments.data, candidates.data]);

  const found = rows.find((row) => researchIdentity(row) === selectedId);
  const fetched = useDetail("strategies", selectedId, found !== undefined);
  const selected = found ?? fetched ?? rows[0];
  const manifest = obj(selected?.manifest);
  const families = new Set(rows.map((row) => str(obj(row.manifest).family)).filter(Boolean));

  return (
    <Shell title="Strategies" subtitle="Versioned strategy definitions; changing behavior creates a new version." onRefresh={reload} error={strategies.error}>
      <MetricStrip
        label="Strategy summary"
        items={[
          { label: "Registered", value: String(strategies.data?.data.total ?? 0), note: "versions" },
          { label: "Families", value: String(families.size), note: Array.from(families).join(", ") || undefined },
          { label: "Status", value: "Research only", note: "not production-eligible" },
          { label: "Lineage", value: "Immutable", note: "no silent overwrite" },
        ]}
      />
      <Panel title="Registry" meta={`${rows.length} shown`}>
        {rows.length === 0 ? (
          <Empty title="No strategies registered" text="Strategy manifests appear here once published to the Research registry." />
        ) : (
          <GridTable
            rows={rows}
            rowKey={researchIdentity}
            empty=""
            onRowClick={(row) => setSelectedId(researchIdentity(row))}
            rowClass={(row) => (researchIdentity(row) === researchIdentity(selected) ? "is-current" : undefined)}
            columns={[
              { label: "ID", align: "mono", cell: (row) => str(obj(row.manifest).strategy_id) },
              { label: "Family", cell: (row) => str(obj(row.manifest).family).replaceAll("_", " ") },
              { label: "Version", align: "mono", cell: (row) => str(row.version) },
              { label: "Timeframe", align: "mono", cell: (row) => list(obj(row.manifest).timeframe_constraints).join(", ") || "—" },
              { label: "Experiments", align: "num", cell: (row) => usage.experiments.get(str(obj(row.manifest).strategy_id)) ?? 0 },
              { label: "Candidates", align: "num", cell: (row) => usage.candidates.get(str(obj(row.manifest).strategy_id)) ?? 0 },
              { label: "Parameters", align: "muted", cell: (row) => `schema ${short(obj(row.manifest).parameter_schema_hash, 4)}` },
              { label: "Status", cell: (row) => statusBadge(str(row.status)) },
            ]}
          />
        )}
      </Panel>
      {selected && (
        <div className="risk-mid">
          <Panel title={`${str(manifest.strategy_id)} · v${str(manifest.version)}`} meta="Typed parameters and accepted universe">
            <Facts
              rows={[
                ["Universe", str(obj(manifest.parameters).pair).toUpperCase().replace("_", "/")],
                ["Family", str(manifest.family).replaceAll("_", " ")],
                ["Parameter schema", short(manifest.parameter_schema_hash)],
                ["Required feature schema", short(manifest.required_feature_schema_hash)],
                ["Timeframe constraint", list(manifest.timeframe_constraints).join(", ")],
                ["Decision contract", str(manifest.decision_contract_version)],
                ["Exit contract", str(manifest.exit_contract_version)],
                ["Implementation", `${str(obj(manifest.implementation_artifact_ref).id)} · ${short(obj(manifest.implementation_artifact_ref).sha256, 4)}`],
              ]}
            />
            <Collapsible title={`Parameters (${Object.keys(obj(manifest.parameters)).length})`}>
              <pre aria-label="Strategy parameters">{JSON.stringify(manifest.parameters, null, 2)}</pre>
            </Collapsible>
          </Panel>
          <StrategyCatalogPanel />
          <Panel title="Versioning rule">
            <div className="panel-body">
              <p>A completed experiment keeps the exact strategy version it used. Editing creates the next version; existing experiments and candidate artifacts stay bound to the version they ran.</p>
              <StatusBadge tone="research">NO SILENT OVERWRITE</StatusBadge>
            </div>
          </Panel>
        </div>
      )}
    </Shell>
  );
}

// ---------------------------------------------------------------------------------------------
// Models
// ---------------------------------------------------------------------------------------------
const MODEL_FAMILIES = ["All", "Classical ML", "Deep Learning", "Ensemble", "Meta Models"] as const;

export function ModelsPage() {
  const models = useCollection("models");
  const [family, setFamily] = useState<(typeof MODEL_FAMILIES)[number]>("All");
  const [selectedId, setSelectedId] = useState<string | null>(initialSelected);
  const rows = (models.data?.data.items ?? []).filter(
    (row) => family === "All" || str(obj(row.manifest).family).toLowerCase().replaceAll("_", " ") === family.toLowerCase(),
  );
  const found = rows.find((row) => researchIdentity(row) === selectedId);
  const fetched = useDetail("models", selectedId, found !== undefined);
  const selected = found ?? fetched ?? rows[0];
  const manifest = obj(selected?.manifest);

  return (
    <Shell title="Models" subtitle="Registered ML and DL artifacts are immutable and tied to training data, feature schema and code identity." onRefresh={models.reload} error={models.error}>
      <TabStrip label="Model family" value={family} options={MODEL_FAMILIES.map((name) => ({ value: name, label: name }))} onChange={(next) => setFamily(next as typeof family)} />
      <Panel title="Model registry" meta={`${rows.length} shown`}>
        {rows.length === 0 ? (
          <Empty
            title="No models registered"
            text="No trained model artifact has been registered with the Research registry. Training runs on the Lenovo node; a registered artifact appears here with its feature schema, training dataset and hash. Nothing is inferred before then."
          />
        ) : (
          <GridTable
            rows={rows}
            rowKey={researchIdentity}
            empty=""
            onRowClick={(row) => setSelectedId(researchIdentity(row))}
            columns={[
              { label: "ID", align: "mono", cell: (row) => str(obj(row.manifest).model_id ?? row.artifact_id ?? row.id) },
              { label: "Family", cell: (row) => str(obj(row.manifest).family).replaceAll("_", " ") },
              { label: "Version", align: "mono", cell: (row) => str(row.version) },
              { label: "Schema", align: "mono", cell: (row) => short(obj(row.manifest).feature_schema_hash, 4) },
              { label: "Dataset", align: "mono", cell: (row) => str(obj(obj(row.manifest).training_dataset_ref).id) || "—" },
              { label: "Status", cell: (row) => statusBadge(str(row.status)) },
            ]}
          />
        )}
      </Panel>
      <ModelCatalogPanel />
      {selected && (
        <Panel title={str(manifest.model_id ?? selected.artifact_id)} meta="Artifact and training lineage">
          <Facts
            rows={Object.entries(manifest)
              .filter(([, value]) => typeof value !== "object" || value === null)
              .map(([key, value]): [string, ReactNode] => [key.replaceAll("_", " "), str(value)])}
          />
        </Panel>
      )}
    </Shell>
  );
}

// ---------------------------------------------------------------------------------------------
// Datasets
// ---------------------------------------------------------------------------------------------
export function DatasetsPage() {
  const datasets = useCollection("datasets");
  const experiments = useCollection("experiments");
  const [selectedId, setSelectedId] = useState<string | null>(initialSelected);
  const rows = datasets.data?.data.items ?? [];
  const found = rows.find((row) => researchIdentity(row) === selectedId);
  const fetched = useDetail("datasets", selectedId, found !== undefined);
  const selected = found ?? fetched ?? rows[0];
  const manifest = obj(selected?.manifest);
  const coverage = useApi(
    async (signal) => {
      if (!selected) throw new Error("none");
      const result = await getResearchCoverage(researchIdentity(selected), signal);
      return { request_id: "c", as_of: new Date().toISOString(), source_revision: "c", status: "AVAILABLE", provenance: { source: "research-api", revision: "c" }, data: result.data } as unknown as ApiEnvelope<unknown>;
    },
    [selected ? researchIdentity(selected) : null],
  );
  const usedBy = (id: string) =>
    (experiments.data?.data.items ?? []).filter((item) => str(obj(obj(item.manifest).dataset_ref).id) === id).length;
  const bars = Number(manifest.bar_count ?? 0);
  const missing = list(manifest.missing_intervals).length;
  const duplicates = Number(manifest.duplicate_count ?? 0);
  const quality = missing > 0 || duplicates > 0 ? "QUARANTINED" : selected?.verified === true ? "VERIFIED" : "UNVERIFIED";

  return (
    <Shell title="Datasets" subtitle="Fetch once, validate, version, and reuse immutable market data." onRefresh={() => [datasets, experiments].forEach((s) => s.reload())} error={datasets.error}>
      <MetricStrip
        label="Selected dataset"
        items={[
          { label: "Selected", value: str(manifest.dataset_id) || "—" },
          { label: "Quality", value: selected ? quality : "—", tone: quality === "VERIFIED" ? "good" : quality === "QUARANTINED" ? "crit" : undefined },
          { label: "Coverage", value: manifest.requested_start ? `${day(manifest.requested_start)} → ${day(manifest.requested_end)}` : "—" },
          { label: "Used by", value: selected ? `${usedBy(str(manifest.dataset_id))} experiments` : "—" },
        ]}
      />
      {rows.length === 0 ? (
        <Panel title="Dataset registry">
          <Empty title="No datasets registered" text="Historical market data is fetched once, validated and registered here. Nothing has been registered with this Research registry yet." />
        </Panel>
      ) : (
        <>
          <div className="risk-mid">
            <Panel title={`${str(manifest.pair).toUpperCase().replace("_", "/")} · ${str(manifest.timeframe).toUpperCase()} coverage`} meta="Requested and actual UTC boundaries are separate; source events remain immutable.">
              <Facts
                rows={[
                  ["Requested", `${day(manifest.requested_start)} → ${day(manifest.requested_end)}`],
                  ["Actual", `${day(manifest.actual_start)} → ${day(manifest.actual_end)}`],
                  ["Closed bars", bars.toLocaleString("en-US")],
                  ["Continuity checks", `${missing} missing · ${duplicates} duplicates`],
                  ["SHA-256", short(obj(selected?.artifact_ref).sha256)],
                  ["Source", `${str(manifest.venue)} · ${str(manifest.source_id)} ${str(manifest.source_version)}`],
                  ["Availability", "closed bar ≤ decision time"],
                ]}
              />
              {coverage.data?.data == null && coverage.error == null ? null : coverage.error ? (
                <p className="panel-note panel-note--pad">Coverage detail unavailable: {coverage.error}</p>
              ) : null}
            </Panel>
            <Panel title="Create dataset version" meta="Only missing historical ranges are fetched; repair or extension creates a new version.">
              <Facts
                rows={[
                  ["Venue", str(manifest.venue).toUpperCase()],
                  ["Pair", str(manifest.pair).toUpperCase().replace("_", "/")],
                  ["Timeframe", str(manifest.timeframe).toUpperCase()],
                  ["From", day(manifest.requested_start)],
                  ["To", day(manifest.requested_end)],
                ]}
              />
              <div className="panel-body">
                <Button variant="secondary" size="sm" disabled title="No dataset-fetch service is exposed by the Research API">
                  Fetch / extend historical data
                </Button>
                <p className="panel-note">
                  UNAVAILABLE here: the Research API exposes no dataset-fetch job. Fetching runs through the data collector; previous versions stay available to existing experiments.
                </p>
              </div>
            </Panel>
          </div>
          <Panel title="Version history and quality decisions">
            <GridTable
              rows={rows}
              rowKey={researchIdentity}
              empty=""
              onRowClick={(row) => setSelectedId(researchIdentity(row))}
              rowClass={(row) => (researchIdentity(row) === researchIdentity(selected) ? "is-current" : undefined)}
              columns={[
                { label: "Dataset ID", align: "mono", cell: (row) => `${str(obj(row.manifest).dataset_id)} ${str(row.version)}` },
                { label: "Range", align: "mono", cell: (row) => `${day(obj(row.manifest).actual_start)} → ${day(obj(row.manifest).actual_end)}` },
                { label: "Bars", align: "num", cell: (row) => Number(obj(row.manifest).bar_count ?? 0).toLocaleString("en-US") },
                { label: "Missing", align: "num", cell: (row) => list(obj(row.manifest).missing_intervals).length },
                { label: "Duplicates", align: "num", cell: (row) => Number(obj(row.manifest).duplicate_count ?? 0) },
                { label: "Status", cell: (row) => statusBadge(str(row.status)) },
                { label: "Used", align: "num", cell: (row) => usedBy(str(obj(row.manifest).dataset_id)) },
              ]}
            />
            {quality === "QUARANTINED" && (
              <p className="panel-note panel-note--pad critical-text">
                Quality decision: QUARANTINED. Missing or duplicate bars prevent use in a new experiment; inspect the source windows or create a repaired version. This version's evidence is retained.
              </p>
            )}
          </Panel>
        </>
      )}
    </Shell>
  );
}

// ---------------------------------------------------------------------------------------------
// Pipelines
// ---------------------------------------------------------------------------------------------
export function PipelinesPage() {
  const pipelines = useCollection("pipelines");
  const [selectedId, setSelectedId] = useState<string | null>(initialSelected);
  const rows = pipelines.data?.data.items ?? [];
  const found = rows.find((row) => researchIdentity(row) === selectedId);
  const fetched = useDetail("pipelines", selectedId, found !== undefined);
  const selected = found ?? fetched ?? rows[0];
  const manifest = obj(selected?.manifest);
  const chain = list(manifest.nodes).map((node) => `${str(obj(node).node_id)} (${str(obj(node).kind)})`);

  return (
    <Shell title="Pipelines" subtitle="Published, hashed component graphs. A pipeline is immutable once published; edit a draft in the Workbench." onRefresh={pipelines.reload} error={pipelines.error}>
      <Panel title="Pipeline registry" meta={`${rows.length} shown`}>
        {rows.length === 0 ? (
          <Empty title="No pipelines published" text="Compose a pipeline in the Workbench and publish it to see it here." />
        ) : (
          <GridTable
            rows={rows}
            rowKey={researchIdentity}
            empty=""
            onRowClick={(row) => setSelectedId(researchIdentity(row))}
            rowClass={(row) => (researchIdentity(row) === researchIdentity(selected) ? "is-current" : undefined)}
            columns={[
              { label: "Pipeline", align: "mono", cell: (row) => str(obj(row.manifest).pipeline_id) },
              { label: "Version", align: "mono", cell: (row) => str(row.version) },
              { label: "Nodes", align: "num", cell: (row) => list(obj(row.manifest).nodes).length },
              { label: "Components", align: "muted", cell: (row) => list(obj(row.manifest).component_refs).map((ref) => str(obj(ref).id)).join(", ") || "—" },
              { label: "Digest", align: "mono", cell: (row) => short(obj(row.artifact_ref).sha256, 4) },
              { label: "Status", cell: (row) => statusBadge(str(row.status)) },
            ]}
          />
        )}
      </Panel>
      {selected && (
        <div className="risk-mid">
          <Panel title={`${str(manifest.pipeline_id)} · v${str(manifest.version)}`} meta="Node chain">
            <ol className="node-chain" aria-label="Pipeline nodes">
              {chain.map((label, index) => (
                <li key={`${label}-${index}`}>
                  <span className="mono">{label}</span>
                </li>
              ))}
            </ol>
            <Facts
              rows={[
                ["Edges", String(list(manifest.edges).length)],
                ["Timeframes", Object.entries(obj(manifest.dataset_timeframe_constraints)).map(([pair, tf]) => `${pair.toUpperCase()}: ${list(tf).join(",")}`).join(" · ")],
              ]}
            />
          </Panel>
          <Panel title="Bound policies" meta="Each is a hashed, versioned reference">
            <Facts
              rows={["sizing_policy_ref", "exit_policy_ref", "risk_policy_ref", "cost_policy_ref", "execution_policy_ref"].map((key): [string, ReactNode] => [
                key.replace("_ref", "").replace("_", " "),
                `${str(obj(manifest[key]).id)} ${str(obj(manifest[key]).version)}`,
              ])}
            />
          </Panel>
        </div>
      )}
    </Shell>
  );
}
