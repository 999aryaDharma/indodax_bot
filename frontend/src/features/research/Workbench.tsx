import { useEffect, useRef, useState } from "react";
import { Input, InputArea } from "@cloudflare/kumo";
import { Button } from "../../components/Button";
import { getResearchCollection, getResearchCoverage, getResearchDetail, researchIdentity, type ResearchCoverage, type ResearchItem, type ResearchList } from "../../api/research";
import { clonePipelineDraft, getPipelineDraft, getPipelineYaml, isArtifactRef, isFiniteJson, isPipelineManifest, policyFields, publishPipelineDraft, savePipelineDraft, validatePipeline, WorkbenchError, type ArtifactRef, type PipelineDraft, type PipelineManifest, type ValidationReport } from "../../api/researchWorkbench";
import "./Workbench.css";

// Port rules reused from the detached editor and owning pipeline validator.
const kinds: Record<string, { output: string; inputs: string[] }> = {
  dataset_input: { output: "MarketObservation", inputs: [] }, indicators_features: { output: "FeatureFrame", inputs: ["MarketObservation"] },
  regime_filter: { output: "FeatureFrame", inputs: ["FeatureFrame"] }, ta: { output: "DecisionProposal", inputs: ["MarketObservation", "FeatureFrame"] },
  ml: { output: "ProbabilityVector", inputs: ["FeatureFrame"] }, dl: { output: "ProbabilityVector", inputs: ["FeatureFrame"] },
  ensemble: { output: "ProbabilityVector", inputs: ["ProbabilityVector"] }, gate_veto: { output: "SignalIntent", inputs: ["DecisionProposal", "ProbabilityVector"] },
  sizing: { output: "SignalIntent", inputs: ["SignalIntent"] }, exits: { output: "SignalIntent", inputs: ["SignalIntent"] }, execution_policy: { output: "ExecutionPolicyRef", inputs: [] },
};
const sources = ["datasets", "strategies", "models", "pipelines"] as const;
type Source = typeof sources[number];
type CatalogState = { data: ResearchList | null; message: string; loading: boolean };
const equal = (a: unknown, b: unknown) => JSON.stringify(a) === JSON.stringify(b);
const blankRef = (): ArtifactRef => ({ kind: "", id: "", version: "", schema_version: "", sha256: "" });
function blankManifest(): PipelineManifest {
  return { pipeline_id: "", version: "", schema_version: "", nodes: [], edges: [], component_refs: [], dataset_timeframe_constraints: {}, ensemble_parameters: {}, sizing_policy_ref: blankRef(), exit_policy_ref: blankRef(), risk_policy_ref: blankRef(), cost_policy_ref: blankRef(), execution_policy_ref: blankRef() };
}
function JsonField({ label, value, onChange, invalid, touched }: { label: string; value: unknown; onChange: (value: unknown) => void; invalid: (bad: boolean) => void; touched: () => void }) {
  const [text, setText] = useState(JSON.stringify(value, null, 2)); const [bad, setBad] = useState(false);
  useEffect(() => { setText(JSON.stringify(value, null, 2)); setBad(false); invalid(false); }, [value]);
  return <label>{label}<InputArea aria-label={label} aria-invalid={bad} value={text} onChange={event => {
    touched(); setText(event.target.value);
    try { const parsed: unknown = JSON.parse(event.target.value); onChange(parsed); setBad(false); invalid(false); }
    catch { setBad(true); invalid(true); }
  }} />{bad && <span role="alert">Invalid JSON or field shape · local text is unsaved.</span>}</label>;
}
function RefFacts({ refValue }: { refValue: ArtifactRef }) { return <dl className="wb-ref">{Object.entries(refValue).map(([key, value]) => <div key={key}><dt>{key}</dt><dd>{value}</dd></div>)}</dl>; }

