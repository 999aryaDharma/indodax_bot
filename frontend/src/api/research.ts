export const researchCollections = ["datasets", "strategies", "models", "pipelines", "experiments", "backtests", "candidates", "tournament", "agents", "portfolio-shadow", "promotions"] as const;
export type ResearchCollection = typeof researchCollections[number];
export type ResearchItem = Record<string, unknown>;
export type ResearchEnvelope<T> = { status: "AVAILABLE" | "PARTIAL" | "EMPTY" | "UNAVAILABLE" | "UNKNOWN"; data: T | null };
export type ResearchList = { collection: ResearchCollection; items: ResearchItem[]; next_cursor: string | null; total_count: number };
export type ResearchCoverage = { dataset_id: string; artifact_ref?: ResearchItem; requested_start: string; requested_end: string; per_pair: Record<string, ResearchItem>; top_exclusions: ResearchItem[] | null; untracked_error_rate?: string | number | null };
export const researchFields = ["id", "experiment_id", "name", "status", "candidate_id", "agent_id", "cohort_id", "run_id", "request_id", "dataset_id", "pipeline_id", "strategy_id", "digest", "candidate_digest", "artifact_hash", "dataset_hash", "strategy_hash", "model_hash", "git_sha", "namespace", "pair", "source", "source_revision", "as_of", "source_updated_at", "freshness", "created_at_utc", "updated_at_utc", "requested_at_utc", "purpose", "reason", "actor", "stage", "is_qualified", "rank", "score", "sharpe_ratio", "max_drawdown", "win_rate", "net_return", "equity", "fees", "closed_trades", "forward_days", "requested_bars", "actual_bars", "missing", "excluded_bars", "eligible"] as const;
export class ResearchError extends Error {
  constructor(readonly code: string, message: string) { super(message); }
}
export function researchIdentity(item: ResearchItem): string { return String(item.id ?? item.experiment_id ?? item.candidate_id ?? item.agent_id ?? item.cohort_id ?? item.run_id ?? item.request_id ?? ""); }
export const isResearchCollection = (value: string): value is ResearchCollection => researchCollections.includes(value as ResearchCollection);
const record = (v: unknown): v is ResearchItem => typeof v === "object" && v !== null && !Array.isArray(v);
const text = (v: unknown): v is string => typeof v === "string" && v.length > 0;
const timestamp = (v: unknown) => typeof v === "string" && /(?:Z|[+-]\d{2}:\d{2})$/i.test(v) && Number.isFinite(Date.parse(v));
const counts = new Set(["rank", "closed_trades", "forward_days", "requested_bars", "actual_bars", "missing", "excluded_bars"]);
const decimals = new Set(["score", "sharpe_ratio", "max_drawdown", "win_rate", "net_return", "equity", "fees"]);
const decimal = (v: unknown): v is string => typeof v === "string" && /^[+-]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][+-]?\d+)?$/.test(v);
export const researchArtifactFields = ["artifact_ref", "quality_report_ref"] as const;
function artifact(v: unknown): boolean {
  return record(v) && ["kind", "id", "version", "schema_version"].every(key => text(v[key]) && !/[/\\:]|\.\./.test(String(v[key]))) && typeof v.sha256 === "string" && /^[a-f0-9]{64}$/.test(v.sha256);
}
function coveragePair(v: unknown): v is ResearchItem {
  return record(v) && fields(v) && ["actual_start", "actual_end"].every(key => v[key] === undefined || timestamp(v[key]))
    && ["bar_count", "duplicate_count"].every(key => v[key] === undefined || (Number.isSafeInteger(v[key]) && Number(v[key]) >= 0))
    && (v.quality_report_ref === undefined || artifact(v.quality_report_ref))
    && (v.missing_intervals === undefined || (Array.isArray(v.missing_intervals) && v.missing_intervals.every(interval => Array.isArray(interval) && interval.length === 2 && interval.every(timestamp) && Date.parse(interval[0]) < Date.parse(interval[1]))));
}
function fields(v: ResearchItem): boolean {
  return researchFields.every(key => {
    const value = v[key];
    if (value === undefined || value === null) return true;
    if (counts.has(key)) return Number.isSafeInteger(value) && Number(value) >= 0;
    if (decimals.has(key)) return decimal(value);
    if (["is_qualified", "eligible"].includes(key)) return typeof value === "boolean";
    if (["as_of", "source_updated_at", "created_at_utc", "updated_at_utc", "requested_at_utc"].includes(key)) return timestamp(value);
    return typeof value === "string";
  });
}
function validItem(v: unknown): v is ResearchItem {
  return record(v) && (text(v.id) || text(v.experiment_id)) && fields(v)
    && researchArtifactFields.every(key => v[key] == null || artifact(v[key]))
    && ["metadata", "metrics"].every(key => { const nested = v[key]; return nested === undefined || (record(nested) && fields(nested) && researchArtifactFields.every(field => nested[field] == null || artifact(nested[field]))); });
}
function checkCollection(collection: string) {
  if (!isResearchCollection(collection)) throw new ResearchError("UNKNOWN_COLLECTION", "Unknown Research collection.");
}
async function read<T>(path: string, validate: (v: unknown) => v is T, signal?: AbortSignal): Promise<ResearchEnvelope<T>> {
  let response: Response;
  try { response = await fetch(`/api/v1/research/${path}`, { method: "GET", headers: { Accept: "application/json" }, credentials: "omit", cache: "no-store", signal }); }
  catch (error) {
    if (signal?.aborted || (error instanceof Error && error.name === "AbortError")) throw error;
    throw new ResearchError("API_UNAVAILABLE", "Research API is unreachable.");
  }
  const body: unknown = await response.json().catch(() => null);
  if (!response.ok) {
    const detail = record(body) && typeof body.detail === "string" ? body.detail : "";
    if (response.status === 404 && detail === "Not Found") throw new ResearchError("ENDPOINT_NOT_SERVED", `The running Research API does not serve research/${path.split("?")[0]}. It was started before this build; restart the local stack to load the current API.`);
    if (response.status === 404) throw new ResearchError("NOT_FOUND", "Research record was not found.");
    throw new ResearchError("REQUEST_FAILED", `Research request failed (${response.status})${detail ? `: ${detail.replaceAll("_", " ").toLowerCase()}` : ""}.`);
  }
  if (!record(body) || !["AVAILABLE", "PARTIAL", "EMPTY", "UNAVAILABLE", "UNKNOWN"].includes(String(body.status)) || !("data" in body)) throw new ResearchError("INVALID_RESPONSE", "Research API returned malformed data.");
  if (["UNAVAILABLE", "UNKNOWN", "EMPTY"].includes(String(body.status))) return { status: body.status as ResearchEnvelope<T>["status"], data: null };
  if (!validate(body.data)) throw new ResearchError("INVALID_RESPONSE", "Research API returned malformed data.");
  return { status: body.status as ResearchEnvelope<T>["status"], data: body.data };
}
export async function getResearchCollection(collection: ResearchCollection, cursor: string | null = null, signal?: AbortSignal): Promise<ResearchEnvelope<ResearchList>> {
  checkCollection(collection);
  return read(`${collection}?limit=50${cursor === null ? "" : `&cursor=${encodeURIComponent(cursor)}`}`, (v): v is ResearchList => record(v) && v.collection === collection && Array.isArray(v.items) && v.items.every(validItem) && new Set(v.items.map(researchIdentity)).size === v.items.length && (v.next_cursor === null || text(v.next_cursor)) && Number.isSafeInteger(v.total_count) && Number(v.total_count) >= 0, signal);
}
export async function getResearchDetail(collection: ResearchCollection, id: string, signal?: AbortSignal): Promise<ResearchEnvelope<ResearchItem>> {
  checkCollection(collection);
  return read(`${collection}/${encodeURIComponent(id)}`, (v): v is ResearchItem => validItem(v) && researchIdentity(v) === id, signal);
}
export async function getResearchCoverage(id: string, signal?: AbortSignal): Promise<ResearchEnvelope<ResearchCoverage>> {
  return read(`coverage/${encodeURIComponent(id)}`, (v): v is ResearchCoverage => record(v) && text(v.dataset_id) && coverageIdentity(v, id) && (v.artifact_ref === undefined || artifact(v.artifact_ref)) && timestamp(v.requested_start) && timestamp(v.requested_end) && Date.parse(String(v.requested_start)) < Date.parse(String(v.requested_end)) && record(v.per_pair) && Object.values(v.per_pair).every(coveragePair) && (v.top_exclusions === null || (Array.isArray(v.top_exclusions) && v.top_exclusions.every(p => record(p) && text(p.pair) && text(p.reason) && fields(p)))) && (v.untracked_error_rate === undefined || v.untracked_error_rate === null || (typeof v.untracked_error_rate === "number" && Number.isFinite(v.untracked_error_rate)) || (typeof v.untracked_error_rate === "string" && /^\d+(?:\.\d+)?$/.test(v.untracked_error_rate))), signal);
}
function coverageIdentity(value: ResearchItem, lookup: string): boolean {
  if (!lookup.startsWith("artifact@")) return value.dataset_id === lookup;
  const ref = value.artifact_ref;
  if (!record(ref) || !artifact(ref) || ref.kind !== "dataset" || value.dataset_id !== ref.id) return false;
  const encode = (text: string) => btoa(Array.from(new TextEncoder().encode(text), byte => String.fromCharCode(byte)).join("")).replaceAll("+", "-").replaceAll("/", "_").replace(/=+$/, "");
  return lookup === `artifact@${encode(String(ref.id))}@${encode(String(ref.version))}@${ref.sha256}`;
}

