import { describe, expect, it } from "vitest";
import { buildManifest, emptySelection, layersOf, type ComposerSelection } from "./composerManifest";

const ref = (id: string, kind = "strategy_manifest") => ({ kind, id, version: "1.0.0", sha256: "a".repeat(64), schema_version: "v1" });
const policy = (kind: string) => ref(`${kind}_v1`, kind);
const policies = {
  sizing_policy_ref: policy("sizing_policy"),
  exit_policy_ref: policy("exit_policy"),
  risk_policy_ref: policy("risk_policy"),
  cost_policy_ref: policy("cost_policy"),
  execution_policy_ref: policy("execution_policy"),
};
const base = (): ComposerSelection => ({
  ...emptySelection(),
  name: "BTC C07 baseline",
  strategy: { id: "BTC-C07", ref: ref("BTC-C07") },
  dataset: { pair: "btc_idr", timeframe: "1h" },
  policies,
});

describe("composer manifest", () => {
  it("lists exactly what is still missing instead of building a partial manifest", () => {
    const built = buildManifest(emptySelection());
    expect(built.manifest).toBeNull();
    expect(built.missing).toEqual([
      "Name the experiment",
      "Choose a dataset",
      "Choose a strategy",
      "Choose a policy set (sizing, exit, risk, cost, execution)",
    ]);
  });

  it("builds a TA-only pipeline: dataset → strategy → gate → sizing → exits", () => {
    const { manifest, missing } = buildManifest(base());
    expect(missing).toEqual([]);
    expect(manifest!.pipeline_id).toBe("pipe_btc_c07_baseline");
    expect(manifest!.nodes.map((node) => node.kind)).toEqual(["dataset_input", "ta", "gate_veto", "sizing", "exits"]);
    expect(manifest!.edges.map((edge) => `${edge.source_node}>${edge.target_node}`)).toEqual([
      "ds_1>BTC-C07",
      "BTC-C07>gate",
      "gate>sizing",
      "sizing>exits",
    ]);
    expect(manifest!.component_refs).toEqual([ref("BTC-C07")]);
    expect(manifest!.dataset_timeframe_constraints).toEqual({ btc_idr: ["1h"] });
    expect(manifest!.ensemble_parameters).toEqual({});
  });

  it("adds a feature node, the model and a soft-vote ensemble feeding the gate when ML and DL are chosen", () => {
    const selection: ComposerSelection = {
      ...base(),
      ml: { id: "M02", ref: ref("M02", "model_artifact") },
      dl: { id: "D04", ref: ref("D04", "model_artifact") },
    };
    const { manifest } = buildManifest(selection);
    const kinds = manifest!.nodes.map((node) => node.kind);
    expect(kinds).toEqual(["dataset_input", "ta", "indicators_features", "ml", "dl", "ensemble", "gate_veto", "sizing", "exits"]);
    const into = (target: string) => manifest!.edges.filter((edge) => edge.target_node === target).map((edge) => edge.source_node);
    expect(into("ensemble")).toEqual(["M02", "D04"]);
    expect(into("gate")).toEqual(["BTC-C07", "ensemble"]);
    expect(manifest!.component_refs.map((component) => component.id)).toEqual(["BTC-C07", "M02", "D04"]);
    expect(manifest!.ensemble_parameters).toEqual({
      mode: "soft_vote",
      inputs: ["M02", "D04"],
      weights: { M02: 0.5, D04: 0.5 },
      threshold: 0.62,
    });
  });

  it("feeds a single model straight to the gate and carries its veto threshold", () => {
    for (const ensemble of ["none", "soft_vote"] as const) {
      const { manifest } = buildManifest({ ...base(), ml: { id: "M02", ref: ref("M02", "model_artifact") }, ensemble });
      expect(manifest!.nodes.some((node) => node.kind === "ensemble")).toBe(false);
      expect(manifest!.edges.filter((edge) => edge.target_node === "gate").map((edge) => edge.source_node)).toEqual(["BTC-C07", "M02"]);
      expect(manifest!.ensemble_parameters).toEqual({ veto_threshold: 0.62 });
    }
  });

  it("derives the graph layers from the manifest so form and graph agree", () => {
    const { manifest } = buildManifest({ ...base(), ml: { id: "M02", ref: ref("M02", "model_artifact") } });
    expect(layersOf(manifest!).map((layer) => layer.label)).toEqual(["Dataset", "Technical", "Models", "Risk and execution"]);
    expect(layersOf(buildManifest(base()).manifest!).map((layer) => layer.label)).toEqual(["Dataset", "Technical", "Risk and execution"]);
  });
});