export function WorkbenchPage() {
  const [catalog, setCatalog] = useState<Partial<Record<Source, CatalogState>>>({});
  const [refresh, setRefresh] = useState(0); const [cursor, setCursor] = useState<Partial<Record<Source, (string | null)[]>>>({});
  const [selection, setSelection] = useState<Partial<Record<Source, string>>>({}); const [details, setDetails] = useState<Partial<Record<Source, ResearchItem>>>({});
  const [manifest, setManifest] = useState<PipelineManifest | null>(null); const [saved, setSaved] = useState<PipelineDraft | null>(null);
  const [yaml, setYaml] = useState(""); const [yamlDirty, setYamlDirty] = useState(false); const [yamlIdentity, setYamlIdentity] = useState("");
  const [invalidJson, setInvalidJson] = useState<Record<string, boolean>>({}); const [report, setReport] = useState<ValidationReport | null>(null);
  const [message, setMessage] = useState(""); const [conflict, setConflict] = useState(false); const [pending, setPending] = useState("");
  const [published, setPublished] = useState<ArtifactRef | null>(null); const [coverage, setCoverage] = useState<ResearchCoverage | null>(null);
  const [coverageMessage, setCoverageMessage] = useState("UNKNOWN · select a real dataset to inspect coverage.");
  const [nodeId, setNodeId] = useState(""); const [nodeKind, setNodeKind] = useState("dataset_input"); const [selectedNode, setSelectedNode] = useState("");
  const [edgeSource, setEdgeSource] = useState(""); const [edgeTarget, setEdgeTarget] = useState("");
  const [layout, setLayout] = useState<Record<string, { x: number; y: number }>>({});
  const generation = useRef(0); const edits = useRef(0); const operation = useRef<AbortController | null>(null);
  const operationName = useRef("");
  const detailControllers = useRef<Partial<Record<Source, AbortController>>>({}); const busy = useRef(false);
  useEffect(() => () => { generation.current++; operation.current?.abort(); Object.values(detailControllers.current).forEach(controller => controller?.abort()); }, []);
  useEffect(() => {
    const controller = new AbortController(); let active = true;
    sources.forEach(source => {
      setCatalog(old => ({ ...old, [source]: { data: null, message: `Loading ${source} registry…`, loading: true } }));
      const pages = cursor[source] ?? [null];
      getResearchCollection(source, pages[pages.length - 1], controller.signal).then(result => {
        if (active) setCatalog(old => ({ ...old, [source]: { data: result.data, message: result.status === "EMPTY" || (result.data && !result.data.items.length) ? `No ${source} records.` : result.data ? `${result.status} · ${result.data.total_count} records reported.` : `${source} registry ${result.status.toLowerCase()}.`, loading: false } }));
      }).catch(() => { if (active) setCatalog(old => ({ ...old, [source]: { data: null, message: `${source} registry unavailable. Retry registries.`, loading: false } })); });
    });
    return () => { active = false; controller.abort(); };
  }, [refresh, cursor]);
  useEffect(() => {
    const id = selection.datasets; const controller = new AbortController(); let active = true; setCoverage(null);
    if (!id) { setCoverageMessage("UNKNOWN · select a real dataset to inspect coverage."); return; }
    setCoverageMessage("Loading actual dataset coverage…");
    getResearchCoverage(id, controller.signal).then(result => { if (active) { setCoverage(result.data); setCoverageMessage(result.data ? `${result.status} · source coverage` : `Coverage ${result.status} · no coverage evidence supplied.`); } }).catch(() => { if (active) setCoverageMessage("Coverage unavailable. Retry coverage."); });
    return () => { active = false; controller.abort(); };
  }, [selection.datasets, refresh]);
  const edit = (next: PipelineManifest) => {
    edits.current++; setManifest(next); setReport(null); setPublished(null); setMessage("");
    setYamlIdentity(old => old && !old.includes("YAML snapshot does not include newer form edits") ? `${old} · YAML snapshot does not include newer form edits` : old);
  };
  const touched = () => { edits.current++; setReport(null); setPublished(null); };
  const run = async (name: string, task: (signal: AbortSignal, editVersion: number) => Promise<void>) => {
    if (busy.current) return; busy.current = true; const currentGeneration = ++generation.current; const version = edits.current;
    const controller = new AbortController(); operation.current?.abort(); operation.current = controller; operationName.current = name; setPending(name); setMessage("");
    try { await task(controller.signal, version); }
    catch (error) { if (generation.current === currentGeneration && !controller.signal.aborted) { setMessage(error instanceof WorkbenchError ? error.message : "Research request failed. Local edits are retained."); if (error instanceof WorkbenchError) { setConflict(error.code === "CONFLICT"); setReport(edits.current === version ? error.validation ?? null : null); } } }
    finally { if (generation.current === currentGeneration) { busy.current = false; operationName.current = ""; operation.current = null; setPending(""); } }
  };
  const current = (signal: AbortSignal) => !signal.aborted;
  const adopt = (value: PipelineDraft, version: number, signal: AbortSignal) => {
    if (!current(signal)) return; setSaved(value); setConflict(false); setPublished(null);
    if (edits.current === version) { setManifest(value.manifest); setInvalidJson({}); setReport(null); setYaml(""); setYamlDirty(false); setYamlIdentity(""); setLayout({}); }
    else setMessage("Saved identity received. Newer local edits are retained and unsaved.");
  };
  const choose = async (source: Source, id: string) => {
    if (source === "pipelines" && operationName.current === "Load pipeline") {
      generation.current++; operation.current?.abort(); operation.current = null; operationName.current = ""; busy.current = false; setPending("");
    }
    detailControllers.current[source]?.abort(); const controller = new AbortController(); detailControllers.current[source] = controller;
    setSelection(old => ({ ...old, [source]: id })); setDetails(old => ({ ...old, [source]: undefined }));
    if (!id) return;
    try { const result = await getResearchDetail(source, id, controller.signal); if (!controller.signal.aborted) { setDetails(old => ({ ...old, [source]: result.data ?? undefined })); setMessage(result.data ? "Source detail loaded. Use its returned immutable reference." : `Source detail ${result.status}.`); } }
    catch { if (!controller.signal.aborted) setMessage("Source detail unavailable. Select again to retry."); }
  };
  const hasLocalJson = Object.values(invalidJson).some(Boolean);
  const dirty = manifest !== null && (!saved || !equal(manifest, saved.manifest)); const canSend = !!manifest && !hasLocalJson && !yamlDirty && isPipelineManifest(manifest);
  const positions = manifest?.nodes.map((node, index) => ({ ...node, ...(layout[node.node_id] ?? { x: 30 + (index % 3) * 255, y: 35 + Math.floor(index / 3) * 115 }) })) ?? [];
  const updateField = (key: keyof PipelineManifest, value: unknown) => {
    const object = typeof value === "object" && value !== null && !Array.isArray(value);
    if ((policyFields as readonly string[]).includes(key) && !isArtifactRef(value)) throw new Error("Invalid reference");
    if (key === "component_refs" && (!Array.isArray(value) || !value.every(isArtifactRef))) throw new Error("Invalid references");
    if (key === "ensemble_parameters" && (!object || !isFiniteJson(value))) throw new Error("Invalid parameters");
    if (key === "dataset_timeframe_constraints" && (!object || !Object.values(value as object).every(v => Array.isArray(v) && v.every(t => typeof t === "string" && t.trim())))) throw new Error("Invalid constraints");
    if (manifest) edit({ ...manifest, [key]: value });
  };
  const addEdge = () => {
    if (!manifest) return; const source = manifest.nodes.find(node => node.node_id === edgeSource); const target = manifest.nodes.find(node => node.node_id === edgeTarget);
    if (!source || !target || !kinds[target.kind]?.inputs.includes(source.output_port)) { setMessage("Choose nodes with compatible typed ports."); return; }
    const edge = { source_node: source.node_id, source_port: source.output_port, target_node: target.node_id, target_port: source.output_port };
    if (manifest.edges.some(value => equal(value, edge))) { setMessage("This edge already exists."); return; } edit({ ...manifest, edges: [...manifest.edges, edge] });
  };
  return <main className="workspace wb-page">
    <header className="page-heading"><div><h1>Workbench</h1><p>Compose an isolated Research pipeline from immutable source evidence.</p></div><Button variant="secondary" onClick={() => setRefresh(value => value + 1)}>Retry registries</Button></header>
    <p className="wb-boundary">Draft validation checks structure and references. Publication does not grant runtime or Production qualification.</p>
    <div className="wb-sources"><section><h2>Source registries</h2>{sources.map(source => <div className="wb-source" key={source}>
      <label>{source}<select aria-label={`${source} registry`} value={selection[source] ?? ""} disabled={catalog[source]?.loading} onChange={event => void choose(source, event.target.value)}><option value="">Select {source}</option>{catalog[source]?.data?.items.map(item => <option key={researchIdentity(item)} value={researchIdentity(item)}>{String(item.name ?? item.pipeline_id ?? item.artifact_id ?? researchIdentity(item))} · {String(item.version ?? item.status ?? "UNKNOWN")}</option>)}</select></label>
      <p role="status">{catalog[source]?.message}</p><div className="wb-actions"><Button variant="secondary" disabled={(cursor[source]?.length ?? 1) < 2 || catalog[source]?.loading} onClick={() => setCursor(old => ({ ...old, [source]: (old[source] ?? [null]).slice(0, -1) }))}>Previous {source}</Button><Button variant="secondary" disabled={!catalog[source]?.data?.next_cursor || catalog[source]?.loading || (cursor[source] ?? []).includes(catalog[source]?.data?.next_cursor ?? null)} onClick={() => setCursor(old => ({ ...old, [source]: [...(old[source] ?? [null]), catalog[source]!.data!.next_cursor] }))}>Next {source}</Button></div>
      {details[source] && <><p>Lookup · {selection[source]}</p>{isArtifactRef(details[source]!.artifact_ref) ? <><RefFacts refValue={details[source]!.artifact_ref as ArtifactRef} />{(source === "strategies" || source === "models") && <><p>Bind a decision node using this reference ID. Its typed kind must match the component.</p><Button variant="secondary" disabled={!manifest} onClick={() => { const ref = details[source]!.artifact_ref as ArtifactRef; if (manifest && !manifest.component_refs.some(value => equal(value, ref))) edit({ ...manifest, component_refs: [...manifest.component_refs, ref] }); }}>Add {source} reference</Button></>}</> : <p>Immutable reference UNKNOWN · no executable reference supplied.</p>}
        {source === "datasets" && <Button variant="secondary" disabled={!manifest} onClick={() => {
          const data = details.datasets?.manifest;
          if (typeof data !== "object" || data === null || !("pair" in data) || !("timeframe" in data) || typeof data.pair !== "string" || !data.pair.trim() || typeof data.timeframe !== "string" || !data.timeframe.trim()) { setMessage("Dataset pair/timeframe UNKNOWN. No constraints were changed."); return; }
          if (manifest) edit({ ...manifest, dataset_timeframe_constraints: { ...manifest.dataset_timeframe_constraints, [data.pair]: [data.timeframe] } });
        }}>Use dataset constraints</Button>}
        {source === "pipelines" && <Button variant="secondary" disabled={!!pending || yamlDirty || hasLocalJson || dirty} onClick={() => void run("Load pipeline", async (signal, version) => {
          const detail = details.pipelines!;
          if (typeof detail.draft_id === "string") adopt(await getPipelineDraft(detail.draft_id, signal), version, signal);
          else if (isPipelineManifest(detail.manifest) && current(signal) && edits.current === version) { setManifest(detail.manifest); setSaved(null); setPublished(null); setReport(null); setMessage("Published manifest reopened as unsaved draft input. Choose a new version before changing immutable semantics."); }
          else throw new WorkbenchError("INVALID_RESPONSE", "Source pipeline manifest is missing or malformed.");
        })}>Load selected pipeline</Button>}</>}
    </div>)}</section><section className="wb-coverage"><h2>Dataset coverage</h2><p role="status">{coverageMessage}</p><Button variant="secondary" disabled={!selection.datasets} onClick={() => setRefresh(value => value + 1)}>Retry coverage</Button>{coverage && <>
      {coverage.artifact_ref && isArtifactRef(coverage.artifact_ref) && <RefFacts refValue={coverage.artifact_ref} />}<p>Requested · {coverage.requested_start} — {coverage.requested_end}</p>
      {Object.entries(coverage.per_pair).map(([pair, row]) => <section key={pair}><h3>{pair}</h3><dl className="wb-ref">{["actual_start", "actual_end", "bar_count", "requested_bars", "actual_bars", "missing", "duplicate_count", "eligible"].map(key => <div key={key}><dt>{key}</dt><dd>{row[key] == null ? "UNKNOWN" : String(row[key])}</dd></div>)}</dl><p>Missing intervals · {row.missing_intervals === undefined ? "UNKNOWN" : JSON.stringify(row.missing_intervals)}</p>{isArtifactRef(row.quality_report_ref) && <RefFacts refValue={row.quality_report_ref} />}</section>)}
      {!Object.keys(coverage.per_pair).length && <p>No pair coverage supplied.</p>}<p>Top exclusions · {coverage.top_exclusions === null ? "UNKNOWN" : JSON.stringify(coverage.top_exclusions)}</p><p>Untracked error rate · {coverage.untracked_error_rate ?? "UNKNOWN"}</p>
    </>}</section></div>
    <section className="wb-editor"><div className="wb-section-heading"><h2>Pipeline manifest</h2><Button variant="secondary" disabled={!!pending || dirty || yamlDirty || hasLocalJson} onClick={() => { edit(blankManifest()); setSaved(null); setYaml(""); setYamlDirty(false); setInvalidJson({}); setLayout({}); }}>New manifest</Button></div>
      {saved && <p className="wb-identity">Draft · {saved.draft_id} · revision {saved.revision}<br />Saved digest · {saved.digest}</p>}
      <p role="status">{manifest ? dirty || yamlDirty || hasLocalJson ? "Unsaved local edits" : "Saved manifest" : "No manifest loaded. Load a saved pipeline, create an incomplete manifest, or import supplied YAML."}</p>
      {pending && <p role="status">{pending} pending…</p>}{message && <p className="wb-notice" role="alert">{message}</p>}
      {conflict && <p className="wb-notice" role="alert">Conflict requires explicit recovery. Reload saved replaces local edits. Clone saved creates a new draft while retaining local edits.</p>}
      <div className="wb-actions">{saved && <><Button variant="secondary" disabled={!!pending} onClick={() => void run("Reload saved", async (signal, version) => adopt(await getPipelineDraft(saved.draft_id, signal), version, signal))}>Reload saved</Button><Button variant="secondary" disabled={!!pending} onClick={() => void run("Clone saved", async signal => {
        const latest = await getPipelineDraft(saved.draft_id, signal); if (!current(signal)) return;
        const next = await clonePipelineDraft(latest, signal); if (current(signal)) { setSaved(next); setConflict(false); setPublished(null); setMessage(`Cloned saved draft · ${next.draft_id}. Local edits are retained.`); }
      })}>Clone saved</Button></>}</div>
      {manifest && <><div className="wb-identity-fields">{(["pipeline_id", "version", "schema_version"] as const).map(key => <label key={key}>{key}<Input aria-label={key} value={manifest[key]} onChange={event => updateField(key, event.target.value)} /></label>)}</div>
        <div className="wb-form-fields">{(["component_refs", "dataset_timeframe_constraints", "ensemble_parameters", ...policyFields] as const).map(key => <JsonField key={key} label={key} value={manifest[key]} touched={touched} onChange={value => updateField(key, value)} invalid={bad => setInvalidJson(old => old[key] === bad ? old : { ...old, [key]: bad })} />)}</div>
        {!isPipelineManifest(manifest) && <p className="wb-notice">Incomplete manifest · supply exact policy references including schema_version and SHA-256, valid identities and field shapes before validation/save.</p>}
        <h3>Typed nodes and graph</h3><div className="wb-actions"><label>Node ID<Input aria-label="Node ID" value={nodeId} onChange={event => setNodeId(event.target.value)} /></label><label>Node kind<select aria-label="Node kind" value={nodeKind} onChange={event => setNodeKind(event.target.value)}>{Object.keys(kinds).map(kind => <option key={kind}>{kind}</option>)}</select></label><Button variant="secondary" onClick={() => { if (!/^[A-Za-z0-9][A-Za-z0-9_-]{0,63}$/.test(nodeId) || manifest.nodes.some(node => node.node_id === nodeId)) { setMessage("Supply a unique valid node ID."); return; } edit({ ...manifest, nodes: [...manifest.nodes, { node_id: nodeId, kind: nodeKind, output_port: kinds[nodeKind].output }] }); setNodeId(""); }}>Add node</Button></div>
        <div className="wb-graph-scroll"><svg className="wb-graph" role="group" aria-label="Typed pipeline graph" viewBox={`0 0 800 ${Math.max(160, Math.ceil(positions.length / 3) * 115 + 35)}`}>
          {manifest.edges.map((edge, index) => { const from = positions.find(node => node.node_id === edge.source_node); const to = positions.find(node => node.node_id === edge.target_node); return from && to ? <g key={index}><title>{`${edge.source_node} ${edge.source_port} to ${edge.target_node} ${edge.target_port}`}</title><path d={`M ${from.x + 210} ${from.y + 32} C ${from.x + 240} ${from.y + 32}, ${to.x - 30} ${to.y + 32}, ${to.x} ${to.y + 32}`} /><circle cx={to.x} cy={to.y + 32} r="4" /></g> : null; })}
          {positions.map(node => <g key={node.node_id} role="button" tabIndex={0} aria-label={`Select node ${node.node_id} ${node.kind} ${node.output_port}`} aria-pressed={selectedNode === node.node_id} transform={`translate(${node.x},${node.y})`} onClick={() => setSelectedNode(node.node_id)} onKeyDown={event => {
            if (["Enter", " "].includes(event.key)) { event.preventDefault(); setSelectedNode(node.node_id); }
            if (["ArrowLeft", "ArrowRight", "ArrowUp", "ArrowDown"].includes(event.key)) { event.preventDefault(); setLayout(old => ({ ...old, [node.node_id]: { x: Math.max(0, Math.min(580, node.x + (event.key === "ArrowRight" ? 10 : event.key === "ArrowLeft" ? -10 : 0))), y: Math.max(0, node.y + (event.key === "ArrowDown" ? 10 : event.key === "ArrowUp" ? -10 : 0)) } })); }
          }}><rect width="210" height="76" rx="6" /><text x="12" y="24">{node.node_id}</text><text x="12" y="46">{node.kind}</text><text x="12" y="65">{node.output_port}</text></g>)}
        </svg></div><p>Tab to select a graph node; Enter selects, arrow keys move local layout. Layout never enters the manifest.</p>
        {manifest.nodes.map(node => <div className="wb-node" key={node.node_id}><strong>{node.node_id}</strong><label>{node.node_id} kind<select aria-label={`${node.node_id} kind`} value={node.kind} onChange={event => { const kind = event.target.value; edit({ ...manifest, nodes: manifest.nodes.map(value => value.node_id === node.node_id ? { ...value, kind, output_port: kinds[kind].output } : value) }); }}>{!kinds[node.kind] && <option>{node.kind}</option>}{Object.keys(kinds).map(kind => <option key={kind}>{kind}</option>)}</select></label><span>Output · {node.output_port}</span><Button variant="secondary" onClick={() => edit({ ...manifest, nodes: manifest.nodes.filter(value => value.node_id !== node.node_id), edges: manifest.edges.filter(edge => edge.source_node !== node.node_id && edge.target_node !== node.node_id) })}>Remove {node.node_id}</Button>{report?.errors.filter(issue => issue.node_id === node.node_id).map((issue, index) => <p role="alert" key={index}>{issue.code} · {issue.port ?? "node"} · {issue.message}</p>)}</div>)}
        <h3>Typed edges</h3><div className="wb-actions"><label>Edge source<select aria-label="Edge source" value={edgeSource} onChange={event => setEdgeSource(event.target.value)}><option value="">Select source</option>{manifest.nodes.map(node => <option key={node.node_id} value={node.node_id}>{node.node_id} · {node.output_port}</option>)}</select></label><label>Edge target<select aria-label="Edge target" value={edgeTarget} onChange={event => setEdgeTarget(event.target.value)}><option value="">Select target</option>{manifest.nodes.map(node => <option key={node.node_id} value={node.node_id}>{node.node_id} · {(kinds[node.kind]?.inputs ?? []).join(", ")}</option>)}</select></label><Button variant="secondary" onClick={addEdge}>Connect typed nodes</Button></div>
        <ul className="wb-edges">{manifest.edges.map((edge, index) => <li key={index}>{edge.source_node} [{edge.source_port}] to {edge.target_node} [{edge.target_port}] <Button variant="secondary" onClick={() => edit({ ...manifest, edges: manifest.edges.filter((_, i) => i !== index) })}>Remove edge {index + 1}</Button></li>)}</ul>
        <div className="wb-actions"><Button variant="secondary" disabled={!!pending || !canSend} onClick={() => void run("Validate manifest", async (signal, version) => { const value = await validatePipeline({ manifest }, signal); if (current(signal) && edits.current === version) { setReport(value); setMessage(value.valid ? `Structure valid · canonical digest ${value.digest}. Runtime eligibility is not established.` : "Manifest rejected by owning validator."); } })}>Validate manifest</Button><Button data-action="save" disabled={!!pending || !canSend || conflict} onClick={() => void run("Save draft", async (signal, version) => adopt(await savePipelineDraft(manifest, saved, signal), version, signal))}>Save draft</Button><Button variant="secondary" disabled={!!pending || !saved || dirty || !canSend || conflict} onClick={() => void run("Publish pipeline", async (signal, version) => { const value = await publishPipelineDraft(saved!, signal); if (current(signal) && edits.current === version) setPublished(value.artifact_ref); })}>Publish pipeline</Button></div>
      </>}
      {report && <section aria-label="Validation results"><h3>{report.valid ? "Structure valid" : "Validation rejected"}</h3><p>Evaluation order · {report.evaluation_order.join(", ") || "None reported"}</p>{report.errors.map((issue, index) => <p role="alert" key={index}>{issue.code} · {issue.node_id ?? "manifest"} · {issue.port ?? "no port"} · {issue.message}</p>)}{report.resolved_refs.map((ref, index) => <RefFacts key={index} refValue={ref} />)}</section>}
      {published && <section><h3>Immutable pipeline published</h3><RefFacts refValue={published} /><p>Publication is not runtime or Production qualification.</p></section>}
      <h3>Import supplied YAML</h3><p>{yamlIdentity || "Unparsed YAML is local input until the server returns a parsed manifest."}{yamlDirty && " · Unsaved YAML input; form and graph still show the previous manifest."}</p>
      <label>Pipeline YAML<InputArea className="wb-yaml" aria-label="Pipeline YAML" value={yaml} onChange={event => { touched(); setYaml(event.target.value); setYamlDirty(true); }} /></label>
      <div className="wb-actions"><Button variant="secondary" disabled={!!pending || !yaml.trim()} onClick={() => void run("Apply YAML", async (signal, version) => { const value = await validatePipeline({ yaml }, signal); if (current(signal) && edits.current === version) { setManifest(value.manifest); setInvalidJson({}); setYamlDirty(false); setReport(value); setPublished(null); setYamlIdentity(`Parsed YAML · canonical digest ${value.digest}`); setMessage(value.valid ? "YAML applied to form and graph. Unsaved until Save draft." : "Parsed YAML applied. Resolve reported node/reference errors before saving."); } })}>Apply YAML to manifest</Button><Button variant="secondary" disabled={!!pending || !saved || yamlDirty} onClick={() => void run("Export saved YAML", async (signal, version) => { const value = await getPipelineYaml(saved!, signal); if (current(signal) && edits.current === version) { setYaml(value.yaml); setYamlDirty(false); setYamlIdentity(`Saved YAML · ${value.draft_id} · revision ${value.revision} · digest ${value.digest}${dirty ? " · does not include local form edits" : ""}`); } })}>Export saved YAML</Button><Button variant="secondary" disabled={!!pending || !yamlDirty} onClick={() => { touched(); setYaml(""); setYamlDirty(false); setYamlIdentity(""); }}>Discard unparsed YAML</Button></div>
    </section><footer className="workspace-foot">Research composition only. Backend services own durable revisions and canonical identity.</footer>
  </main>;
}
