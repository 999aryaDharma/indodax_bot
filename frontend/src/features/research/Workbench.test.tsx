// @vitest-environment jsdom
import { act } from "react";
import { createRoot, type Root } from "react-dom/client";
import { beforeEach, afterEach, expect, it, vi } from "vitest";
import { WorkbenchPage } from "./Workbench";
import type { PipelineManifest } from "../../api/researchWorkbench";
import { chooseValue } from "../../test/kumoSelect";
let container: HTMLDivElement, root: Root;
beforeEach(() => { vi.stubGlobal("IS_REACT_ACT_ENVIRONMENT", true); container = document.createElement("div"); document.body.append(container); root = createRoot(container); });
afterEach(async () => { await act(async () => root.unmount()); container.remove(); vi.unstubAllGlobals(); });
it("shows real registry emptiness and no fabricated executable template", async () => {
  vi.stubGlobal("fetch", vi.fn(async () => new Response(JSON.stringify({ status: "EMPTY", data: null }))));
  await act(async () => root.render(<WorkbenchPage />));
  expect(container.textContent).toContain("No datasets records");
  expect(container.textContent).toContain("Import supplied YAML");
  expect(container.textContent).not.toContain("btc_idr");
  expect(container.querySelector('button[data-action="save"]')).toBeNull();
});
// Synthetic TEST ONLY identities, graph and source coverage.
const ref = { kind: "policy", id: "test-policy", version: "test-v1", schema_version: "v1", sha256: "b".repeat(64) };
const manifest: PipelineManifest = { pipeline_id: "test-pipeline", version: "test-v1", schema_version: "v1", nodes: [{ node_id: "ds", kind: "dataset_input", output_port: "MarketObservation" }], edges: [], component_refs: [], dataset_timeframe_constraints: {}, ensemble_parameters: {}, sizing_policy_ref: ref, exit_policy_ref: ref, risk_policy_ref: ref, cost_policy_ref: ref, execution_policy_ref: ref };
const draft = (value = manifest, revision = 7, draft_id = "draft/test") => ({ draft_id, revision, digest: "a".repeat(64), manifest: value });
const response = (data: unknown, status = 200) => new Response(JSON.stringify({ status: "AVAILABLE", data }), { status });
const validation = (value = manifest) => ({ valid: true, errors: [], resolved_refs: [ref], evaluation_order: value.nodes.map(node => node.node_id), manifest: value, digest: "a".repeat(64) });
const render = async () => { await act(async () => root.render(<WorkbenchPage />)); };
const button = (name: string) => [...container.querySelectorAll("button")].find(value => value.textContent?.trim() === name)!;
const click = async (name: string) => { expect(button(name), name).toBeTruthy(); await act(async () => button(name).click()); };
const field = (name: string) => container.querySelector(`[aria-label="${name}"]`) as HTMLInputElement | HTMLSelectElement | HTMLTextAreaElement;
const input = async (name: string, value: string) => {
  const target = field(name); expect(target, name).toBeTruthy();
  if (!["INPUT", "TEXTAREA", "SELECT"].includes(target.tagName)) { await chooseValue(target, value); return; }
  const prototype = target.tagName === "SELECT" ? HTMLSelectElement.prototype : target.tagName === "TEXTAREA" ? HTMLTextAreaElement.prototype : HTMLInputElement.prototype;
  await act(async () => { Object.getOwnPropertyDescriptor(prototype, "value")!.set!.call(target, value); target.dispatchEvent(new Event(target.tagName === "SELECT" ? "change" : "input", { bubbles: true })); });
};
type Handler = (url: string, options: RequestInit) => Response | Promise<Response>;
function network(handler?: Handler) {
  const fetcher = vi.fn(async (url: string, options: RequestInit) => {
    if (url.includes("?limit=")) { const collection = url.split("/").at(-1)!.split("?")[0]; return response({ collection, items: collection === "pipelines" ? [{ id: "draft@opaque", draft_id: "draft/test", status: "DRAFT", pipeline_id: "test-pipeline" }] : [], next_cursor: null, total_count: collection === "pipelines" ? 1 : 0 }); }
    if (url.endsWith("pipelines/draft%40opaque")) return response({ id: "draft@opaque", draft_id: "draft/test", status: "DRAFT", manifest });
    if (handler) return handler(url, options);
    if (url.endsWith("/validate")) return response(validation(JSON.parse(String(options.body)).manifest ?? manifest));
    if (url.includes("/yaml")) return response({ ...draft(), yaml: "TEST ONLY exported YAML" });
    if (url.endsWith("/clone")) return response(draft(manifest, 11, "clone/test"));
    if (url.endsWith("/publish")) return response({ artifact_ref: { ...ref, kind: "pipeline_manifest", id: manifest.pipeline_id, version: manifest.version, sha256: "a".repeat(64) } });
    if (options.method === "PATCH") return response(draft(JSON.parse(String(options.body)).manifest, 8));
    return response(draft());
  }); vi.stubGlobal("fetch", fetcher); return fetcher;
}
async function load() { await render(); await input("pipelines registry", "draft@opaque"); await click("Load selected pipeline"); }
it("loads exact saved identity and shares form, server YAML, accessible graph and save payload", async () => {
  const fetcher = network(); await load(); expect(container.textContent).toContain("revision 7");
  await input("pipeline_id", "edited-pipeline"); await input("Node ID", "ta-node"); await input("Node kind", "ta"); await click("Add node");
  await input("Edge source", "ds"); await input("Edge target", "ta-node"); await click("Connect typed nodes");
  const graphNode = container.querySelector('g[aria-label="Select node ta-node ta DecisionProposal"]')!;
  await act(async () => { graphNode.dispatchEvent(new KeyboardEvent("keydown", { key: "Enter", bubbles: true })); graphNode.dispatchEvent(new KeyboardEvent("keydown", { key: "ArrowRight", bubbles: true })); });
  expect(graphNode.getAttribute("aria-pressed")).toBe("true"); expect(graphNode.getAttribute("transform")).toContain("295");
  await click("Validate manifest"); await click("Save draft");
  const savedCall = fetcher.mock.calls.find(call => call[1].method === "PATCH")!; const payload = JSON.parse(String(savedCall[1].body)).manifest;
  expect(payload.pipeline_id).toBe("edited-pipeline"); expect(payload.nodes[1]).toEqual({ node_id: "ta-node", kind: "ta", output_port: "DecisionProposal" });
  expect(payload.edges).toEqual([{ source_node: "ds", source_port: "MarketObservation", target_node: "ta-node", target_port: "MarketObservation" }]);
  expect(payload.nodes.every((node: object) => !("x" in node) && !("y" in node))).toBe(true); expect(savedCall[0]).toContain("expected_revision=7"); expect(container.textContent).toContain("revision 8");
  await click("Export saved YAML"); expect(field("Pipeline YAML").value).toBe("TEST ONLY exported YAML");
  await input("Pipeline YAML", "TEST ONLY supplied YAML"); expect(button("Save draft").disabled).toBe(true);
  await click("Apply YAML to manifest"); expect(field("pipeline_id").value).toBe("test-pipeline"); expect(container.querySelectorAll('svg g[role="button"]')).toHaveLength(1);
});
it("retains conflict edits, blocks duplicate/overwrite, clones saved explicitly and reloads explicitly", async () => {
  let patches = 0; const fetcher = network((url, options) => {
    if (options.method === "PATCH") { patches++; return new Response(JSON.stringify({ detail: "PRIVATE" }), { status: 409 }); }
    if (url.endsWith("/clone")) return response(draft(manifest, 11, "clone/test"));
    return response(draft(manifest, 9, url.includes("clone%2Ftest") ? "clone/test" : "draft/test"));
  }); await load(); await input("pipeline_id", "local-edits"); await click("Save draft");
  expect(field("pipeline_id").value).toBe("local-edits"); expect(container.textContent).toContain("Conflict requires explicit recovery"); expect(container.textContent).not.toContain("PRIVATE");
  await click("Save draft"); expect(patches).toBe(1); await click("Clone saved"); expect(field("pipeline_id").value).toBe("local-edits"); expect(container.textContent).toContain("clone/test"); expect(container.textContent).toContain("revision 11");
  expect(JSON.parse(String(fetcher.mock.calls.find(call => call[0].endsWith("/clone"))![1].body))).toEqual({ expected_revision: 9 });
  await click("Reload saved"); expect(field("pipeline_id").value).toBe("test-pipeline"); expect(container.textContent).toContain("revision 9");
});
it("fences late save/reload responses against newer form and unparsed JSON edits", async () => {
  let resolve!: (value: Response) => void; let defer = false;
  const fetcher = network((_url, _options) => defer ? new Promise<Response>(done => { resolve = done; }) : response(draft())); await load();
  defer = true; await input("pipeline_id", "submitted"); await click("Save draft"); await click("Save draft");
  expect(fetcher.mock.calls.filter(call => call[1].method === "PATCH")).toHaveLength(1);
  await input("pipeline_id", "newer-local"); await act(async () => resolve(response(draft({ ...manifest, pipeline_id: "submitted" }, 8))));
  expect(field("pipeline_id").value).toBe("newer-local"); expect(container.textContent).toContain("revision 8"); expect(container.textContent).toContain("Newer local edits are retained");
  await click("Reload saved"); await input("ensemble_parameters", "{ local invalid"); await act(async () => resolve(response(draft(manifest, 9))));
  expect(field("ensemble_parameters").value).toBe("{ local invalid"); expect(button("Save draft").disabled).toBe(true);
});
it("keeps rejected YAML local and renders real server node issues without replacing form", async () => {
  let mode = "syntax"; network((url, options) => {
    if (url.endsWith("/validate")) return mode === "syntax" ? new Response(JSON.stringify({ detail: "PRIVATE malformed YAML" }), { status: 400 }) : response({ ...validation(JSON.parse(String(options.body)).manifest ?? manifest), valid: false, errors: [{ code: "MISSING_INPUT", node_id: "ds", port: "MarketObservation", message: "No source" }] });
    return response(draft());
  }); await load(); await input("Pipeline YAML", "bad: ["); await click("Apply YAML to manifest"); expect(field("Pipeline YAML").value).toBe("bad: ["); expect(field("pipeline_id").value).toBe("test-pipeline"); expect(container.textContent).not.toContain("PRIVATE");
  await click("Discard unparsed YAML"); mode = "node"; await click("Validate manifest"); expect(container.querySelector(".wb-node")?.textContent).toContain("MISSING_INPUT · MarketObservation · No source");
});
it("rejects malformed JSON field shapes without corrupting canonical components", async () => {
  const fetcher = network(); await load(); await input("component_refs", "null"); expect(field("component_refs").getAttribute("aria-invalid")).toBe("true"); expect(button("Save draft").disabled).toBe(true);
  await input("component_refs", JSON.stringify([ref])); await click("Save draft"); const payload = JSON.parse(String(fetcher.mock.calls.find(call => call[1].method === "PATCH")![1].body)).manifest;
  expect(payload.component_refs).toEqual([ref]);
});
it("publishes exact immutable identity and never labels qualification", async () => {
  const fetcher = network(); await load(); await click("Publish pipeline"); expect(container.textContent).toContain("Immutable pipeline published"); expect(container.textContent).toContain("Publication is not runtime or Production qualification");
  expect(JSON.parse(String(fetcher.mock.calls.find(call => call[0].endsWith("/publish"))![1].body))).toEqual({ expected_revision: 7 });
  await input("version", "test-v2"); expect(container.textContent).not.toContain("Immutable pipeline published"); expect(button("Publish pipeline").disabled).toBe(true);
});
it("creates a durable draft only from server parsed supplied input with returned revision", async () => {
  const fetcher = network((url, options) => url.endsWith("/validate") ? response(validation()) : response(draft(JSON.parse(String(options.body)).manifest, 23, "new/test")));
  await render(); await input("Pipeline YAML", "TEST ONLY imported manifest"); await click("Apply YAML to manifest"); await click("Save draft");
  expect(container.textContent).toContain("new/test"); expect(container.textContent).toContain("revision 23"); expect(fetcher.mock.calls.find(call => call[0].endsWith("/drafts"))![1].method).toBe("POST");
});
it("distinguishes unavailable registries, exact source refs and unknown coverage", async () => {
  const datasetRef = { ...ref, kind: "dataset", id: "actual-dataset" };
  vi.stubGlobal("fetch", vi.fn(async (url: string) => {
    if (url.includes("?limit=")) { const collection = url.split("/").at(-1)!.split("?")[0]; return collection === "datasets" ? response({ collection, items: [{ id: "lookup-dataset", artifact_ref: datasetRef }], next_cursor: null, total_count: 1 }) : new Response(JSON.stringify({ status: "UNAVAILABLE", data: null })); }
    if (url.includes("/coverage/")) return response({ dataset_id: "lookup-dataset", artifact_ref: datasetRef, requested_start: "2026-01-01T00:00:00Z", requested_end: "2026-02-01T00:00:00Z", per_pair: { test_pair: { bar_count: 3, duplicate_count: 0 } }, top_exclusions: null });
    return response({ id: "lookup-dataset", artifact_ref: datasetRef, manifest: { pair: "test_pair", timeframe: "test_1h" } });
  })); await render(); expect(container.textContent).toContain("strategies registry unavailable"); await input("datasets registry", "lookup-dataset");
  expect(container.textContent).toContain("actual-dataset"); expect(container.querySelector(".wb-coverage")?.textContent).toContain("eligibleUNKNOWN"); expect(container.querySelector(".wb-coverage")?.textContent).toContain("Top exclusions · UNKNOWN");
  await click("New manifest"); await click("Use dataset constraints"); expect(JSON.parse(field("component_refs").value)).toEqual([]); expect(JSON.parse(field("dataset_timeframe_constraints").value)).toEqual({ test_pair: ["test_1h"] }); expect(button("Save draft").disabled).toBe(true);
});
it("aborts pending mutation on unmount and ignores its late result", async () => {
  let resolve!: (value: Response) => void; let signal!: AbortSignal;
  network((_url, options) => options.method === "PATCH" ? new Promise<Response>(done => { resolve = done; signal = options.signal as AbortSignal; }) : response(draft()));
  await load(); await input("pipeline_id", "pending-local"); await click("Save draft"); await act(async () => root.unmount()); expect(signal.aborted).toBe(true);
  await act(async () => resolve(response(draft(manifest, 8)))); expect(container.textContent).toBe(""); root = createRoot(container);
});
it("rejects incompatible graph edges and server cycles without losing nodes", async () => {
  network((url, options) => url.endsWith("/validate") ? response({ ...validation(JSON.parse(String(options.body)).manifest), valid: false, errors: [{ code: "PIPELINE_CYCLE", node_id: null, port: null, message: "Cycle rejected" }] }) : response(draft()));
  await load(); await input("Node ID", "model"); await input("Node kind", "ml"); await click("Add node"); await input("Edge source", "ds"); await input("Edge target", "model"); await click("Connect typed nodes");
  expect(container.textContent).toContain("compatible typed ports"); expect(container.querySelectorAll(".wb-edges li")).toHaveLength(0); await click("Validate manifest"); expect(container.textContent).toContain("PIPELINE_CYCLE"); expect(container.querySelectorAll('svg g[role="button"]')).toHaveLength(2);
});
it("labels parsed YAML as a stale snapshot after newer form edits", async () => {
  network(); await render(); await input("Pipeline YAML", "TEST ONLY supplied YAML"); await click("Apply YAML to manifest");
  await input("pipeline_id", "newer-form-identity"); expect(container.textContent).toContain("YAML snapshot does not include newer form edits");
});
it("preserves manifest on legacy rejection, owner unavailability and malformed saved response", async () => {
  let failure = 400; network((_url, options) => options.method === "PATCH" ? failure === 200 ? response({ ...draft(), revision: 0 }) : new Response(JSON.stringify({ detail: "PRIVATE" }), { status: failure }) : response(draft()));
  await load(); await input("pipeline_id", "retained-local");
  for (const status of [400, 503, 200]) { failure = status; await click("Save draft"); expect(field("pipeline_id").value).toBe("retained-local"); expect(container.textContent).not.toContain("PRIVATE"); expect(button("Save draft").disabled).toBe(false); }
});
it("fences out-of-order source detail and coverage requests", async () => {
  const deferred: Record<string, (value: Response) => void> = {}; const signals: Record<string, AbortSignal> = {};
  vi.stubGlobal("fetch", vi.fn(async (url: string, options: RequestInit) => {
    if (url.includes("?limit=")) { const collection = url.split("/").at(-1)!.split("?")[0]; return response({ collection, items: collection === "datasets" ? [{ id: "one" }, { id: "two" }] : [], next_cursor: null, total_count: collection === "datasets" ? 2 : 0 }); }
    signals[url] = options.signal as AbortSignal; return new Promise<Response>(done => { deferred[url] = done; });
  })); await render(); await input("datasets registry", "one"); await input("datasets registry", "two");
  expect(signals["/api/v1/research/datasets/one"].aborted).toBe(true); expect(signals["/api/v1/research/coverage/one"].aborted).toBe(true);
  await act(async () => { deferred["/api/v1/research/datasets/two"](response({ id: "two", artifact_ref: { ...ref, id: "fresh-ref" } })); deferred["/api/v1/research/coverage/two"](response({ dataset_id: "two", requested_start: "2026-01-01T00:00:00Z", requested_end: "2026-02-01T00:00:00Z", per_pair: {}, top_exclusions: null })); });
  await act(async () => { deferred["/api/v1/research/datasets/one"](response({ id: "one", artifact_ref: { ...ref, id: "obsolete-ref" } })); deferred["/api/v1/research/coverage/one"](response({ dataset_id: "one", requested_start: "2026-01-01T00:00:00Z", requested_end: "2026-02-01T00:00:00Z", per_pair: { obsolete_pair: {} }, top_exclusions: null })); });
  expect(container.textContent).toContain("fresh-ref"); expect(container.textContent).not.toContain("obsolete-ref"); expect(container.textContent).not.toContain("obsolete_pair");
});
it("rejects nonfinite JSON parameters before semantic serialization can turn them into null", async () => {
  network(); await load(); await input("ensemble_parameters", '{"threshold":1e999}');
  expect(field("ensemble_parameters").getAttribute("aria-invalid")).toBe("true"); expect(button("Save draft").disabled).toBe(true);
});
it("reopens a real immutable pipeline manifest as unsaved draft input", async () => {
  const pipelineRef = { ...ref, kind: "pipeline_manifest", id: manifest.pipeline_id };
  const fetcher = vi.fn(async (url: string) => {
    if (url.includes("?limit=")) { const collection = url.split("/").at(-1)!.split("?")[0]; return response({ collection, items: collection === "pipelines" ? [{ id: "published-lookup", artifact_ref: pipelineRef, status: "PUBLISHED" }] : [], next_cursor: null, total_count: collection === "pipelines" ? 1 : 0 }); }
    return response({ id: "published-lookup", artifact_ref: pipelineRef, status: "PUBLISHED", manifest });
  }); vi.stubGlobal("fetch", fetcher); await render(); await input("pipelines registry", "published-lookup"); await click("Load selected pipeline");
  expect(field("pipeline_id").value).toBe(manifest.pipeline_id); expect(container.textContent).toContain("Published manifest reopened as unsaved draft input"); expect(button("Publish pipeline").disabled).toBe(true);
  expect(fetcher.mock.calls.some(call => call[0].includes("/drafts/"))).toBe(false);
});
it("refreshes current identity before CAS clone recovery without adopting over unsaved inputs", async () => {
  let serverRevision = 7; const cloneRevisions: number[] = [];
  network((url, options) => {
    if (options.method === "PATCH") return new Response("{}", { status: 409 });
    if (url.endsWith("/clone")) {
      const revision = JSON.parse(String(options.body)).expected_revision; cloneRevisions.push(revision);
      return revision === serverRevision ? response(draft(manifest, 1, "new-clone")) : new Response("{}", { status: 409 });
    }
    return response(draft(manifest, serverRevision));
  }); await load(); serverRevision = 8; await input("pipeline_id", "retained-local"); await click("Save draft");
  const graphNode = container.querySelector('g[role="button"]')!;
  await act(async () => graphNode.dispatchEvent(new KeyboardEvent("keydown", { key: "ArrowRight", bubbles: true })));
  const originalLayout = graphNode.getAttribute("transform");
  await input("ensemble_parameters", "{ unsaved-json"); await input("Pipeline YAML", "unsaved: [yaml"); await click("Clone saved");
  expect(cloneRevisions).toEqual([8]); expect(container.textContent).toContain("new-clone"); expect(field("pipeline_id").value).toBe("retained-local");
  expect(field("ensemble_parameters").value).toBe("{ unsaved-json"); expect(field("Pipeline YAML").value).toBe("unsaved: [yaml");
  expect(container.querySelector('g[role="button"]')!.getAttribute("transform")).toBe(originalLayout);
  expect(container.textContent).not.toContain("Conflict requires explicit recovery");
});
it.each(["draft@B", ""])("cancels obsolete pipeline load when selection changes to %s and allows later B load", async nextSelection => {
  let resolveA!: (value: Response) => void; let signalA!: AbortSignal;
  vi.stubGlobal("fetch", vi.fn(async (url: string, options: RequestInit) => {
    if (url.includes("?limit=")) { const collection = url.split("/").at(-1)!.split("?")[0]; return response({ collection, items: collection === "pipelines" ? [{ id: "draft@A", draft_id: "A" }, { id: "draft@B", draft_id: "B" }] : [], next_cursor: null, total_count: collection === "pipelines" ? 2 : 0 }); }
    if (url.endsWith("draft%40A")) return response({ id: "draft@A", draft_id: "A" });
    if (url.endsWith("draft%40B")) return response({ id: "draft@B", draft_id: "B" });
    if (url.endsWith("/drafts/A")) { signalA = options.signal as AbortSignal; return new Promise<Response>(done => { resolveA = done; }); }
    return response(draft({ ...manifest, pipeline_id: "pipeline-B" }, 3, "B"));
  })); await render(); await input("pipelines registry", "draft@A"); await click("Load selected pipeline"); await input("pipelines registry", nextSelection);
  expect(signalA.aborted).toBe(true); expect(container.textContent).not.toContain("Load pipeline pending");
  if (!nextSelection) await input("pipelines registry", "draft@B");
  expect(button("Load selected pipeline").disabled).toBe(false); await click("Load selected pipeline"); expect(field("pipeline_id").value).toBe("pipeline-B");
  await act(async () => resolveA(response(draft({ ...manifest, pipeline_id: "obsolete-A" }, 7, "A"))));
  expect(field("pipeline_id").value).toBe("pipeline-B"); expect(container.textContent).not.toContain("obsolete-A");
  expect(container.textContent).not.toContain("pending…");
});
it("leaves a new CAS race during clone explicit and preserves local edits", async () => {
  let reads = 0; const cloneRevisions: number[] = [];
  network((url, options) => {
    if (url.endsWith("/clone")) { cloneRevisions.push(JSON.parse(String(options.body)).expected_revision); return new Response("{}", { status: 409 }); }
    return response(draft(manifest, ++reads === 1 ? 7 : 8));
  }); await load(); await input("pipeline_id", "retained-after-race"); await click("Clone saved");
  expect(cloneRevisions).toEqual([8]); expect(field("pipeline_id").value).toBe("retained-after-race"); expect(container.textContent).toContain("Conflict requires explicit recovery"); expect(button("Clone saved").disabled).toBe(false);
});
it("fences a late clone identity read after unmount without issuing a clone mutation", async () => {
  let resolve!: (value: Response) => void; let signal!: AbortSignal; let reads = 0;
  const fetcher = network((_url, options) => ++reads === 1 ? response(draft()) : new Promise<Response>(done => { resolve = done; signal = options.signal as AbortSignal; }));
  await load(); await click("Clone saved"); await act(async () => root.unmount()); expect(signal.aborted).toBe(true);
  await act(async () => resolve(response(draft(manifest, 8)))); expect(fetcher.mock.calls.some(call => call[0].endsWith("/clone"))).toBe(false); root = createRoot(container);
});
it("does not cancel pending save when unrelated dataset or strategy selection changes", async () => {
  let resolve!: (value: Response) => void; let signal!: AbortSignal;
  vi.stubGlobal("fetch", vi.fn(async (url: string, options: RequestInit) => {
    if (url.includes("?limit=")) { const collection = url.split("/").at(-1)!.split("?")[0]; const items = collection === "pipelines" ? [{ id: "draft@opaque", draft_id: "draft/test" }] : ["datasets", "strategies"].includes(collection) ? [{ id: "source" }] : []; return response({ collection, items, next_cursor: null, total_count: items.length }); }
    if (url.endsWith("draft%40opaque")) return response({ id: "draft@opaque", draft_id: "draft/test" });
    if (url.includes("/coverage/")) return new Response(JSON.stringify({ status: "UNAVAILABLE", data: null }));
    if (url.endsWith("/source")) return response({ id: "source" });
    if (options.method === "PATCH") { signal = options.signal as AbortSignal; return new Promise<Response>(done => { resolve = done; }); }
    return response(draft());
  })); await load(); await input("pipeline_id", "pending-save"); await click("Save draft"); await input("datasets registry", "source"); await input("strategies registry", "source");
  expect(signal.aborted).toBe(false); expect(container.textContent).toContain("Save draft pending"); await act(async () => resolve(response(draft({ ...manifest, pipeline_id: "pending-save" }, 8))));
  expect(field("pipeline_id").value).toBe("pending-save"); expect(container.textContent).toContain("revision 8"); expect(container.textContent).not.toContain("pending…");
});
