import { useMemo, useState, type ReactNode } from "react";
import { ArrowDown, CheckCircle, WarningCircle } from "@phosphor-icons/react";
import { compileRuntimePlan, createExperiment, researchIdentity, runExperiment, validateExperiment } from "../../api/research";
import {
  isArtifactRef,
  policyFields,
  publishPipelineDraft,
  savePipelineDraft,
  validatePipeline,
  WorkbenchError,
  type ArtifactRef,
  type PipelineDraft,
  type PipelineManifest,
  type ValidationReport,
} from "../../api/researchWorkbench";
import { Button } from "../../components/Button";
import { MetricStrip, Panel, StatusBadge } from "../../components/primitives";
import { buildManifest, emptySelection, layersOf, type ComposerSelection } from "./composerManifest";
import { Facts, Shell, day, list, obj, str, useCollection } from "./Registries";

type Mode = "form" | "graph";
const asRef = (value: unknown): ArtifactRef | null => (isArtifactRef(value) ? value : null);

function Field({ label, children, note }: { label: string; children: ReactNode; note?: ReactNode }) {
  return (
    <div className="composer-field">
      <label>
        <span>{label}</span>
        {children}
      </label>
      {note && <small>{note}</small>}
    </div>
  );
}

export function ComposerPage({ onNavigate }: { onNavigate?: (path: string) => void }) {
  const datasets = useCollection("datasets");
  const strategies = useCollection("strategies");
  const models = useCollection("models");
  const pipelines = useCollection("pipelines");
  const [mode, setMode] = useState<Mode>("form");
  const [selection, setSelection] = useState<ComposerSelection>(emptySelection);
  const [seed, setSeed] = useState(42);
  const [capital, setCapital] = useState("10000000");
  const [report, setReport] = useState<ValidationReport | null>(null);
  const [draft, setDraft] = useState<PipelineDraft | null>(null);
  const [message, setMessage] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [launched, setLaunched] = useState<string | null>(null);

  const datasetItems = datasets.data?.data.items ?? [];
  const strategyItems = strategies.data?.data.items ?? [];
  const modelItems = (models.data?.data.items ?? []).filter((m) => asRef(m.artifact_ref));
  const policySets = (pipelines.data?.data.items ?? []).filter((p) => policyFields.every((key) => asRef(obj(p.manifest)[key])));
  const [datasetId, setDatasetId] = useState("");
  const [policySetId, setPolicySetId] = useState("");

  const dataset = datasetItems.find((item) => researchIdentity(item) === datasetId);
  const datasetManifest = obj(dataset?.manifest);
  const quarantined = dataset ? list(datasetManifest.missing_intervals).length > 0 || Number(datasetManifest.duplicate_count ?? 0) > 0 : false;

  const change = (patch: Partial<ComposerSelection>) => {
    setSelection((current) => ({ ...current, ...patch }));
    setReport(null);
    setLaunched(null);
  };
  const pickDataset = (id: string) => {
    setDatasetId(id);
    const item = datasetItems.find((candidate) => researchIdentity(candidate) === id);
    const manifest = obj(item?.manifest);
    change({ dataset: item ? { pair: str(manifest.pair), timeframe: str(manifest.timeframe) } : null });
  };
  const pickStrategy = (id: string) => {
    const item = strategyItems.find((candidate) => researchIdentity(candidate) === id);
    const ref = asRef(item?.artifact_ref);
    change({ strategy: item && ref ? { id: str(obj(item.manifest).strategy_id), ref } : null });
  };
  const pickModel = (slot: "ml" | "dl", id: string) => {
    const item = modelItems.find((candidate) => researchIdentity(candidate) === id);
    const ref = asRef(item?.artifact_ref);
    change({ [slot]: item && ref ? { id: str(obj(item.manifest).model_id ?? item.artifact_id), ref } : null } as Partial<ComposerSelection>);
  };
  const pickPolicies = (id: string) => {
    setPolicySetId(id);
    const item = policySets.find((candidate) => researchIdentity(candidate) === id);
    const manifest = obj(item?.manifest);
    change({
      policies: item
        ? (Object.fromEntries(policyFields.map((key) => [key, manifest[key]])) as ComposerSelection["policies"])
        : null,
    });
  };

  const built = useMemo(() => buildManifest(selection), [selection]);
  const manifest: PipelineManifest | null = built.manifest;
  const chips: { label: string; tone: "good" | "crit" | "warn" }[] = [
    { label: quarantined ? "DATASET QUARANTINED" : dataset ? "DATASET CONTINUOUS" : "DATASET NOT CHOSEN", tone: quarantined ? "warn" : dataset ? "good" : "warn" },
    { label: manifest ? "MANIFEST COMPLETE" : "MANIFEST INCOMPLETE", tone: manifest ? "good" : "warn" },
    ...(report ? [{ label: report.valid ? "STRUCTURE VALID" : "STRUCTURE REJECTED", tone: (report.valid ? "good" : "crit") as "good" | "crit" }] : []),
  ];
  const blocking = [...built.missing, ...(quarantined ? ["The selected dataset has missing or duplicate bars; choose a verified version"] : []), ...(report && !report.valid ? report.errors.map((e) => `${e.code}${e.node_id ? ` · ${e.node_id}` : ""}: ${e.message}`) : [])];
  const canRun = manifest !== null && !quarantined && report?.valid === true && !busy;

  const guard = async (task: () => Promise<void>) => {
    setBusy(true);
    setMessage(null);
    try {
      await task();
    } catch (error) {
      if (error instanceof WorkbenchError && error.validation) setReport(error.validation);
      setMessage(error instanceof Error ? error.message : "The request failed. Your selections are kept.");
    } finally {
      setBusy(false);
    }
  };
  const validate = () =>
    guard(async () => {
      if (!manifest) return;
      const result = await validatePipeline({ manifest });
      setReport(result);
      setMessage(result.valid ? "Structure valid. Publication does not qualify anything for Production." : "Validation rejected the manifest. Fix the findings below.");
    });
  const save = () =>
    guard(async () => {
      if (!manifest) return;
      const saved = await savePipelineDraft(manifest, draft);
      setDraft(saved);
      setMessage(`Draft saved · ${saved.draft_id} · revision ${saved.revision}`);
    });
  const run = () =>
    guard(async () => {
      if (!manifest || !dataset) return;
      const datasetRef = asRef(dataset.artifact_ref);
      if (!datasetRef) throw new Error("The dataset has no verifiable artifact reference.");
      const saved = await savePipelineDraft(manifest, draft);
      setDraft(saved);
      const published = await publishPipelineDraft(saved);
      await compileRuntimePlan(published.artifact_ref, datasetRef, seed);
      const experiment = await createExperiment({
        name: selection.name.trim(),
        dataset_ref: datasetRef,
        pipeline_ref: published.artifact_ref,
        policy_version: "1.0.0",
        seed,
        pairs: [str(datasetManifest.pair)],
        capital,
      });
      const id = str(experiment.data?.experiment_id);
      await validateExperiment(id);
      await runExperiment(id);
      setLaunched(id);
      setMessage(`Experiment ${id} created and queued. The result will be immutable.`);
    });

  const strategyItem = strategyItems.find((item) => str(obj(item.manifest).strategy_id) === selection.strategy?.id);
  const layers = manifest ? layersOf(manifest) : [];

  return (
    <Shell
      title={mode === "form" ? "Workbench" : "Pipeline Composer"}
      subtitle={mode === "form" ? "Compose a reproducible experiment from versioned datasets, strategies, models and execution assumptions." : "Graph and form edit the same typed experiment manifest; invalid connections explain the mismatch."}
      onRefresh={() => [datasets, strategies, models, pipelines].forEach((s) => s.reload())}
      error={datasets.error ?? strategies.error}
    >
      <p className="wb-boundary">Draft validation checks structure and references. Publication does not grant runtime or Production qualification.</p>
      <div className="composer-top">
        <div className="tabs" role="tablist" aria-label="Editing mode">
          {(["form", "graph"] as const).map((name) => (
            <button key={name} type="button" role="tab" aria-selected={mode === name} onClick={() => setMode(name)}>
              {name === "form" ? "Form" : "Graph"}
            </button>
          ))}
        </div>
        <span className="muted">One declarative experiment manifest · {selection.name.trim() || "EXP-DRAFT"}</span>
        <Button variant="secondary" size="sm" disabled={!manifest || busy} onClick={() => void save()}>
          Save draft
        </Button>
      </div>
      <MetricStrip
        label="Draft summary"
        items={[
          { label: "State", value: `DRAFT · ${selection.name.trim() || "EXP-DRAFT"}` },
          { label: "Pair", value: selection.dataset ? selection.dataset.pair.toUpperCase().replace("_", "/") : "—" },
          { label: "Timeframe", value: selection.dataset ? selection.dataset.timeframe.toUpperCase() : "—" },
          { label: mode === "form" ? "Dataset" : "Validation", value: mode === "form" ? (dataset ? str(datasetManifest.dataset_id) : "—") : report ? (report.valid ? "READY TO RUN" : "REJECTED") : "NOT VALIDATED", tone: report?.valid ? "good" : report && !report.valid ? "crit" : undefined },
        ]}
      />

      {mode === "form" ? (
        <div className="composer-grid">
          <Panel title="Market & dataset" meta="Choose a point-in-time dataset; missing bars block execution.">
            <div className="composer-fields">
              <Field label="Experiment name">
                <input value={selection.name} placeholder="e.g. BTC C07 baseline" onChange={(event) => change({ name: event.target.value })} />
              </Field>
              <Field label="Dataset" note={dataset ? `${day(datasetManifest.actual_start)} → ${day(datasetManifest.actual_end)} · ${Number(datasetManifest.bar_count ?? 0).toLocaleString("en-US")} bars${quarantined ? " · QUARANTINED" : ""}` : "No dataset chosen"}>
                <select value={datasetId} onChange={(event) => pickDataset(event.target.value)}>
                  <option value="">{datasetItems.length ? "Select a dataset" : "No datasets registered"}</option>
                  {datasetItems.map((item) => (
                    <option key={researchIdentity(item)} value={researchIdentity(item)}>
                      {str(obj(item.manifest).dataset_id)} {str(item.version)}
                    </option>
                  ))}
                </select>
              </Field>
            </div>
            <Facts rows={[["Venue", str(datasetManifest.venue).toUpperCase()], ["Pair", str(datasetManifest.pair).toUpperCase().replace("_", "/")], ["Timeframe", str(datasetManifest.timeframe).toUpperCase()]]} />
          </Panel>
          <Panel title="Strategy & factors" meta="All components resolve to immutable versions.">
            <div className="composer-fields">
              <Field label="Technical strategy" note={strategyItem ? `family ${str(obj(strategyItem.manifest).family).replaceAll("_", " ")} · timeframe ${list(obj(strategyItem.manifest).timeframe_constraints).join(", ")}` : undefined}>
                <select value={strategyItem ? researchIdentity(strategyItem) : ""} onChange={(event) => pickStrategy(event.target.value)}>
                  <option value="">{strategyItems.length ? "Select a strategy" : "No strategies registered"}</option>
                  {strategyItems.map((item) => (
                    <option key={researchIdentity(item)} value={researchIdentity(item)}>
                      {str(obj(item.manifest).strategy_id)} v{str(item.version)}
                    </option>
                  ))}
                </select>
              </Field>
            </div>
            <Facts rows={[["Regime filter", "UNAVAILABLE · no filter registry"], ["Fundamental", "UNAVAILABLE · no factor registry"], ["On-chain", "UNAVAILABLE · no factor registry"], ["Candidate", "None · experiment draft"]]} />
          </Panel>
          <Panel title="Models & ensemble" meta="Typed inputs and feature schema must match.">
            <div className="composer-fields">
              {(["ml", "dl"] as const).map((slot) => (
                <Field key={slot} label={slot === "ml" ? "ML model" : "DL model"}>
                  <select value={selection[slot] ? "set" : ""} onChange={(event) => pickModel(slot, event.target.value)} disabled={modelItems.length === 0}>
                    <option value="">{modelItems.length ? "None" : "No models registered"}</option>
                    {modelItems.map((item) => (
                      <option key={researchIdentity(item)} value={researchIdentity(item)}>
                        {str(obj(item.manifest).model_id ?? item.artifact_id)} v{str(item.version)}
                      </option>
                    ))}
                  </select>
                </Field>
              ))}
              <Field label="Combiner">
                <select value={selection.ensemble} onChange={(event) => change({ ensemble: event.target.value as ComposerSelection["ensemble"] })} disabled={!selection.ml && !selection.dl}>
                  <option value="soft_vote">Soft voting</option>
                  <option value="none">None (single model)</option>
                </select>
              </Field>
              <Field label="Decision threshold">
                <input type="number" min="0" max="1" step="0.01" value={selection.threshold} onChange={(event) => change({ threshold: Number(event.target.value) })} disabled={!selection.ml && !selection.dl} />
              </Field>
            </div>
            {modelItems.length === 0 && <p className="panel-note panel-note--pad">No trained model is registered, so a TA-only experiment is the only composable kind right now.</p>}
          </Panel>
          <Panel title="Risk & execution" meta="Versioned policies; costs counted once.">
            <div className="composer-fields">
              <Field label="Policy set" note="sizing · exit · risk · cost · execution, taken from a published pipeline">
                <select value={policySetId} onChange={(event) => pickPolicies(event.target.value)}>
                  <option value="">{policySets.length ? "Select a policy set" : "No published pipeline to take policies from"}</option>
                  {policySets.map((item) => (
                    <option key={researchIdentity(item)} value={researchIdentity(item)}>
                      from {str(obj(item.manifest).pipeline_id)}
                    </option>
                  ))}
                </select>
              </Field>
              <Field label="Seed">
                <input type="number" value={seed} onChange={(event) => setSeed(Number(event.target.value))} />
              </Field>
              <Field label="Virtual cash (IDR)">
                <input inputMode="numeric" value={capital} onChange={(event) => setCapital(event.target.value.replace(/[^0-9]/g, ""))} />
              </Field>
            </div>
            {selection.policies && (
              <Facts rows={policyFields.map((key): [string, ReactNode] => [key.replace("_policy_ref", ""), `${str(obj(selection.policies)[key] && obj(obj(selection.policies)[key]).id)} ${str(obj(obj(selection.policies)[key]).version)}`])} />
            )}
          </Panel>
        </div>
      ) : (
        <div className="composer-graph">
          <Panel title="Components" meta="Versioned, typed inputs">
            <ul className="palette">
              {["DATASET", "TECHNICAL", "FUNDAMENTAL", "ML MODEL", "DL MODEL", "ENSEMBLE", "RISK", "EXECUTION", "FILTER / GATE", "EXIT POLICY"].map((label) => (
                <li key={label} className={["FUNDAMENTAL"].includes(label) ? "is-off" : undefined} title={label === "FUNDAMENTAL" ? "No factor registry yet" : undefined}>
                  {label}
                </li>
              ))}
            </ul>
          </Panel>
          <Panel title={`${selection.dataset ? selection.dataset.pair.toUpperCase().replace("_", "/") : "Pair"} research pipeline`} meta="Validated declarative graph · no arbitrary code blocks">
            {layers.length === 0 ? (
              <div className="panel-body">
                <h3>Nothing to draw yet</h3>
                <p>{built.missing.join(" · ")}. Switch to Form to make the choices; the graph is derived from them.</p>
              </div>
            ) : (
              <div className="graph-canvas" role="group" aria-label="Pipeline graph">
                {layers.map((layer, index) => (
                  <div key={layer.label}>
                    {index > 0 && (
                      <div className="graph-arrow">
                        <ArrowDown size={11} aria-hidden="true" /> {layer.hint}
                      </div>
                    )}
                    <div className="graph-row">
                      {layer.nodes.map((node) => (
                        <div className="graph-node" key={node.id}>
                          <span>{node.kind.replaceAll("_", " ").toUpperCase()}</span>
                          <strong>{node.id}</strong>
                          <small>{node.detail}</small>
                        </div>
                      ))}
                    </div>
                  </div>
                ))}
              </div>
            )}
          </Panel>
          <Panel title="Validation" meta="Schema, chronology and cost policy">
            <Facts
              rows={[
                ["Manifest", manifest ? "COMPLETE" : "INCOMPLETE"],
                ["Dataset", quarantined ? "QUARANTINED" : dataset ? "CONTINUOUS" : "NOT CHOSEN"],
                ["Connections", manifest ? `${manifest.edges.length} typed edges` : "—"],
                ["Backend check", report ? (report.valid ? "VALID" : `${report.errors.length} finding(s)`) : "NOT RUN"],
              ]}
            />
            <p className="panel-note panel-note--pad">A mismatch shows its source and the expected port or schema before Run Experiment.</p>
          </Panel>
        </div>
      )}

      <Panel title={canRun ? "Ready to run" : "Cannot run experiment yet"} actions={<div className="chip-row">{chips.map((chip) => <StatusBadge key={chip.label} tone={chip.tone}>{chip.label}</StatusBadge>)}</div>}>
        <div className="panel-body">
          {blocking.length > 0 ? (
            <ul className="findings">
              {blocking.map((item) => (
                <li key={item}>
                  <WarningCircle size={13} aria-hidden="true" /> {item}
                </li>
              ))}
            </ul>
          ) : report?.valid ? (
            <p className="good-text">
              <CheckCircle size={13} aria-hidden="true" /> Validation passed. Run creates a new immutable experiment result; the draft remains editable.
            </p>
          ) : (
            <p>All choices are made. Validate the manifest with the backend before running.</p>
          )}
          {message && <p className="panel-note" role="status">{message}</p>}
          {launched && (
            <p>
              <button type="button" className="link-button" onClick={() => onNavigate?.(`/research/experiments?selected=${encodeURIComponent(launched)}`)}>
                Open {launched} in Experiments
              </button>
            </p>
          )}
        </div>
        <div className="action-bar">
          <button type="button" className="link-button" onClick={() => onNavigate?.("/research/workbench?editor=manifest")}>Advanced: edit the raw pipeline manifest</button>
          <span className="muted">Save Draft remains available. Blocking checks must pass before Run Experiment.</span>
          <Button variant="secondary" size="sm" disabled={!manifest || busy} onClick={() => void validate()}>
            Validate
          </Button>
          <Button variant="primary" size="sm" disabled={!canRun} onClick={() => void run()}>
            {canRun ? "Run experiment" : "Run experiment · blocked"}
          </Button>
        </div>
      </Panel>
    </Shell>
  );
}