export type ExperimentChildResult = {
  child_id: string;
  pair: string;
  status: string;
  capital: string | number;
  order_ids: string[];
  error_message: string | null;
  [key: string]: unknown;
};

export type ExperimentResultArtifact = {
  experiment_id: string;
  status: string;
  result_digest: string;
  runtime_plan_digest: string;
  artifact_sha256: string;
  children: ExperimentChildResult[];
  [key: string]: unknown;
};

export async function validateExperiment(id: string, signal?: AbortSignal): Promise<ResearchEnvelope<ResearchItem>> {
  let response: Response;
  try {
    response = await fetch(`/api/v1/research/experiments/${encodeURIComponent(id)}/validate`, {
      method: "POST",
      headers: { Accept: "application/json" },
      credentials: "omit",
      cache: "no-store",
      signal,
    });
  } catch (error) {
    if (signal?.aborted || (error instanceof Error && error.name === "AbortError")) throw error;
    throw new ResearchError("API_UNAVAILABLE", "Research API is unreachable.");
  }
  if (!response.ok) throw new ResearchError(response.status === 404 ? "NOT_FOUND" : "REQUEST_FAILED", `Validate experiment failed (${response.status}).`);
  const body: unknown = await response.json().catch(() => null);
  if (!record(body) || body.status !== "AVAILABLE" || !validItem(body.data)) {
    throw new ResearchError("INVALID_RESPONSE", "Research API returned malformed data.");
  }
  return { status: "AVAILABLE", data: body.data };
}

