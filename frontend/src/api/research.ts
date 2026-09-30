export const researchCollections = ["datasets", "strategies", "models", "pipelines", "experiments", "backtests", "candidates", "tournament", "agents", "portfolio-shadow"] as const;
export type ResearchCollection = typeof researchCollections[number];
export type ResearchItem = Record<string, unknown>;
export type ResearchEnvelope<T> = { status: "AVAILABLE" | "PARTIAL" | "EMPTY" | "UNAVAILABLE" | "UNKNOWN"; data: T | null };
export type ResearchList = { collection: ResearchCollection; items: ResearchItem[]; next_cursor: string | null; total_count: number };
export type ResearchCoverage = { dataset_id: string; artifact_ref?: ResearchItem; requested_start: string; requested_end: string; per_pair: Record<string, ResearchItem>; top_exclusions: ResearchItem[] | null; untracked_error_rate?: string | number | null };
export const researchFields = ["id", "experiment_id", "name", "status", "candidate_id", "agent_id", "dataset_id", "pipeline_id", "strategy_id", "digest", "candidate_digest", "artifact_hash", "dataset_hash", "strategy_hash", "model_hash", "git_sha", "namespace", "pair", "source", "source_revision", "as_of", "source_updated_at", "freshness", "created_at_utc", "updated_at_utc", "purpose", "reason", "is_qualified", "rank", "score", "sharpe_ratio", "max_drawdown", "win_rate", "net_return", "equity", "fees", "closed_trades", "forward_days", "requested_bars", "actual_bars", "missing", "excluded_bars", "eligible"] as const;
export class ResearchError extends Error {
  constructor(readonly code: string, message: string) { super(message); }
}
export function researchIdentity(item: ResearchItem): string { return String(item.id ?? item.experiment_id ?? ""); }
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
    if (["as_of", "source_updated_at", "created_at_utc", "updated_at_utc"].includes(key)) return timestamp(value);
    return typeof value === "string";
  });
}
function validItem(v: unknown): v is ResearchItem {
  return record(v) && (text(v.id) || text(v.experiment_id)) && fields(v)
    && researchArtifactFields.every(key => v[key] === undefined || artifact(v[key]))
    && ["metadata", "metrics"].every(key => { const nested = v[key]; return nested === undefined || (record(nested) && fields(nested) && researchArtifactFields.every(field => nested[field] === undefined || artifact(nested[field]))); });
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
  if (!response.ok) throw new ResearchError(response.status === 404 ? "NOT_FOUND" : "REQUEST_FAILED", response.status === 404 ? "Research record was not found." : `Research request failed (${response.status}).`);
  const body: unknown = await response.json().catch(() => null);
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
