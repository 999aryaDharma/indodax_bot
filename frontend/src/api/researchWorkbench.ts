export type ArtifactRef = { kind: string; id: string; version: string; sha256: string; schema_version: string };
export type PipelineNode = { node_id: string; kind: string; output_port: string };
export type PipelineEdge = { source_node: string; source_port: string; target_node: string; target_port: string };
export const policyFields = ["sizing_policy_ref", "exit_policy_ref", "risk_policy_ref", "cost_policy_ref", "execution_policy_ref"] as const;
export type PipelineManifest = {
  pipeline_id: string; version: string; schema_version: string;
  nodes: PipelineNode[]; edges: PipelineEdge[]; component_refs: ArtifactRef[];
  dataset_timeframe_constraints: Record<string, string[]>; ensemble_parameters: Record<string, unknown>;
} & Record<typeof policyFields[number], ArtifactRef>;
export type PipelineDraft = { draft_id: string; revision: number; digest: string; manifest: PipelineManifest };
export type ValidationIssue = { code: string; node_id: string | null; port: string | null; message: string };
export type ValidationReport = { valid: boolean; errors: ValidationIssue[]; resolved_refs: ArtifactRef[]; evaluation_order: string[] };
export type PipelineValidation = ValidationReport & { manifest: PipelineManifest; digest: string };
export type PipelineYaml = { draft_id: string; revision: number; digest: string; yaml: string };
const record = (v: unknown): v is Record<string, unknown> => typeof v === "object" && v !== null && !Array.isArray(v);
const text = (v: unknown): v is string => typeof v === "string" && v.trim().length > 0;
const hash = (v: unknown): v is string => typeof v === "string" && /^[a-f0-9]{64}$/.test(v);
export function isFiniteJson(v: unknown): boolean {
  if (typeof v === "number") return Number.isFinite(v);
  if (Array.isArray(v)) return v.every(isFiniteJson);
  if (record(v)) return Object.values(v).every(isFiniteJson);
  return v === null || typeof v === "string" || typeof v === "boolean";
}
const exact = (v: Record<string, unknown>, keys: readonly string[]) => Object.keys(v).every(key => keys.includes(key)) && keys.every(key => key in v);
export function isArtifactRef(v: unknown): v is ArtifactRef {
  return record(v) && exact(v, ["kind", "id", "version", "sha256", "schema_version"])
    && ["kind", "id", "version", "schema_version"].every(key => text(v[key]) && !/[/\\:]|\.\./.test(String(v[key]))) && hash(v.sha256);
}
export function isPipelineManifest(v: unknown): v is PipelineManifest {
  return record(v) && exact(v, ["pipeline_id", "version", "schema_version", "nodes", "edges", "component_refs", "dataset_timeframe_constraints", "ensemble_parameters", ...policyFields])
    && ["pipeline_id", "version", "schema_version"].every(key => text(v[key])) && !/[/\\:]|\.\./.test(String(v.pipeline_id))
    && Array.isArray(v.nodes) && v.nodes.every(node => record(node) && exact(node, ["node_id", "kind", "output_port"]) && Object.values(node).every(text))
    && Array.isArray(v.edges) && v.edges.every(edge => record(edge) && exact(edge, ["source_node", "source_port", "target_node", "target_port"]) && Object.values(edge).every(text))
    && Array.isArray(v.component_refs) && v.component_refs.every(isArtifactRef) && policyFields.every(key => isArtifactRef(v[key]))
    && record(v.dataset_timeframe_constraints) && Object.values(v.dataset_timeframe_constraints).every(values => Array.isArray(values) && values.every(text)) && record(v.ensemble_parameters) && isFiniteJson(v.ensemble_parameters);
}
const revision = (v: unknown): v is number => Number.isSafeInteger(v) && Number(v) > 0;
const draft = (v: unknown): v is PipelineDraft => record(v) && text(v.draft_id) && revision(v.revision) && hash(v.digest) && isPipelineManifest(v.manifest);
function report(v: unknown): v is ValidationReport {
  return record(v) && typeof v.valid === "boolean" && Array.isArray(v.errors) && v.errors.every(issue => record(issue) && text(issue.code)
    && (issue.node_id === null || typeof issue.node_id === "string") && (issue.port === null || typeof issue.port === "string") && typeof issue.message === "string")
    && Array.isArray(v.resolved_refs) && v.resolved_refs.every(isArtifactRef) && Array.isArray(v.evaluation_order) && v.evaluation_order.every(text);
}
export class WorkbenchError extends Error {
  constructor(readonly code: string, message: string, readonly validation?: ValidationReport) { super(message); }
}
async function request<T>(path: string, method: "GET" | "POST" | "PATCH", body: unknown, check: (v: unknown) => v is T, signal?: AbortSignal): Promise<T> {
  let response: Response;
  try { response = await fetch(`/api/v1/research/pipelines/${path}`, { method, headers: { Accept: "application/json", ...(body === undefined ? {} : { "Content-Type": "application/json" }) }, body: body === undefined ? undefined : JSON.stringify(body), credentials: "omit", cache: "no-store", signal }); }
  catch (error) { if (signal?.aborted || (error instanceof Error && error.name === "AbortError")) throw error; throw new WorkbenchError("API_UNAVAILABLE", "Research draft service is unreachable. Local edits are retained."); }
  const value: unknown = await response.json().catch(() => null);
  if (!response.ok) {
    const validation = record(value) && report(value.validation) ? value.validation : undefined;
    const code = response.status === 409 ? "CONFLICT" : response.status === 400 ? "INVALID_MANIFEST" : response.status === 404 ? "NOT_FOUND" : "REQUEST_FAILED";
    const message = response.status === 409 ? "Saved revision or immutable version conflicts. Local edits are retained." : response.status === 400 ? "Pipeline manifest was rejected. Local edits are retained." : response.status === 404 ? "Research draft was not found. Local edits are retained." : "Research draft service is unavailable. Local edits are retained.";
    throw new WorkbenchError(code, message, validation);
  }
  if (!record(value) || value.status !== "AVAILABLE" || !check(value.data)) throw new WorkbenchError("INVALID_RESPONSE", "Research draft service returned malformed data. Local edits are retained.");
  return value.data;
}
const idPath = (id: string) => `drafts/${encodeURIComponent(id)}`;
export const getPipelineDraft = (id: string, signal?: AbortSignal) => request(idPath(id), "GET", undefined, (v): v is PipelineDraft => draft(v) && v.draft_id === id, signal);
export const validatePipeline = (input: { manifest: PipelineManifest } | { yaml: string }, signal?: AbortSignal) => request("validate", "POST", input, (v): v is PipelineValidation => record(v) && isPipelineManifest(v.manifest) && hash(v.digest) && report(v), signal);
export const savePipelineDraft = (manifest: PipelineManifest, saved: PipelineDraft | null, signal?: AbortSignal) => request(saved ? `${idPath(saved.draft_id)}?expected_revision=${saved.revision}` : "drafts", saved ? "PATCH" : "POST", { manifest }, (v): v is PipelineDraft => draft(v) && (!saved || (v.draft_id === saved.draft_id && v.revision > saved.revision)), signal);
export const getPipelineYaml = (saved: PipelineDraft, signal?: AbortSignal) => request(`${idPath(saved.draft_id)}/yaml`, "GET", undefined, (v): v is PipelineYaml => record(v) && v.draft_id === saved.draft_id && revision(v.revision) && hash(v.digest) && typeof v.yaml === "string", signal);
export const clonePipelineDraft = (saved: PipelineDraft, signal?: AbortSignal) => request(`${idPath(saved.draft_id)}/clone`, "POST", { expected_revision: saved.revision }, (v): v is PipelineDraft => draft(v) && v.draft_id !== saved.draft_id, signal);
export const publishPipelineDraft = (saved: PipelineDraft, signal?: AbortSignal) => request(`${idPath(saved.draft_id)}/publish`, "POST", { expected_revision: saved.revision }, (v): v is { artifact_ref: ArtifactRef } => record(v) && isArtifactRef(v.artifact_ref) && v.artifact_ref.kind === "pipeline_manifest" && v.artifact_ref.id === saved.manifest.pipeline_id && v.artifact_ref.version === saved.manifest.version && v.artifact_ref.sha256 === saved.digest && v.artifact_ref.schema_version === saved.manifest.schema_version, signal);