export async function runExperiment(id: string, signal?: AbortSignal): Promise<ResearchEnvelope<ResearchItem>> {
  let response: Response;
  try {
    response = await fetch(`/api/v1/research/experiments/${encodeURIComponent(id)}/run?background=true`, {
      method: "POST",
      headers: { Accept: "application/json" },
      credentials: "omit",
      cache: "no-store",
      signal,
    });
  } catch (error) {
    if (signal?.aborted || (error instanceof Error && error.name === "AbortError")) throw error;
    throw new ResearchError("API_UNAVAILABLE", "Research API is unreachable.");
  }
  if (!response.ok) throw new ResearchError(response.status === 404 ? "NOT_FOUND" : "REQUEST_FAILED", `Run experiment failed (${response.status}).`);
  const body: unknown = await response.json().catch(() => null);
  if (!record(body) || body.status !== "AVAILABLE" || !validItem(body.data)) {
    throw new ResearchError("INVALID_RESPONSE", "Research API returned malformed data.");
  }
  return { status: "AVAILABLE", data: body.data };
}

export type ExperimentManifestInput = {
  name: string;
  dataset_ref: Record<string, string>;
  pipeline_ref: Record<string, string>;
  policy_version: string;
  seed: number;
  pairs: string[];
  capital: string;
};

/** Registers an immutable experiment from a published pipeline and a dataset. It does not run it. */
export async function createExperiment(manifest: ExperimentManifestInput, signal?: AbortSignal): Promise<ResearchEnvelope<ResearchItem>> {
  let response: Response;
  try {
    response = await fetch("/api/v1/research/experiments", {
      method: "POST",
      headers: { Accept: "application/json", "Content-Type": "application/json" },
      body: JSON.stringify({ manifest }),
      credentials: "omit",
      cache: "no-store",
      signal,
    });
  } catch (error) {
    if (signal?.aborted || (error instanceof Error && error.name === "AbortError")) throw error;
    throw new ResearchError("API_UNAVAILABLE", "Research API is unreachable.");
  }
  if (!response.ok) {
    const detail: unknown = await response.json().catch(() => null);
    const reason = record(detail) && typeof detail.detail === "string" ? detail.detail : `status ${response.status}`;
    throw new ResearchError("REQUEST_FAILED", `Create experiment failed (${reason}).`);
  }
  const body: unknown = await response.json().catch(() => null);
  if (!record(body) || body.status !== "AVAILABLE" || !validItem(body.data)) {
    throw new ResearchError("INVALID_RESPONSE", "Research API returned malformed data.");
  }
  return { status: "AVAILABLE", data: body.data };
}

/** Compiles a published pipeline and a dataset into the runtime plan an experiment executes. */
export async function compileRuntimePlan(
  pipelineRef: Record<string, string>,
  datasetRef: Record<string, string>,
  seed: number,
  signal?: AbortSignal,
): Promise<{ ordered_feature_names: string[]; timeframe: string; universe: string[] }> {
  let response: Response;
  try {
    response = await fetch("/api/v1/research/pipelines/plans", {
      method: "POST",
      headers: { Accept: "application/json", "Content-Type": "application/json" },
      body: JSON.stringify({ pipeline_ref: pipelineRef, dataset_ref: datasetRef, seed }),
      credentials: "omit",
      cache: "no-store",
      signal,
    });
  } catch (error) {
    if (signal?.aborted || (error instanceof Error && error.name === "AbortError")) throw error;
    throw new ResearchError("API_UNAVAILABLE", "Research API is unreachable.");
  }
  const body: unknown = await response.json().catch(() => null);
  if (!response.ok) {
    const reason = record(body) && typeof body.detail === "string" ? body.detail : `status ${response.status}`;
    throw new ResearchError("PLAN_REJECTED", `This composition cannot run: ${reason}`);
  }
  if (!record(body) || body.status !== "AVAILABLE" || !record(body.data) || !Array.isArray(body.data.ordered_feature_names)) {
    throw new ResearchError("INVALID_RESPONSE", "Research API returned malformed data.");
  }
  return body.data as { ordered_feature_names: string[]; timeframe: string; universe: string[] };
}

export async function recoverExperiment(id: string, signal?: AbortSignal): Promise<ResearchEnvelope<ResearchItem>> {
  let response: Response;
  try {
    response = await fetch(`/api/v1/research/experiments/${encodeURIComponent(id)}/recover`, {
      method: "POST",
      headers: { Accept: "application/json" },
      credentials: "omit",
      cache: "no-store",
      signal,
    });
  } catch (error) {
    if (signal?.aborted || (error instanceof Error && error.name === "AbortError")) throw error;
    throw new ResearchError("API_UNAVAILABLE", "Research API is unreachable.");
  }
  if (!response.ok) throw new ResearchError(response.status === 404 ? "NOT_FOUND" : "REQUEST_FAILED", `Resume experiment failed (${response.status}).`);
  const body: unknown = await response.json().catch(() => null);
  if (!record(body) || body.status !== "AVAILABLE" || !validItem(body.data)) {
    throw new ResearchError("INVALID_RESPONSE", "Research API returned malformed data.");
  }
  return { status: "AVAILABLE", data: body.data };
}

