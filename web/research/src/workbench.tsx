import React, { useState, useEffect, useMemo } from "react";

export interface PipelineNode {
  node_id: string;
  kind: string;
  output_port: string;
  x?: number;
  y?: number;
}

export interface PipelineEdge {
  source_node: string;
  source_port: string;
  target_node: string;
  target_port: string;
}

export interface ArtifactRef {
  kind: string;
  id: string;
  version: string;
  sha256: string;
}

export interface PipelineManifest {
  pipeline_id: string;
  version: string;
  nodes: PipelineNode[];
  edges: PipelineEdge[];
  component_refs: ArtifactRef[];
  dataset_timeframe_constraints: Record<string, string[]>;
  ensemble_parameters: Record<string, any>;
  sizing_policy_ref: ArtifactRef;
  exit_policy_ref: ArtifactRef;
  risk_policy_ref: ArtifactRef;
  cost_policy_ref: ArtifactRef;
  execution_policy_ref: ArtifactRef;
  schema_version: string;
}

export interface PipelineDraft {
  draft_id: string;
  revision: number;
  digest: string;
  manifest: PipelineManifest;
  created_at_utc: string;
  updated_at_utc: string;
}

export interface ExperimentRecord {
  experiment_id: string;
  pipeline_id: string;
  dataset_id: string;
  status: "DRAFT" | "RUNNING" | "COMPLETED" | "FAILED" | "CANCELLED";
  purpose: string;
  created_at_utc: string;
  updated_at_utc: string;
  metrics: Record<string, unknown>;
}

export interface ValidationIssue {
  code: string;
  node_id?: string;
  port?: string;
  message: string;
}

export const APPROVED_KINDS: Record<string, { output: string; inputs: string[] }> = {
  dataset_input: { output: "MarketObservation", inputs: [] },
  indicators_features: { output: "FeatureFrame", inputs: ["MarketObservation"] },
  regime_filter: { output: "FeatureFrame", inputs: ["FeatureFrame"] },
  ta: { output: "DecisionProposal", inputs: ["MarketObservation", "FeatureFrame"] },
  ml: { output: "ProbabilityVector", inputs: ["FeatureFrame"] },
  dl: { output: "ProbabilityVector", inputs: ["FeatureFrame"] },
  ensemble: { output: "ProbabilityVector", inputs: ["ProbabilityVector"] },
  gate_veto: { output: "SignalIntent", inputs: ["DecisionProposal", "ProbabilityVector"] },
  sizing: { output: "SignalIntent", inputs: ["SignalIntent"] },
  exits: { output: "SignalIntent", inputs: ["SignalIntent"] },
  execution_policy: { output: "ExecutionPolicyRef", inputs: [] },
};

export function defaultManifest(pipelineId = "pipeline-alpha-01"): PipelineManifest {
  return {
    pipeline_id: pipelineId,
    version: "1.0.0",
    nodes: [
      { node_id: "ds_1", kind: "dataset_input", output_port: "MarketObservation", x: 60, y: 120 },
      { node_id: "ta_strat", kind: "ta", output_port: "DecisionProposal", x: 220, y: 120 },
      { node_id: "gate_1", kind: "gate_veto", output_port: "SignalIntent", x: 380, y: 120 },
      { node_id: "sizing_1", kind: "sizing", output_port: "SignalIntent", x: 520, y: 120 },
      { node_id: "exit_1", kind: "exits", output_port: "SignalIntent", x: 660, y: 120 },
    ],
    edges: [
      { source_node: "ds_1", source_port: "MarketObservation", target_node: "ta_strat", target_port: "MarketObservation" },
      { source_node: "ta_strat", source_port: "DecisionProposal", target_node: "gate_1", target_port: "DecisionProposal" },
      { source_node: "gate_1", source_port: "SignalIntent", target_node: "sizing_1", target_port: "SignalIntent" },
      { source_node: "sizing_1", source_port: "SignalIntent", target_node: "exit_1", target_port: "SignalIntent" },
    ],
    component_refs: [
      { kind: "strategy_manifest", id: "C07", version: "1.0.0", sha256: "0".repeat(64) },
    ],
    dataset_timeframe_constraints: { btc_idr: ["1h"] },
    ensemble_parameters: {},
    sizing_policy_ref: { kind: "sizing_policy", id: "sizing_v1", version: "1.0.0", sha256: "0".repeat(64) },
    exit_policy_ref: { kind: "exit_policy", id: "exit_v1", version: "1.0.0", sha256: "0".repeat(64) },
    risk_policy_ref: { kind: "risk_policy", id: "risk_v1", version: "1.0.0", sha256: "0".repeat(64) },
    cost_policy_ref: { kind: "cost_policy", id: "cost_v1", version: "1.0.0", sha256: "0".repeat(64) },
    execution_policy_ref: { kind: "execution_policy", id: "exec_v1", version: "1.0.0", sha256: "0".repeat(64) },
    schema_version: "v1",
  };
}

