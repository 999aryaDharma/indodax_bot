import { afterEach, expect, it, vi } from "vitest";
import { clonePipelineDraft, getPipelineDraft, getPipelineYaml, publishPipelineDraft, savePipelineDraft, validatePipeline, type PipelineManifest } from "./researchWorkbench";
afterEach(() => vi.unstubAllGlobals());
it("rejects malformed durable identities at the HTTP boundary", async () => {
  vi.stubGlobal("fetch", vi.fn().mockResolvedValue(new Response(JSON.stringify({ status: "AVAILABLE", data: { draft_id: "draft", revision: 0, digest: "fake", manifest: {} } }))));
  await expect(getPipelineDraft("draft")).rejects.toThrow("malformed");
});
// Synthetic TEST ONLY identities. No current source, cost or qualification claims.
const ref = { kind: "policy", id: "test-policy", version: "test-v1", schema_version: "v1", sha256: "b".repeat(64) };
const manifest: PipelineManifest = { pipeline_id: "test-pipeline", version: "test-v1", schema_version: "v1", nodes: [{ node_id: "ds", kind: "dataset_input", output_port: "MarketObservation" }], edges: [], component_refs: [], dataset_timeframe_constraints: {}, ensemble_parameters: {}, sizing_policy_ref: ref, exit_policy_ref: ref, risk_policy_ref: ref, cost_policy_ref: ref, execution_policy_ref: ref };
const saved = { draft_id: "opaque/id ?", revision: 7, digest: "a".repeat(64), manifest };
const reply = (data: unknown, status = 200) => new Response(JSON.stringify({ status: "AVAILABLE", data }), { status });
it("uses exact Research requests, encoded IDs and server revisions for every action", async () => {
  const fetcher = vi.fn().mockResolvedValueOnce(reply(saved)).mockResolvedValueOnce(reply({ ...saved, revision: 8 }))
    .mockResolvedValueOnce(reply({ valid: false, errors: [{ code: "NODE_INVALID", node_id: "ds", port: null, message: "Reject" }], resolved_refs: [ref], evaluation_order: [], manifest, digest: saved.digest }))
    .mockResolvedValueOnce(reply({ ...saved, yaml: "supplied: yaml" })).mockResolvedValueOnce(reply({ ...saved, draft_id: "new-draft" }))
    .mockResolvedValueOnce(reply({ artifact_ref: { ...ref, kind: "pipeline_manifest", id: manifest.pipeline_id, version: manifest.version, sha256: saved.digest } }));
  vi.stubGlobal("fetch", fetcher); const signal = new AbortController().signal;
  expect(await getPipelineDraft(saved.draft_id, signal)).toEqual(saved);
  expect((await savePipelineDraft(manifest, saved, signal)).revision).toBe(8);
  expect((await validatePipeline({ yaml: "supplied: yaml" }, signal)).valid).toBe(false);
  await getPipelineYaml(saved, signal); expect((await clonePipelineDraft(saved, signal)).draft_id).toBe("new-draft"); await publishPipelineDraft(saved, signal);
  expect(fetcher.mock.calls.map(call => call[0])).toEqual(["/api/v1/research/pipelines/drafts/opaque%2Fid%20%3F", "/api/v1/research/pipelines/drafts/opaque%2Fid%20%3F?expected_revision=7", "/api/v1/research/pipelines/validate", "/api/v1/research/pipelines/drafts/opaque%2Fid%20%3F/yaml", "/api/v1/research/pipelines/drafts/opaque%2Fid%20%3F/clone", "/api/v1/research/pipelines/drafts/opaque%2Fid%20%3F/publish"]);
  expect(fetcher.mock.calls.every(call => call[1].credentials === "omit" && call[1].signal === signal)).toBe(true);
  expect(JSON.parse(fetcher.mock.calls[4][1].body)).toEqual({ expected_revision: 7 });
});
it("accepts legacy rejection and optional node report without exposing backend detail", async () => {
  const validation = { valid: false, errors: [{ code: "NODE_INVALID", node_id: "ds", port: null, message: "Missing input" }], resolved_refs: [], evaluation_order: [] };
  vi.stubGlobal("fetch", vi.fn().mockResolvedValueOnce(new Response(JSON.stringify({ detail: "PRIVATE host/path" }), { status: 400 })).mockResolvedValueOnce(new Response(JSON.stringify({ detail: "PRIVATE", validation }), { status: 400 })).mockResolvedValueOnce(new Response("PRIVATE", { status: 409 })));
  await expect(savePipelineDraft(manifest, null)).rejects.toMatchObject({ code: "INVALID_MANIFEST", message: "Pipeline manifest was rejected. Local edits are retained." });
  await expect(savePipelineDraft(manifest, null)).rejects.toMatchObject({ validation });
  await expect(clonePipelineDraft(saved)).rejects.toMatchObject({ code: "CONFLICT" });
});
it.each([0, -1, 1.5, Number.MAX_SAFE_INTEGER + 1])("rejects invalid revision %s", async revision => {
  vi.stubGlobal("fetch", vi.fn().mockResolvedValue(reply({ ...saved, revision })));
  await expect(getPipelineDraft(saved.draft_id)).rejects.toThrow("malformed");
});
it("rejects missing schema versions, graph layout, identity mismatch and same-ID clones", async () => {
  const badRef = { ...ref } as Partial<typeof ref>; delete badRef.schema_version;
  vi.stubGlobal("fetch", vi.fn().mockResolvedValueOnce(reply({ ...saved, manifest: { ...manifest, sizing_policy_ref: badRef } }))
    .mockResolvedValueOnce(reply({ ...saved, manifest: { ...manifest, nodes: [{ ...manifest.nodes[0], x: 30 }] } }))
    .mockResolvedValueOnce(reply({ ...saved, draft_id: "wrong" })).mockResolvedValueOnce(reply(saved)));
  await expect(getPipelineDraft(saved.draft_id)).rejects.toThrow("malformed"); await expect(getPipelineDraft(saved.draft_id)).rejects.toThrow("malformed");
  await expect(getPipelineDraft(saved.draft_id)).rejects.toThrow("malformed"); await expect(clonePipelineDraft(saved)).rejects.toThrow("malformed");
});
it("preserves abort and sanitizes unavailable/malformed responses", async () => {
  const controller = new AbortController(); controller.abort();
  vi.stubGlobal("fetch", vi.fn().mockRejectedValueOnce(new DOMException("Aborted", "AbortError")).mockRejectedValueOnce(new Error("PRIVATE"))
    .mockResolvedValueOnce(new Response("PRIVATE", { status: 503 })).mockResolvedValueOnce(new Response("invalid json")));
  await expect(getPipelineDraft("id", controller.signal)).rejects.toMatchObject({ name: "AbortError" });
  await expect(getPipelineDraft("id")).rejects.toThrow("unreachable"); await expect(getPipelineDraft("id")).rejects.toThrow("unavailable"); await expect(getPipelineDraft("id")).rejects.toThrow("malformed");
});