export async function cancelExperiment(id: string, reason = "OPERATOR_CANCEL", signal?: AbortSignal): Promise<ResearchEnvelope<ResearchItem>> {
  let response: Response;
  try {
    response = await fetch(`/api/v1/research/experiments/${encodeURIComponent(id)}/cancel`, {
      method: "POST",
      headers: { Accept: "application/json", "Content-Type": "application/json" },
      body: JSON.stringify({ reason }),
      credentials: "omit",
      cache: "no-store",
      signal,
    });
  } catch (error) {
    if (signal?.aborted || (error instanceof Error && error.name === "AbortError")) throw error;
    throw new ResearchError("API_UNAVAILABLE", "Research API is unreachable.");
  }
  if (!response.ok) throw new ResearchError(response.status === 404 ? "NOT_FOUND" : response.status === 409 ? "CONFLICT" : "REQUEST_FAILED", `Cancel experiment failed (${response.status}).`);
  const body: unknown = await response.json().catch(() => null);
  if (!record(body) || body.status !== "AVAILABLE" || !validItem(body.data)) {
    throw new ResearchError("INVALID_RESPONSE", "Research API returned malformed data.");
  }
  return { status: "AVAILABLE", data: body.data };
}

export async function getExperimentResults(id: string, signal?: AbortSignal): Promise<ResearchEnvelope<ExperimentResultArtifact>> {
  let response: Response;
  try {
    response = await fetch(`/api/v1/research/experiments/${encodeURIComponent(id)}/results`, {
      method: "GET",
      headers: { Accept: "application/json" },
      credentials: "omit",
      cache: "no-store",
      signal,
    });
  } catch (error) {
    if (signal?.aborted || (error instanceof Error && error.name === "AbortError")) throw error;
    throw new ResearchError("API_UNAVAILABLE", "Research API is unreachable.");
  }
  if (!response.ok) throw new ResearchError(response.status === 404 ? "NOT_FOUND" : "REQUEST_FAILED", `Get experiment results failed (${response.status}).`);
  const body: unknown = await response.json().catch(() => null);
  if (!record(body) || body.status !== "AVAILABLE" || !record(body.data)) {
    throw new ResearchError("INVALID_RESPONSE", "Research API returned malformed data.");
  }
  return { status: "AVAILABLE", data: body.data as unknown as ExperimentResultArtifact };
}

export async function downloadExperimentArtifact(id: string, signal?: AbortSignal): Promise<Record<string, unknown>> {
  let response: Response;
  try {
    response = await fetch(`/api/v1/research/experiments/${encodeURIComponent(id)}/download`, {
      method: "GET",
      headers: { Accept: "application/json" },
      credentials: "omit",
      cache: "no-store",
      signal,
    });
  } catch (error) {
    if (signal?.aborted || (error instanceof Error && error.name === "AbortError")) throw error;
    throw new ResearchError("API_UNAVAILABLE", "Research API is unreachable.");
  }
  if (!response.ok) throw new ResearchError(response.status === 404 ? "NOT_FOUND" : "REQUEST_FAILED", `Download experiment artifact failed (${response.status}).`);
  const body: unknown = await response.json().catch(() => null);
  if (!record(body)) {
    throw new ResearchError("INVALID_RESPONSE", "Research API returned malformed data.");
  }
  return body as Record<string, unknown>;
}

export async function transitionCandidate(
  id: string,
  event: string,
  note = "",
  signal?: AbortSignal
): Promise<ResearchEnvelope<ResearchItem>> {
  let response: Response;
  try {
    response = await fetch(`/api/v1/research/candidates/${encodeURIComponent(id)}/transition`, {
      method: "POST",
      headers: { Accept: "application/json", "Content-Type": "application/json" },
      body: JSON.stringify({ event, note }),
      credentials: "omit",
      cache: "no-store",
      signal,
    });
  } catch (error) {
    if (signal?.aborted || (error instanceof Error && error.name === "AbortError")) throw error;
    throw new ResearchError("API_UNAVAILABLE", "Research API is unreachable.");
  }
  if (!response.ok) throw new ResearchError(response.status === 404 ? "NOT_FOUND" : "REQUEST_FAILED", `Transition candidate failed (${response.status}).`);
  const body: unknown = await response.json().catch(() => null);
  if (!record(body) || body.status !== "AVAILABLE" || !validItem(body.data)) {
    throw new ResearchError("INVALID_RESPONSE", "Research API returned malformed data.");
  }
  return { status: "AVAILABLE", data: body.data };
}

/** Run a shadow-admitted candidate as a forward agent; on the homelab the shadow feed applies it within a minute. */
export async function registerAgent(
  payload: { agent_id: string; candidate_id: string; candidate_version: string; pair: string; interval: string; initial_virtual_cash: string; cohort_id: string },
  signal?: AbortSignal
): Promise<ResearchEnvelope<ResearchItem>> {
  let response: Response;
  try {
    response = await fetch("/api/v1/research/agents", {
      method: "POST",
      headers: { Accept: "application/json", "Content-Type": "application/json" },
      body: JSON.stringify(payload),
      credentials: "omit",
      cache: "no-store",
      signal,
    });
  } catch (error) {
    if (signal?.aborted || (error instanceof Error && error.name === "AbortError")) throw error;
    throw new ResearchError("API_UNAVAILABLE", "Research API is unreachable.");
  }
  if (!response.ok) throw new ResearchError(response.status === 404 ? "NOT_FOUND" : "REQUEST_FAILED", `Register agent failed (${response.status}).`);
  const body: unknown = await response.json().catch(() => null);
  if (!record(body) || body.status !== "AVAILABLE" || !validItem(body.data)) {
    throw new ResearchError("INVALID_RESPONSE", "Research API returned malformed data.");
  }
  return { status: "AVAILABLE", data: body.data };
}