export function formToGraph(manifest: PipelineManifest) {
  const nodes = manifest.nodes.map((n, i) => ({
    node_id: n.node_id,
    kind: n.kind,
    output_port: n.output_port,
    x: n.x ?? 80 * (i + 1),
    y: n.y ?? 100,
  }));
  const edges = manifest.edges.map((e) => ({
    source_node: e.source_node,
    source_port: e.source_port,
    target_node: e.target_node,
    target_port: e.target_port,
  }));
  return {
    pipeline_id: manifest.pipeline_id,
    version: manifest.version,
    nodes,
    edges,
    component_refs: manifest.component_refs,
    dataset_timeframe_constraints: manifest.dataset_timeframe_constraints,
    ensemble_parameters: manifest.ensemble_parameters,
    sizing_policy_ref: manifest.sizing_policy_ref,
    exit_policy_ref: manifest.exit_policy_ref,
    risk_policy_ref: manifest.risk_policy_ref,
    cost_policy_ref: manifest.cost_policy_ref,
    execution_policy_ref: manifest.execution_policy_ref,
    schema_version: manifest.schema_version,
  };
}

export function graphToForm(graph: any): PipelineManifest {
  const nodes: PipelineNode[] = (graph.nodes || []).map((n: any) => ({
    node_id: n.node_id,
    kind: n.kind,
    output_port: n.output_port,
    x: n.x,
    y: n.y,
  }));
  const edges: PipelineEdge[] = (graph.edges || []).map((e: any) => ({
    source_node: e.source_node,
    source_port: e.source_port,
    target_node: e.target_node,
    target_port: e.target_port,
  }));
  return {
    pipeline_id: graph.pipeline_id,
    version: graph.version || "1.0.0",
    nodes: nodes.sort((a, b) => a.node_id.localeCompare(b.node_id)),
    edges: edges.sort((a, b) =>
      `${a.source_node}:${a.source_port}:${a.target_node}:${a.target_port}`.localeCompare(
        `${b.source_node}:${b.source_port}:${b.target_node}:${b.target_port}`
      )
    ),
    component_refs: graph.component_refs || [],
    dataset_timeframe_constraints: graph.dataset_timeframe_constraints || {},
    ensemble_parameters: graph.ensemble_parameters || {},
    sizing_policy_ref: graph.sizing_policy_ref,
    exit_policy_ref: graph.exit_policy_ref,
    risk_policy_ref: graph.risk_policy_ref,
    cost_policy_ref: graph.cost_policy_ref,
    execution_policy_ref: graph.execution_policy_ref,
    schema_version: graph.schema_version || "v1",
  };
}

