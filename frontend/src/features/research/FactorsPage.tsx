import { useCallback, useEffect, useState } from "react";
import { GridTable, MetricStrip, Panel, SelectField, StatusBadge } from "../../components/primitives";
import { Empty, Shell, short } from "./Registries";

type Feature = {
  name: string;
  family: string;
  formula: string;
  source_columns: string[];
  params: Record<string, unknown>;
  lookback_bars: number;
  lag_bars: number;
  availability: string;
  missing_policy: string;
  /** External (fundamental/on-chain) factors only: what the point-in-time store holds. */
  coverage?: { status: "AVAILABLE"; rows: number } | { status: "UNAVAILABLE"; reason: string };
};
const EXTERNAL = new Set(["fundamental", "on_chain"]);
type FeatureSet = { feature_set_id: string; version: string; decision_interval: string; source_id: string; features: Feature[] };
type FactorsView =
  | { status: "UNAVAILABLE"; reason: string }
  | {
      status: "AVAILABLE";
      feature_sets: FeatureSet[];
      rejected: { file: string; reason: string }[];
      unregistered_families: { family: string; reason: string }[];
    };

async function loadFactors(signal: AbortSignal): Promise<FactorsView> {
  const response = await fetch("/api/v1/research/factors", { headers: { Accept: "application/json" }, credentials: "omit", cache: "no-store", signal });
  if (response.status === 404) throw new Error("The running Research API does not serve research/factors. It was started before this build; restart the local stack to load the current API.");
  if (!response.ok) throw new Error(`Factor registry request failed (${response.status}).`);
  const body: unknown = await response.json();
  if (typeof body !== "object" || body === null || !("status" in body)) throw new Error("Factor registry returned malformed data.");
  return body as FactorsView;
}

const words = (text: string) => text.replaceAll("_", " ");

/** Factors registry (frame 18): the versioned feature definitions a pipeline can consume, with their point-in-time rules. */
export function FactorsPage() {
  const [view, setView] = useState<FactorsView | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [setId, setSetId] = useState("");
  const [family, setFamily] = useState("ALL");
  const [tick, setTick] = useState(0);
  const reload = useCallback(() => setTick((value) => value + 1), []);

  useEffect(() => {
    const controller = new AbortController();
    loadFactors(controller.signal)
      .then((result) => {
        setView(result);
        setError(null);
      })
      .catch((failure: unknown) => {
        if (!controller.signal.aborted) setError(failure instanceof Error ? failure.message : "Factor registry is unreachable.");
      });
    return () => controller.abort();
  }, [tick]);

  const sets = view?.status === "AVAILABLE" ? view.feature_sets : [];
  const current = sets.find((entry) => `${entry.feature_set_id}@${entry.version}` === setId) ?? sets[0];
  const families = ["ALL", ...Array.from(new Set((current?.features ?? []).map((feature) => feature.family)))];
  const rows = (current?.features ?? []).filter((feature) => family === "ALL" || feature.family === family);
  const all = sets.flatMap((entry) => entry.features);
  const familyCount = (name: string) => {
    const defined = all.filter((feature) => feature.family === name);
    const withData = defined.filter((feature) => feature.coverage?.status === "AVAILABLE").length;
    return defined.length === 0
      ? { value: "UNAVAILABLE", note: "no registry" }
      : { value: defined.length, note: `${withData} with data` };
  };
  const external = (current?.features ?? []).some((feature) => EXTERNAL.has(feature.family));

  return (
    <Shell title="Factors" subtitle="Registered feature definitions. Every factor states when it becomes known; none is filled backwards." onRefresh={reload} error={error}>
      {view?.status === "UNAVAILABLE" && (
        <Panel title="Factor registry">
          <Empty title="Factor registry unavailable" text={view.reason} />
        </Panel>
      )}
      {view?.status === "AVAILABLE" && (
        <>
          <MetricStrip
            label="Factor registry summary"
            items={[
              { label: "Feature sets", value: sets.length },
              { label: "Technical factors", value: all.filter((feature) => !EXTERNAL.has(feature.family)).length },
              { label: "Fundamental", ...familyCount("fundamental") },
              { label: "On-chain", ...familyCount("on_chain") },
            ]}
          />
          {sets.length === 0 ? (
            <Panel title="Feature sets">
              <Empty title="No feature set could be loaded" text="Every registry file was rejected by the strict loader; see the reasons below." />
            </Panel>
          ) : (
            <Panel
              title={external ? "External factors" : "Technical factors"}
              meta={current ? `${current.feature_set_id} v${current.version} · ${current.decision_interval} · ${short(current.source_id.replace("sha256:", ""), 6)}` : undefined}
              actions={
                <>
                  <SelectField hideLabel size="sm" label="Feature set" value={`${current?.feature_set_id}@${current?.version}`} onChange={(next) => { setSetId(next); setFamily("ALL"); }} options={sets.map((entry) => ({ value: `${entry.feature_set_id}@${entry.version}`, label: `${entry.feature_set_id} v${entry.version}` }))} />
                  <SelectField hideLabel size="sm" label="Family" value={family} onChange={setFamily} options={families.map((name) => ({ value: name, label: name === "ALL" ? "All families" : words(name) }))} />
                </>
              }
            >
              <GridTable
                rows={rows}
                rowKey={(feature) => feature.name}
                empty={<Empty title="No factor in this family" text="Choose another family." />}
                columns={[
                  { label: "Factor", align: "mono", cell: (feature) => feature.name },
                  { label: "Family", cell: (feature) => words(feature.family) },
                  { label: "Formula", align: "mono", cell: (feature) => feature.formula },
                  { label: "Known when", cell: (feature) => <StatusBadge tone="info">{words(feature.availability).toUpperCase()}</StatusBadge> },
                  { label: "Lag", align: "num", cell: (feature) => `${feature.lag_bars} bar` },
                  { label: "Lookback", align: "num", cell: (feature) => `${feature.lookback_bars} bars` },
                  { label: "Missing", align: "muted", cell: (feature) => words(feature.missing_policy) },
                  ...(external
                    ? [{
                        label: "Data",
                        cell: (feature: Feature) =>
                          feature.coverage?.status === "AVAILABLE"
                            ? <StatusBadge tone="good">{`${feature.coverage.rows} rows`}</StatusBadge>
                            : <StatusBadge tone="warn">UNAVAILABLE</StatusBadge>,
                      }]
                    : []),
                ]}
              />
            </Panel>
          )}
          <Panel title="Families without a registry" meta="Never inferred">
            <GridTable
              rows={view.unregistered_families}
              rowKey={(item) => item.family}
              empty=""
              columns={[
                { label: "Family", cell: (item) => words(item.family) },
                { label: "Status", cell: () => <StatusBadge tone="warn">UNAVAILABLE</StatusBadge> },
                { label: "Reason", align: "muted", cell: (item) => item.reason },
              ]}
            />
          </Panel>
          {view.rejected.length > 0 && (
            <Panel title="Rejected registry files" meta="Strict loader">
              <GridTable
                rows={view.rejected}
                rowKey={(item) => item.file}
                empty=""
                columns={[
                  { label: "File", align: "mono", cell: (item) => item.file },
                  { label: "Reason", align: "muted", cell: (item) => item.reason },
                ]}
              />
            </Panel>
          )}
        </>
      )}
    </Shell>
  );
}