export async function startAgent(id: string, signal?: AbortSignal): Promise<ResearchEnvelope<ResearchItem>> {
  let response: Response;
  try {
    response = await fetch(`/api/v1/research/agents/${encodeURIComponent(id)}/start`, {
      method: "POST",
      headers: { Accept: "application/json" },
      credentials: "omit",
      cache: "no-store",
      signal,
    });
  } catch (error) {
    if (signal?.aborted || (error instanceof Error && error.name === "AbortError")) throw error;
    throw new ResearchError("API_UNAVAILABLE", "Research API is unreachable.");
  }
  if (!response.ok) throw new ResearchError(response.status === 404 ? "NOT_FOUND" : "REQUEST_FAILED", `Start agent failed (${response.status}).`);
  const body: unknown = await response.json().catch(() => null);
  if (!record(body) || body.status !== "AVAILABLE" || !validItem(body.data)) {
    throw new ResearchError("INVALID_RESPONSE", "Research API returned malformed data.");
  }
  return { status: "AVAILABLE", data: body.data };
}

export async function pauseAgent(id: string, signal?: AbortSignal): Promise<ResearchEnvelope<ResearchItem>> {
  let response: Response;
  try {
    response = await fetch(`/api/v1/research/agents/${encodeURIComponent(id)}/pause`, {
      method: "POST",
      headers: { Accept: "application/json" },
      credentials: "omit",
      cache: "no-store",
      signal,
    });
  } catch (error) {
    if (signal?.aborted || (error instanceof Error && error.name === "AbortError")) throw error;
    throw new ResearchError("API_UNAVAILABLE", "Research API is unreachable.");
  }
  if (!response.ok) throw new ResearchError(response.status === 404 ? "NOT_FOUND" : "REQUEST_FAILED", `Pause agent failed (${response.status}).`);
  const body: unknown = await response.json().catch(() => null);
  if (!record(body) || body.status !== "AVAILABLE" || !validItem(body.data)) {
    throw new ResearchError("INVALID_RESPONSE", "Research API returned malformed data.");
  }
  return { status: "AVAILABLE", data: body.data };
}

export async function recoverAgent(id: string, signal?: AbortSignal): Promise<ResearchEnvelope<ResearchItem>> {
  let response: Response;
  try {
    response = await fetch(`/api/v1/research/agents/${encodeURIComponent(id)}/recover`, {
      method: "POST",
      headers: { Accept: "application/json" },
      credentials: "omit",
      cache: "no-store",
      signal,
    });
  } catch (error) {
    if (signal?.aborted || (error instanceof Error && error.name === "AbortError")) throw error;
    throw new ResearchError("API_UNAVAILABLE", "Research API is unreachable.");
  }
  if (!response.ok) throw new ResearchError(response.status === 404 ? "NOT_FOUND" : "REQUEST_FAILED", `Recover agent failed (${response.status}).`);
  const body: unknown = await response.json().catch(() => null);
  if (!record(body) || body.status !== "AVAILABLE" || !validItem(body.data)) {
    throw new ResearchError("INVALID_RESPONSE", "Research API returned malformed data.");
  }
  return { status: "AVAILABLE", data: body.data };
}

export async function retireAgent(id: string, signal?: AbortSignal): Promise<ResearchEnvelope<ResearchItem>> {
  let response: Response;
  try {
    response = await fetch(`/api/v1/research/agents/${encodeURIComponent(id)}/retire`, {
      method: "POST",
      headers: { Accept: "application/json" },
      credentials: "omit",
      cache: "no-store",
      signal,
    });
  } catch (error) {
    if (signal?.aborted || (error instanceof Error && error.name === "AbortError")) throw error;
    throw new ResearchError("API_UNAVAILABLE", "Research API is unreachable.");
  }
  if (!response.ok) throw new ResearchError(response.status === 404 ? "NOT_FOUND" : "REQUEST_FAILED", `Retire agent failed (${response.status}).`);
  const body: unknown = await response.json().catch(() => null);
  if (!record(body) || body.status !== "AVAILABLE" || !validItem(body.data)) {
    throw new ResearchError("INVALID_RESPONSE", "Research API returned malformed data.");
  }
  return { status: "AVAILABLE", data: body.data };
}

export type TournamentLeaderboardData = {
  cohort_id: string;
  leaderboard: Record<string, unknown>[];
  exclusions: Record<string, unknown>[];
  [key: string]: unknown;
};

const metricText = (value: unknown): string => {
  if (!record(value)) return "UNAVAILABLE";
  if (value.value === null || value.validity !== "VALID") return `UNAVAILABLE${value.reason ? ` (${String(value.reason)})` : ""}`;
  return `${String(value.value)} ${String(value.unit ?? "")}`.trim();
};

/** The durable backend returns `entries`/`excluded_entries`; the drawer renders `leaderboard`/`exclusions`. */
function normalizeLeaderboard(data: ResearchItem): TournamentLeaderboardData {
  if (Array.isArray(data.leaderboard)) return data as TournamentLeaderboardData;
  const entries = Array.isArray(data.entries) ? data.entries.filter(record) : [];
  const excluded = Array.isArray(data.excluded_entries) ? data.excluded_entries.filter(record) : [];
  const cohort = record(data.cohort_ref) ? String(data.cohort_ref.id ?? "") : String(data.cohort_id ?? "");
  return {
    ...data,
    cohort_id: cohort,
    leaderboard: entries.map(row => ({
      rank: row.rank,
      agent_id: row.agent_id,
      max_drawdown: metricText(row.max_drawdown),
      win_rate: row.win_rate == null ? undefined : metricText(row.win_rate),
      closed_trades: row.closed_trades_count,
      forward_days: row.forward_days,
      is_qualified: row.qualified,
    })),
    exclusions: excluded.map(row => ({ agent_id: row.agent_id, reason: row.reason })),
  };
}