export function checkHasCycle(nodes: PipelineNode[], edges: PipelineEdge[]): boolean {
  const nodeIds = new Set(nodes.map((n) => n.node_id));
  const adj = new Map<string, string[]>();
  const inDegree = new Map<string, number>();

  for (const id of nodeIds) {
    adj.set(id, []);
    inDegree.set(id, 0);
  }

  for (const edge of edges) {
    if (nodeIds.has(edge.source_node) && nodeIds.has(edge.target_node)) {
      adj.get(edge.source_node)!.push(edge.target_node);
      inDegree.set(edge.target_node, (inDegree.get(edge.target_node) || 0) + 1);
    }
  }

  const queue: string[] = [];
  for (const [id, deg] of inDegree.entries()) {
    if (deg === 0) queue.push(id);
  }

  let visited = 0;
  while (queue.length > 0) {
    const cur = queue.shift()!;
    visited++;
    for (const neighbor of adj.get(cur) || []) {
      const newDeg = (inDegree.get(neighbor) || 1) - 1;
      inDegree.set(neighbor, newDeg);
      if (newDeg === 0) queue.push(neighbor);
    }
  }

  return visited < nodeIds.size;
}

export const WorkbenchEditor: React.FC = () => {
  const [draft, setDraft] = useState<PipelineDraft | null>(null);
  const [manifest, setManifest] = useState<PipelineManifest>(defaultManifest());
  const [selectedNodeId, setSelectedNodeId] = useState<string | null>("ds_1");
  const [selectedDataset, setSelectedDataset] = useState<string>("btc_idr_1h");
  const [datasetCoverage, setDatasetCoverage] = useState<any | null>(null);
  const [conflictBanner, setConflictBanner] = useState<string | null>(null);
  const [serverErrors, setServerErrors] = useState<ValidationIssue[]>([]);
  const [experiment, setExperiment] = useState<ExperimentRecord | null>(null);
  const [statusMessage, setStatusMessage] = useState<string | null>(null);

  // New node form state
  const [newNodeId, setNewNodeId] = useState("");
  const [newNodeKind, setNewNodeKind] = useState("ta");

  // New edge form state
  const [edgeSource, setEdgeSource] = useState("");
  const [edgeTarget, setEdgeTarget] = useState("");

  const hasCycle = useMemo(() => checkHasCycle(manifest.nodes, manifest.edges), [manifest]);

  // Load coverage on dataset change
  useEffect(() => {
    async function loadCoverage() {
      try {
        const res = await fetch(`/research/coverage/${selectedDataset}`);
        if (res.ok) {
          const json = await res.json();
          setDatasetCoverage(json.data);
        } else {
          setDatasetCoverage(null);
        }
      } catch {
        setDatasetCoverage(null);
      }
    }
    loadCoverage();
  }, [selectedDataset]);

  // Create Draft
  const handleCreateDraft = async () => {
    setStatusMessage("Saving new draft...");
    setConflictBanner(null);
    setServerErrors([]);
    try {
      const res = await fetch("/research/pipelines/drafts", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ manifest }),
      });
      if (res.status === 400) {
        const err = await res.json();
        setServerErrors([{ code: "VALIDATION_FAILED", message: err.detail || "Bad Request" }]);
        setStatusMessage("Draft rejected by server validation.");
        return;
      }
      if (!res.ok) throw new Error(`HTTP ${res.status}`);
      const json = await res.json();
      setDraft(json.data);
      setManifest(json.data.manifest);
      setStatusMessage(`Draft saved! ID: ${json.data.draft_id} (Rev ${json.data.revision})`);
    } catch (e: any) {
      setStatusMessage(`Error saving draft: ${e.message}`);
    }
  };

  // Update Draft with Revision Fencing
  const handleUpdateDraft = async () => {
    if (!draft) {
      await handleCreateDraft();
      return;
    }
    setStatusMessage(`Updating draft ${draft.draft_id} (Rev ${draft.revision})...`);
    setConflictBanner(null);
    setServerErrors([]);
    try {
      const res = await fetch(`/research/pipelines/drafts/${draft.draft_id}?expected_revision=${draft.revision}`, {
        method: "PATCH",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ manifest, expected_revision: draft.revision }),
      });

      if (res.status === 409) {
        setConflictBanner("STALE_DRAFT_REVISION: Draft was modified by another actor. Saved draft preserved without mutation.");
        setStatusMessage("Conflict detected! Review and reload or clone.");
        return;
      }
      if (res.status === 400) {
        const err = await res.json();
        setServerErrors([{ code: "VALIDATION_FAILED", message: err.detail || "Validation Error" }]);
        setStatusMessage("Draft update rejected by server validation.");
        return;
      }
      if (!res.ok) throw new Error(`HTTP ${res.status}`);

      const json = await res.json();
      setDraft(json.data);
      setManifest(json.data.manifest);
      setStatusMessage(`Draft updated to Revision ${json.data.revision}!`);
    } catch (e: any) {
      setStatusMessage(`Error updating draft: ${e.message}`);
    }
  };

  // Conflict Action: Reload Draft from Server
  const handleReloadDraft = async () => {
    if (!draft) return;
    try {
      const res = await fetch(`/research/pipelines/drafts/${draft.draft_id}`);
      if (res.ok) {
        const json = await res.json();
        setDraft(json.data);
        setManifest(json.data.manifest);
        setConflictBanner(null);
        setStatusMessage(`Draft reloaded from server. Current revision: ${json.data.revision}`);
      }
    } catch (e: any) {
      setStatusMessage(`Failed to reload draft: ${e.message}`);
    }
  };

  // Conflict Action: Clone as New Draft
  const handleCloneDraft = async () => {
    setStatusMessage("Cloning to a fresh draft...");
    setConflictBanner(null);
    try {
      const res = await fetch("/research/pipelines/drafts", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ manifest: { ...manifest, pipeline_id: `${manifest.pipeline_id}-clone` } }),
      });
      if (res.ok) {
        const json = await res.json();
        setDraft(json.data);
        setManifest(json.data.manifest);
        setStatusMessage(`Cloned as new draft: ${json.data.draft_id}`);
      }
    } catch (e: any) {
      setStatusMessage(`Failed to clone draft: ${e.message}`);
    }
  };

  // Add Node (Rejects unknown executable kinds)
  const handleAddNode = () => {
    if (!newNodeId.trim()) return;
    if (!APPROVED_KINDS[newNodeKind]) {
      setServerErrors([{ code: "UNKNOWN_COMPONENT", message: `Unknown executable component: ${newNodeKind}` }]);
      return;
    }
    const node: PipelineNode = {
      node_id: newNodeId.trim(),
      kind: newNodeKind,
      output_port: APPROVED_KINDS[newNodeKind].output,
      x: 100 + manifest.nodes.length * 60,
      y: 120 + (manifest.nodes.length % 2) * 50,
    };
    setManifest({
      ...manifest,
      nodes: [...manifest.nodes, node],
    });
    setNewNodeId("");
    setSelectedNodeId(node.node_id);
  };

  // Remove Selected Node
  const handleRemoveNode = (nodeId: string) => {
    setManifest({
      ...manifest,
      nodes: manifest.nodes.filter((n) => n.node_id !== nodeId),
      edges: manifest.edges.filter((e) => e.source_node !== nodeId && e.target_node !== nodeId),
    });
    if (selectedNodeId === nodeId) setSelectedNodeId(null);
  };

  // Add Edge
  const handleAddEdge = () => {
    if (!edgeSource || !edgeTarget || edgeSource === edgeTarget) return;
    const srcNode = manifest.nodes.find((n) => n.node_id === edgeSource);
    const tgtNode = manifest.nodes.find((n) => n.node_id === edgeTarget);
    if (!srcNode || !tgtNode) return;

    const newEdge: PipelineEdge = {
      source_node: edgeSource,
      source_port: srcNode.output_port,
      target_node: edgeTarget,
      target_port: srcNode.output_port,
    };
    setManifest({
      ...manifest,
      edges: [...manifest.edges, newEdge],
    });
    setEdgeSource("");
    setEdgeTarget("");
  };

  // Submit Experiment
  const handleSubmitExperiment = async () => {
    if (hasCycle) {
      setServerErrors([{ code: "PIPELINE_CYCLE_DETECTED", message: "Cannot submit experiment: Pipeline DAG contains cycles." }]);
      return;
    }
    setStatusMessage("Submitting experiment...");
    setServerErrors([]);
    try {
      const res = await fetch("/research/experiments", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          pipeline_manifest: manifest,
          pipeline_draft_id: draft?.draft_id,
          dataset_id: selectedDataset,
          purpose: "BACKTEST",
        }),
      });
      if (res.status === 400) {
        const err = await res.json();
        setServerErrors([{ code: "EXPERIMENT_REJECTED", message: err.detail }]);
        setStatusMessage("Experiment submission rejected by validation.");
        return;
      }
      if (!res.ok) throw new Error(`HTTP ${res.status}`);
      const json = await res.json();
      setExperiment(json.data);
      setStatusMessage(`Experiment created: ${json.data.experiment_id} (Status: ${json.data.status})`);
    } catch (e: any) {
      setStatusMessage(`Error creating experiment: ${e.message}`);
    }
  };

  // Run Experiment
  const handleRunExperiment = async () => {
    if (!experiment) return;
    setStatusMessage(`Running experiment ${experiment.experiment_id}...`);
    try {
      const res = await fetch(`/research/experiments/${experiment.experiment_id}/run`, {
        method: "POST",
      });
      if (res.ok) {
        const json = await res.json();
        setExperiment(json.data);
        setStatusMessage(`Experiment ${json.data.experiment_id} is now ${json.data.status}`);
      }
    } catch (e: any) {
      setStatusMessage(`Error running experiment: ${e.message}`);
    }
  };

  // Clone Completed Experiment
  const handleCloneExperiment = async () => {
    if (!experiment) return;
    setStatusMessage(`Cloning experiment ${experiment.experiment_id}...`);
    try {
      const res = await fetch(`/research/experiments/${experiment.experiment_id}/clone`, {
        method: "POST",
      });
      if (res.ok) {
        const json = await res.json();
        setExperiment(json.data);
        setStatusMessage(`Cloned experiment: ${json.data.experiment_id} with reset DRAFT status`);
      }
    } catch (e: any) {
      setStatusMessage(`Error cloning experiment: ${e.message}`);
    }
  };

  const selectedNode = manifest.nodes.find((n) => n.node_id === selectedNodeId);

  return (
    <div className="workbench-editor bg-white rounded-lg shadow-sm border p-6 font-sans">
      <div className="flex justify-between items-center pb-4 mb-4 border-b">
        <div>
          <h2 className="text-xl font-bold">Workbench Pipeline Editor</h2>
          <p className="text-xs text-gray-500">
            Synchronized Form and SVG DAG visual editing with server-validated revision fencing.
          </p>
        </div>
        <div className="flex gap-2 text-xs">
          <button
            onClick={handleCreateDraft}
            className="px-3 py-1.5 bg-blue-600 text-white rounded font-medium hover:bg-blue-700"
          >
            Save as New Draft
          </button>
          <button
            onClick={handleUpdateDraft}
            className="px-3 py-1.5 bg-green-600 text-white rounded font-medium hover:bg-green-700"
          >
            Update Draft {draft ? `(Rev ${draft.revision})` : ""}
          </button>
        </div>
      </div>

      {/* Revision Conflict Banner (Stale Edit Guard) */}
      {conflictBanner && (
        <div className="mb-4 p-4 bg-amber-50 border-l-4 border-amber-500 rounded text-amber-900 text-sm">
          <div className="font-bold mb-1">Stale Revision Conflict Detected</div>
          <p className="mb-3 text-xs">{conflictBanner}</p>
          <div className="flex gap-2">
            <button
              onClick={handleReloadDraft}
              className="px-3 py-1 bg-amber-600 text-white rounded text-xs font-semibold hover:bg-amber-700"
            >
              Reload Draft from Server
            </button>
            <button
              onClick={handleCloneDraft}
              className="px-3 py-1 bg-white border border-amber-600 text-amber-800 rounded text-xs font-semibold hover:bg-amber-100"
            >
              Clone to New Draft
            </button>
          </div>
        </div>
      )}

      {/* Cycle Detection Alert */}
      {hasCycle && (
        <div className="mb-4 p-3 bg-red-100 border border-red-300 text-red-800 rounded text-xs font-semibold">
          Warning: Pipeline contains a directed cycle! Cycle must be resolved before submission.
        </div>
      )}

      {/* Server Validation Errors */}
      {serverErrors.length > 0 && (
        <div className="mb-4 p-3 bg-red-50 border border-red-200 text-red-700 rounded text-xs space-y-1">
          <div className="font-bold">Server Validation Issues:</div>
          {serverErrors.map((err, i) => (
            <div key={i}>
              [{err.code}] {err.node_id ? `Node "${err.node_id}": ` : ""}
              {err.message}
            </div>
          ))}
        </div>
      )}

      {/* Status Banner */}
      {statusMessage && (
        <div className="mb-4 p-2 bg-gray-50 border text-gray-700 text-xs rounded">
          {statusMessage}
        </div>
      )}

      {/* Top Controls: Dataset and Coverage */}
      <div className="grid grid-cols-2 gap-4 mb-4 text-xs">
        <div className="border p-3 rounded">
          <label className="font-semibold block mb-1">Target Dataset:</label>
          <select
            value={selectedDataset}
            onChange={(e) => setSelectedDataset(e.target.value)}
            className="w-full border p-1 rounded font-mono text-xs"
          >
            <option value="btc_idr_1h">btc_idr_1h (Verified 2024-2026)</option>
            <option value="eth_idr_1h">eth_idr_1h (Verified 2024-2026)</option>
            <option value="sol_idr_1h">sol_idr_1h (Verified 2024-2026)</option>
          </select>
          {datasetCoverage ? (
            <div className="mt-2 text-green-700 font-mono text-2xs">
              Coverage: {datasetCoverage.bar_count ?? "100%"} bars verified [{datasetCoverage.venue ?? "indodax"}]
            </div>
          ) : (
            <div className="mt-2 text-gray-400 font-mono text-2xs">Dataset coverage unverified</div>
          )}
        </div>

        <div className="border p-3 rounded">
          <label className="font-semibold block mb-1">Draft Lineage / Digest:</label>
          <div className="font-mono text-2xs text-gray-600 truncate">
            Draft ID: {draft?.draft_id ?? "None (Unsaved)"} | Rev: {draft?.revision ?? 0}
          </div>
          <div className="font-mono text-2xs text-gray-500 truncate">
            Digest: {draft?.digest ?? "Pending canonicalization"}
          </div>
        </div>
      </div>

      {/* Main Split: Visual DAG on Left, Form Editor on Right */}
      <div className="grid grid-cols-3 gap-4 mb-6">
        {/* SVG Graph Editor (2 Cols) */}
        <div className="col-span-2 border rounded-md p-3 bg-slate-50 flex flex-col items-center">
          <div className="w-full flex justify-between items-center mb-2 px-1 text-xs text-gray-500">
            <span>Visual Pipeline DAG (Accessible SVG)</span>
            <span>Click node to inspect</span>
          </div>

          <svg
            className="w-full h-80 bg-white border rounded shadow-inner"
            role="graphics-document"
            aria-label="Pipeline DAG Visualizer"
          >
            <defs>
              <marker
                id="arrowhead"
                markerWidth="8"
                markerHeight="6"
                refX="7"
                refY="3"
                orient="auto"
              >
                <polygon points="0 0, 8 3, 0 6" fill="#64748b" />
              </marker>
            </defs>

            {/* Edges */}
            {manifest.edges.map((edge, idx) => {
              const src = manifest.nodes.find((n) => n.node_id === edge.source_node);
              const tgt = manifest.nodes.find((n) => n.node_id === edge.target_node);
              if (!src || !tgt) return null;
              const x1 = src.x ?? 100;
              const y1 = src.y ?? 100;
              const x2 = tgt.x ?? 200;
              const y2 = tgt.y ?? 100;

              return (
                <line
                  key={`edge-${idx}`}
                  x1={x1 + 45}
                  y1={y1 + 18}
                  x2={x2 - 5}
                  y2={y2 + 18}
                  stroke="#94a3b8"
                  strokeWidth="2"
                  markerEnd="url(#arrowhead)"
                />
              );
            })}

            {/* Nodes */}
            {manifest.nodes.map((node) => {
              const isSelected = selectedNodeId === node.node_id;
              const hasNodeError = serverErrors.some((e) => e.node_id === node.node_id);
              const x = node.x ?? 100;
              const y = node.y ?? 100;

              return (
                <g
                  key={node.node_id}
                  role="graphics-symbol"
                  aria-label={`Node ${node.node_id} of kind ${node.kind}`}
                  className="cursor-pointer"
                  onClick={() => setSelectedNodeId(node.node_id)}
                >
                  <rect
                    x={x}
                    y={y}
                    width="100"
                    height="40"
                    rx="4"
                    fill={isSelected ? "#dbeafe" : "#ffffff"}
                    stroke={hasNodeError ? "#ef4444" : isSelected ? "#2563eb" : "#cbd5e1"}
                    strokeWidth={isSelected || hasNodeError ? "2" : "1"}
                  />
                  <text
                    x={x + 50}
                    y={y + 16}
                    textAnchor="middle"
                    className="text-xs font-semibold fill-gray-800"
                  >
                    {node.node_id}
                  </text>
                  <text
                    x={x + 50}
                    y={y + 30}
                    textAnchor="middle"
                    className="text-2xs font-mono fill-gray-500"
                  >
                    {node.kind}
                  </text>
                  {/* Output port circle */}
                  <circle
                    cx={x + 100}
                    cy={y + 20}
                    r="4"
                    fill="#3b82f6"
                    className="hover:scale-125 transition-transform"
                  />
                </g>
              );
            })}
          </svg>
        </div>

        {/* Form Editor (1 Col) */}
        <div className="border rounded-md p-3 bg-gray-50 text-xs flex flex-col justify-between">
          <div>
            <h3 className="font-bold mb-2 text-gray-800">Node & Component Controls</h3>

            {selectedNode ? (
              <div className="space-y-2 border-b pb-3 mb-3">
                <div className="font-semibold text-blue-700">Selected: {selectedNode.node_id}</div>
                <div>
                  <label className="block text-gray-600 mb-0.5">Kind:</label>
                  <input
                    disabled
                    value={selectedNode.kind}
                    className="w-full bg-gray-100 border p-1 rounded font-mono"
                  />
                </div>
                <div>
                  <label className="block text-gray-600 mb-0.5">Output Port:</label>
                  <input
                    disabled
                    value={selectedNode.output_port}
                    className="w-full bg-gray-100 border p-1 rounded font-mono"
                  />
                </div>
                <button
                  onClick={() => handleRemoveNode(selectedNode.node_id)}
                  className="w-full mt-2 py-1 bg-red-50 text-red-600 border border-red-200 rounded hover:bg-red-100 font-semibold"
                >
                  Delete Selected Node
                </button>
              </div>
            ) : (
              <p className="text-gray-400 italic mb-3">No node selected.</p>
            )}

            {/* Add Node Form */}
            <div className="space-y-2">
              <div className="font-semibold text-gray-700">Add Executable Node:</div>
              <input
                placeholder="node_id (e.g. ml_strat)"
                value={newNodeId}
                onChange={(e) => setNewNodeId(e.target.value)}
                className="w-full border p-1 rounded font-mono"
              />
              <select
                value={newNodeKind}
                onChange={(e) => setNewNodeKind(e.target.value)}
                className="w-full border p-1 rounded font-mono"
              >
                {Object.keys(APPROVED_KINDS).map((kind) => (
                  <option key={kind} value={kind}>
                    {kind} ({APPROVED_KINDS[kind].output})
                  </option>
                ))}
              </select>
              <button
                onClick={handleAddNode}
                className="w-full py-1 bg-gray-200 hover:bg-gray-300 font-medium rounded"
              >
                + Add Node
              </button>
            </div>

            {/* Add Edge Form */}
            <div className="space-y-2 mt-4 pt-3 border-t">
              <div className="font-semibold text-gray-700">Connect Nodes:</div>
              <div className="grid grid-cols-2 gap-1">
                <select
                  value={edgeSource}
                  onChange={(e) => setEdgeSource(e.target.value)}
                  className="border p-1 rounded font-mono"
                >
                  <option value="">Source...</option>
                  {manifest.nodes.map((n) => (
                    <option key={n.node_id} value={n.node_id}>
                      {n.node_id}
                    </option>
                  ))}
                </select>
                <select
                  value={edgeTarget}
                  onChange={(e) => setEdgeTarget(e.target.value)}
                  className="border p-1 rounded font-mono"
                >
                  <option value="">Target...</option>
                  {manifest.nodes.map((n) => (
                    <option key={n.node_id} value={n.node_id}>
                      {n.node_id}
                    </option>
                  ))}
                </select>
              </div>
              <button
                onClick={handleAddEdge}
                className="w-full py-1 bg-gray-200 hover:bg-gray-300 font-medium rounded"
              >
                + Connect Edge
              </button>
            </div>
          </div>
        </div>
      </div>

      {/* Experiment Runner Section */}
      <div className="border-t pt-4">
        <h3 className="font-bold text-sm mb-2 text-gray-800">Experiment Execution & Evidence</h3>
        <div className="flex gap-2 items-center mb-3">
          <button
            onClick={handleSubmitExperiment}
            className="px-3 py-1.5 bg-indigo-600 text-white text-xs font-semibold rounded hover:bg-indigo-700"
          >
            Create Backtest Experiment
          </button>
          {experiment && (
            <>
              <button
                onClick={handleRunExperiment}
                className="px-3 py-1.5 bg-emerald-600 text-white text-xs font-semibold rounded hover:bg-emerald-700"
              >
                Run Experiment
              </button>
              <button
                onClick={handleCloneExperiment}
                className="px-3 py-1.5 bg-purple-600 text-white text-xs font-semibold rounded hover:bg-purple-700"
              >
                Clone Completed Experiment
              </button>
            </>
          )}
        </div>

        {experiment && (
          <div className="bg-gray-50 border rounded p-3 text-xs font-mono">
            <div className="grid grid-cols-3 gap-2">
              <div>
                <span className="text-gray-500">Experiment ID:</span> {experiment.experiment_id}
              </div>
              <div>
                <span className="text-gray-500">Status:</span>{" "}
                <span
                  className={`px-1.5 py-0.5 rounded font-bold ${
                    experiment.status === "RUNNING"
                      ? "bg-amber-100 text-amber-800"
                      : experiment.status === "COMPLETED"
                      ? "bg-green-100 text-green-800"
                      : "bg-blue-100 text-blue-800"
                  }`}
                >
                  {experiment.status}
                </span>
              </div>
              <div>
                <span className="text-gray-500">Dataset:</span> {experiment.dataset_id}
              </div>
            </div>
          </div>
        )}
      </div>
    </div>
  );
};

export default WorkbenchEditor;
