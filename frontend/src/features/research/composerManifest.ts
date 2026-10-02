import type { ArtifactRef, PipelineEdge, PipelineManifest, PipelineNode } from "../../api/researchWorkbench";
import { policyFields } from "../../api/researchWorkbench";

/** What the operator picked in the composer; everything else is derived. */
export type ComposerSelection = {
  name: string;
  strategy: { id: string; ref: ArtifactRef } | null;
  ml: { id: string; ref: ArtifactRef } | null;
  dl: { id: string; ref: ArtifactRef } | null;
  ensemble: "none" | "soft_vote";
  threshold: number;
  dataset: { pair: string; timeframe: string } | null;
  policies: Pick<PipelineManifest, (typeof policyFields)[number]> | null;
};

export const emptySelection = (): ComposerSelection => ({
  name: "",
  strategy: null,
  ml: null,
  dl: null,
  ensemble: "soft_vote",
  threshold: 0.62,
  dataset: null,
  policies: null,
});

const slug = (text: string) => text.toLowerCase().replace(/[^a-z0-9]+/g, "_").replace(/^_+|_+$/g, "");

export type ComposerLayer = { label: string; nodes: { id: string; kind: string; detail: string }[]; hint: string };

/**
 * Turns the selection into the typed pipeline manifest the backend validates. Returns the reasons
 * it cannot yet (missing parts), never a half-built manifest.
 */
export function buildManifest(selection: ComposerSelection): { manifest: PipelineManifest | null; missing: string[] } {
  const missing: string[] = [];
  if (!selection.name.trim()) missing.push("Name the experiment");
  if (!selection.dataset) missing.push("Choose a dataset");
  if (!selection.strategy) missing.push("Choose a strategy");
  if (!selection.policies) missing.push("Choose a policy set (sizing, exit, risk, cost, execution)");
  if (missing.length || !selection.dataset || !selection.strategy || !selection.policies) {
    return { manifest: null, missing };
  }

  const nodes: PipelineNode[] = [{ node_id: "ds_1", kind: "dataset_input", output_port: "MarketObservation" }];
  const edges: PipelineEdge[] = [];
  const link = (source: PipelineNode, target: string, port = source.output_port) =>
    edges.push({ source_node: source.node_id, source_port: source.output_port, target_node: target, target_port: port });
  const dataset = nodes[0];

  const strategy: PipelineNode = { node_id: selection.strategy.id, kind: "ta", output_port: "DecisionProposal" };
  nodes.push(strategy);
  link(dataset, strategy.node_id);

  const probabilityNodes: PipelineNode[] = [];
  const modelRefs: ArtifactRef[] = [];
  if (selection.ml || selection.dl) {
    const features: PipelineNode = { node_id: "features", kind: "indicators_features", output_port: "FeatureFrame" };
    nodes.push(features);
    link(dataset, features.node_id);
    for (const [slot, kind] of [[selection.ml, "ml"], [selection.dl, "dl"]] as const) {
      if (!slot) continue;
      const node: PipelineNode = { node_id: slot.id, kind, output_port: "ProbabilityVector" };
      nodes.push(node);
      link(features, node.node_id);
      probabilityNodes.push(node);
      modelRefs.push(slot.ref);
    }
  }

  let probability: PipelineNode | null = probabilityNodes[0] ?? null;
  // Two models need the soft-vote ensemble; one model feeds the gate directly and vetoes by threshold.
  if (probabilityNodes.length > 1) {
    const ensemble: PipelineNode = { node_id: "ensemble", kind: "ensemble", output_port: "ProbabilityVector" };
    nodes.push(ensemble);
    probabilityNodes.forEach((node) => link(node, ensemble.node_id));
    probability = ensemble;
  }

  const gate: PipelineNode = { node_id: "gate", kind: "gate_veto", output_port: "SignalIntent" };
  nodes.push(gate);
  link(strategy, gate.node_id);
  if (probability) link(probability, gate.node_id);

  const sizing: PipelineNode = { node_id: "sizing", kind: "sizing", output_port: "SignalIntent" };
  const exits: PipelineNode = { node_id: "exits", kind: "exits", output_port: "SignalIntent" };
  nodes.push(sizing, exits);
  link(gate, sizing.node_id);
  link(sizing, exits.node_id);

  return {
    missing: [],
    manifest: {
      pipeline_id: `pipe_${slug(selection.name)}`,
      version: "1.0.0",
      schema_version: "v1",
      nodes,
      edges,
      component_refs: [selection.strategy.ref, ...modelRefs],
      dataset_timeframe_constraints: { [selection.dataset.pair]: [selection.dataset.timeframe] },
      ensemble_parameters: ensembleParameters(probabilityNodes, selection.threshold),
      ...selection.policies,
    },
  };
}

/** Soft vote over several models; a single model carries only the threshold its gate vetoes below. */
function ensembleParameters(models: PipelineNode[], threshold: number): Record<string, unknown> {
  if (models.length === 0) return {};
  if (models.length === 1) return { veto_threshold: threshold };
  return {
    mode: "soft_vote",
    inputs: models.map((node) => node.node_id),
    weights: Object.fromEntries(models.map((node) => [node.node_id, 1 / models.length])),
    threshold,
  };
}

const LAYER_OF: Record<string, number> = {
  dataset_input: 0,
  indicators_features: 1,
  ta: 1,
  ml: 2,
  dl: 2,
  ensemble: 3,
  gate_veto: 4,
  sizing: 4,
  exits: 4,
};

/** Rows for the graph view, in dataflow order, derived from the manifest so form and graph never disagree. */
export function layersOf(manifest: PipelineManifest): ComposerLayer[] {
  const labels = ["Dataset", "Technical", "Models", "Ensemble", "Risk and execution"];
  const hints = ["typed MarketObservation", "features and decisions · point-in-time", "probability outputs", "probability outputs merge", "gate · sizing · exits"];
  return labels
    .map((label, index) => ({
      label,
      hint: hints[index],
      nodes: manifest.nodes
        .filter((node) => (LAYER_OF[node.kind] ?? 1) === index)
        .map((node) => ({ id: node.node_id, kind: node.kind, detail: node.output_port })),
    }))
    .filter((layer) => layer.nodes.length > 0);
}