export async function getTournamentLeaderboard(cohortId: string, signal?: AbortSignal): Promise<ResearchEnvelope<TournamentLeaderboardData>> {
  let response: Response;
  try {
    response = await fetch(`/api/v1/research/tournament/${encodeURIComponent(cohortId)}/leaderboard`, {
      method: "GET",
      headers: { Accept: "application/json" },
      credentials: "omit",
      cache: "no-store",
      signal,
    });
  } catch (error) {
    if (signal?.aborted || (error instanceof Error && error.name === "AbortError")) throw error;
    throw new ResearchError("API_UNAVAILABLE", "Research API is unreachable.");
  }
  if (!response.ok) throw new ResearchError(response.status === 404 ? "NOT_FOUND" : "REQUEST_FAILED", `Get tournament leaderboard failed (${response.status}).`);
  const body: unknown = await response.json().catch(() => null);
  if (!record(body) || body.status !== "AVAILABLE" || !record(body.data)) {
    throw new ResearchError("INVALID_RESPONSE", "Research API returned malformed data.");
  }
  return { status: "AVAILABLE", data: normalizeLeaderboard(body.data) };
}

export type QualificationDecisionData = {
  agent_id: string;
  qualified: boolean;
  rejection_reasons: string[];
  [key: string]: unknown;
};

export async function qualifyTournamentAgent(agentId: string, policyRef: Record<string, unknown> | null = null, signal?: AbortSignal): Promise<ResearchEnvelope<QualificationDecisionData>> {
  let response: Response;
  try {
    response = await fetch(`/api/v1/research/tournament/agents/${encodeURIComponent(agentId)}/qualify`, {
      method: "POST",
      headers: { Accept: "application/json", "Content-Type": "application/json" },
      body: JSON.stringify({ policy_ref: policyRef }),
      credentials: "omit",
      cache: "no-store",
      signal,
    });
  } catch (error) {
    if (signal?.aborted || (error instanceof Error && error.name === "AbortError")) throw error;
    throw new ResearchError("API_UNAVAILABLE", "Research API is unreachable.");
  }
  if (!response.ok) throw new ResearchError(response.status === 404 ? "NOT_FOUND" : "REQUEST_FAILED", `Qualify tournament agent failed (${response.status}).`);
  const body: unknown = await response.json().catch(() => null);
  if (!record(body) || body.status !== "AVAILABLE" || !record(body.data)) {
    throw new ResearchError("INVALID_RESPONSE", "Research API returned malformed data.");
  }
  return { status: "AVAILABLE", data: body.data as QualificationDecisionData };
}

export async function reconcilePortfolioShadow(runId: string, signal?: AbortSignal): Promise<ResearchEnvelope<ResearchItem>> {
  let response: Response;
  try {
    response = await fetch(`/api/v1/research/portfolio-shadow/${encodeURIComponent(runId)}/reconcile`, {
      method: "POST",
      headers: { Accept: "application/json" },
      credentials: "omit",
      cache: "no-store",
      signal,
    });
  } catch (error) {
    if (signal?.aborted || (error instanceof Error && error.name === "AbortError")) throw error;
    throw new ResearchError("API_UNAVAILABLE", "Research API is unreachable.");
  }
  if (!response.ok) throw new ResearchError(response.status === 404 ? "NOT_FOUND" : "REQUEST_FAILED", `Reconcile portfolio shadow failed (${response.status}).`);
  const body: unknown = await response.json().catch(() => null);
  if (!record(body) || body.status !== "AVAILABLE" || !record(body.data)) {
    throw new ResearchError("INVALID_RESPONSE", "Research API returned malformed data.");
  }
  return { status: "AVAILABLE", data: body.data as ResearchItem };
}

export async function exportPromotion(requestId: string, author = "research_operator", signal?: AbortSignal): Promise<ResearchEnvelope<Record<string, unknown>>> {
  let response: Response;
  try {
    response = await fetch(`/api/v1/research/promotions/${encodeURIComponent(requestId)}/export`, {
      method: "POST",
      headers: { Accept: "application/json", "Content-Type": "application/json" },
      body: JSON.stringify({ author }),
      credentials: "omit",
      cache: "no-store",
      signal,
    });
  } catch (error) {
    if (signal?.aborted || (error instanceof Error && error.name === "AbortError")) throw error;
    throw new ResearchError("API_UNAVAILABLE", "Research API is unreachable.");
  }
  if (!response.ok) throw new ResearchError(response.status === 404 ? "NOT_FOUND" : response.status === 400 ? "BAD_REQUEST" : "REQUEST_FAILED", `Export promotion failed (${response.status}).`);
  const body: unknown = await response.json().catch(() => null);
  if (!record(body) || body.status !== "AVAILABLE" || !record(body.data)) {
    throw new ResearchError("INVALID_RESPONSE", "Research API returned malformed data.");
  }
  return { status: "AVAILABLE", data: body.data as Record<string, unknown> };
}

export type ExperimentEvidencePoint = { at: string; equity: string };

export type ExperimentEvidence = {
  performance: {
    status: string;
    basis?: string;
    gross_pnl?: { value: string };
    sharpe?: { status: string; reason?: string };
    reason?: string;
  };
  equity_curve: { status: string; reason?: string; points: ExperimentEvidencePoint[] };
};

export type ExperimentComparison = {
  equal: boolean;
  digests: string[];
  assumptions: { assumption: string; matched: boolean }[];
  reasons: string[];
  experiments: ResearchItem[];
  evidence?: Record<string, ExperimentEvidence>;
};

const isEvidencePoint = (v: unknown): v is ExperimentEvidencePoint =>
  record(v) && typeof v.at === "string" && typeof v.equity === "string";

const isEvidence = (v: unknown): v is ExperimentEvidence =>
  record(v) && record(v.performance) && typeof v.performance.status === "string"
  && record(v.equity_curve) && typeof v.equity_curve.status === "string"
  && Array.isArray(v.equity_curve.points) && v.equity_curve.points.every(isEvidencePoint);

const isComparison = (v: unknown): v is ExperimentComparison =>
  record(v) && typeof v.equal === "boolean"
  && Array.isArray(v.digests) && v.digests.every((d: unknown) => typeof d === "string")
  && Array.isArray(v.assumptions) && v.assumptions.every((a: unknown) => record(a) && typeof a.assumption === "string" && typeof a.matched === "boolean")
  && Array.isArray(v.reasons) && v.reasons.every((r: unknown) => typeof r === "string")
  && Array.isArray(v.experiments) && v.experiments.every(record)
  && (v.evidence === undefined || (record(v.evidence) && Object.values(v.evidence).every(isEvidence)));

/** Reproducibility comparison of finished experiments; it ranks nothing and names no winner. */
export async function compareExperiments(ids: string[], signal?: AbortSignal): Promise<ResearchEnvelope<ExperimentComparison>> {
  let response: Response;
  try {
    response = await fetch("/api/v1/research/experiments/compare", {
      method: "POST",
      headers: { Accept: "application/json", "Content-Type": "application/json" },
      credentials: "omit",
      cache: "no-store",
      body: JSON.stringify({ experiment_ids: ids }),
      signal,
    });
  } catch (error) {
    if (signal?.aborted || (error instanceof Error && error.name === "AbortError")) throw error;
    throw new ResearchError("API_UNAVAILABLE", "Research API is unreachable.");
  }
  if (!response.ok) {
    const body: unknown = await response.json().catch(() => null);
    const detail = record(body) && typeof body.detail === "string" ? body.detail : `Compare failed (${response.status}).`;
    throw new ResearchError(response.status === 400 ? "NOT_COMPARABLE" : response.status === 404 ? "NOT_FOUND" : "REQUEST_FAILED", detail);
  }
  const body: unknown = await response.json().catch(() => null);
  if (!record(body) || body.status !== "AVAILABLE" || !isComparison(body.data)) {
    throw new ResearchError("INVALID_RESPONSE", "Research API returned malformed data.");
  }
  return { status: "AVAILABLE", data: body.data };
}

// -- Backtest detail: price path, closed trades and gate calls of one finished backtest -------------
export type BacktestGateCall = { passed: boolean; probability: string | null; threshold: string | null; reason: string | null };
export type BacktestTrade = {
  pair: string; qty: string; opened_at: string | null; closed_at: string | null; buy_price: string; sell_price: string;
  gross_pnl: string; gross_return: string | null; fee: string | null; net_pnl: string | null; exit_reason: string | null; entry_gate: BacktestGateCall | null;
};
export type BacktestPricePoint = { at: string; close: string; low: string; high: string };
export type BacktestGate = { status: string; reason?: string; entry_signals?: number; outcomes?: Record<string, number>; threshold?: string | null; unmapped?: number };
export type BacktestReport = {
  window: { start: string; end: string } | null;
  fees: { status: string; reason: string | null; buy_rate: string | null; sell_rate: string | null };
  pairs: { pair: string; prices: { status: string; reason: string | null; candles?: number; candles_per_point?: number; points: BacktestPricePoint[] }; gate: BacktestGate | null }[];
  trades: BacktestTrade[];
  open_lots: { pair: string; open_qty: string; price: string }[];
  exit_reason: { status: string; reason: string };
  equity: { status: string; reason: string | null; basis: string; points: { at: string; equity: string }[] };
};
const isBacktestReport = (v: unknown): v is BacktestReport =>
  record(v) && record(v.fees) && record(v.equity) && Array.isArray(v.equity.points) && record(v.exit_reason)
  && Array.isArray(v.open_lots) && Array.isArray(v.trades) && v.trades.every((t) => record(t) && text(t.pair) && decimal(t.qty) && decimal(t.buy_price) && decimal(t.sell_price) && decimal(t.gross_pnl))
  && Array.isArray(v.pairs) && v.pairs.every((p) => record(p) && text(p.pair) && record(p.prices) && Array.isArray(p.prices.points));
export async function getBacktestReport(id: string, signal?: AbortSignal): Promise<ResearchEnvelope<BacktestReport>> {
  return read(`backtests/${encodeURIComponent(id)}/report`, isBacktestReport, signal);
}

export type MetricValueData = { value: string | number | null; unit: string; validity: string; reason: string | null };
export type ShadowEntry = { rank: number; agent_id: string; candidate_id: string; candidate_version: string; candidate_digest: string; net_return?: MetricValueData | null; max_drawdown?: MetricValueData | null; closed_trades_count: number; forward_days: number };
export type ShadowCohort = {
  cohort_id: string; agent_ids: string[]; initial_virtual_cash?: string | null; status: string;
  entries: ShadowEntry[]; excluded_entries: { agent_id: string; candidate_id: string; reason: string }[]; comparability_reasons?: string[];
};
export type ExperimentEntry = {
  rank: number; experiment_id: string; name: string | null; capital: string; realized_pnl: string; return_pct: string; net_pnl?: string | null; net_return_pct?: string | null;
  closed_trades: number; win_rate: string | null; win_rate_status: string; open_remnants: number;
};
export type ExperimentBoard = { pair: string; dataset_ref: { id?: string; version?: string; sha256?: string } | null; entries: ExperimentEntry[] };
export type ArenasData = {
  shadow:
    | { status: "AVAILABLE"; pairs: { pair: string; cohorts: ShadowCohort[] }[]; unpaired: { cohort_id: string; agent_count: number; reason: string }[]; reason?: undefined }
    | { status: "UNAVAILABLE"; reason: string; pairs?: undefined; unpaired?: undefined };
  experiment:
    | { status: "AVAILABLE"; boards: ExperimentBoard[]; excluded: { experiment_id: string; name: string | null; reason: string }[]; fee_status: string; notice: string; reason?: undefined }
    | { status: "UNAVAILABLE"; reason: string; boards?: undefined; excluded?: undefined; fee_status?: undefined; notice?: undefined };
};

function validArena(value: unknown, keys: string[]): boolean {
  if (!record(value) || typeof value.status !== "string") return false;
  if (value.status === "UNAVAILABLE") return typeof value.reason === "string";
  return value.status === "AVAILABLE" && keys.every(key => Array.isArray(value[key]));
}

export async function getResearchArenas(signal?: AbortSignal): Promise<ArenasData> {
  let response: Response;
  try { response = await fetch("/api/v1/research/arenas", { method: "GET", headers: { Accept: "application/json" }, credentials: "omit", cache: "no-store", signal }); }
  catch (error) {
    if (signal?.aborted || (error instanceof Error && error.name === "AbortError")) throw error;
    throw new ResearchError("API_UNAVAILABLE", "Research API is unreachable.");
  }
  if (!response.ok) throw new ResearchError("REQUEST_FAILED", `Research request failed (${response.status}).`);
  const body: unknown = await response.json().catch(() => null);
  if (!record(body) || body.status !== "AVAILABLE" || !record(body.data) || !validArena(body.data.shadow, ["pairs", "unpaired"]) || !validArena(body.data.experiment, ["boards", "excluded"])) {
    throw new ResearchError("INVALID_RESPONSE", "Research API returned malformed data.");
  }
  return body.data as unknown as ArenasData;
}

export type ScoutProspect = {
  pair: string; name: string; overall: number; flags: string[];
  /** 0-100; null = no data for it (never zero), and OVR is reweighted over the rest. */
  attributes: { size: number | null; momentum: number | null; float: number | null; activity: number | null; trend: number | null };
  metrics: {
    /** null = the calendar window has a missing day (named in `unavailable`), never zero. */
    close: string; return_7d: number | null; return_30d: number | null; median_volume_idr_30d: string; volume_surge: number; trend: number; atr_pct: number; from_high_90d: number; max_day_14d: number | null; bars: number;
    unavailable?: string[];
    coin_id?: string; market_cap_usd?: number; fdv_usd?: number | null; float_ratio?: number | null; volume_to_cap?: number | null; from_ath?: number | null; market_cap_rank?: number | null;
  };
};
export type ScoutTrackRecord =
  | { status: "AVAILABLE"; reports: number; picks: number; missing: number; mean_return: number; mean_btc_return: number; beat_btc_rate: number; best: number; worst: number }
  | { status: "UNAVAILABLE"; reason: string; missing?: number };
export type ScoutReport = {
  policy_version: string; as_of: string; runs: number; notice?: string; btc_return_30d: number | null; weights: Record<string, number>;
  universe: { pairs_listed: number; evaluated: number; excluded: Record<string, number>; fetch_failed?: number };
  prospects: ScoutProspect[];
  track_record?: ScoutTrackRecord;
  sources?: { market?: string; bars?: string };
};
export type ScoutData = { status: "AVAILABLE"; data: ScoutReport } | { status: "UNAVAILABLE"; reason: string };

export async function getResearchScout(signal?: AbortSignal): Promise<ScoutData> {
  let response: Response;
  try { response = await fetch("/api/v1/research/scout", { method: "GET", headers: { Accept: "application/json" }, credentials: "omit", cache: "no-store", signal }); }
  catch (error) {
    if (signal?.aborted || (error instanceof Error && error.name === "AbortError")) throw error;
    throw new ResearchError("API_UNAVAILABLE", "Research API is unreachable.");
  }
  if (!response.ok) throw new ResearchError("REQUEST_FAILED", `Research request failed (${response.status}).`);
  const body: unknown = await response.json().catch(() => null);
  if (record(body) && body.status === "UNAVAILABLE" && typeof body.reason === "string") return body as ScoutData;
  if (!record(body) || body.status !== "AVAILABLE" || !record(body.data) || !Array.isArray(body.data.prospects) || !record(body.data.universe) || !timestamp(body.data.as_of)) {
    throw new ResearchError("INVALID_RESPONSE", "Research API returned malformed data.");
  }
  return body as unknown as ScoutData;
}

export async function submitPromotion(
  payload: { candidate_ref: Record<string, unknown>; evidence_refs: Record<string, unknown>[]; actor?: string; reason: string },
  signal?: AbortSignal,
): Promise<ResearchEnvelope<ResearchItem>> {
  let response: Response;
  try {
    response = await fetch("/api/v1/research/promotions", {
      method: "POST",
      headers: { Accept: "application/json", "Content-Type": "application/json" },
      body: JSON.stringify({ actor: "research_operator", ...payload }),
      credentials: "omit",
      cache: "no-store",
      signal,
    });
  } catch (error) {
    if (signal?.aborted || (error instanceof Error && error.name === "AbortError")) throw error;
    throw new ResearchError("API_UNAVAILABLE", "Research API is unreachable.");
  }
  if (!response.ok) throw new ResearchError(response.status === 400 ? "BAD_REQUEST" : "REQUEST_FAILED", `Submit promotion request failed (${response.status}).`);
  const body: unknown = await response.json().catch(() => null);
  if (!record(body) || body.status !== "AVAILABLE" || !record(body.data)) {
    throw new ResearchError("INVALID_RESPONSE", "Research API returned malformed data.");
  }
  return { status: "AVAILABLE", data: body.data as ResearchItem };
}
