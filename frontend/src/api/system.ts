import type { ApiEnvelope, ResourceEvidence } from "./types";
export type SystemPage = "overview" | "market-data" | "infrastructure" | "logs" | "audit" | "settings" | "notifications" | "shadow";
export type SystemItem = { id: string; label: string; text: string; detail?: string };
export type SystemView = { page: SystemPage; process: { scope: "local-api-process"; pid: number; python_version: string; uptime_seconds: number } | null; sources: { evidence: ResourceEvidence; items: SystemItem[]; next_cursor: string | null }[] };
const owners: Record<SystemPage, string[]> = {
  overview: ["local.host", "production.market-data", "research.market-data", "local.backup", "local.clock"],
  "market-data": ["production.market-data", "research.market-data"],
  infrastructure: ["local.infrastructure", "local.host", "local.backup", "local.clock"],
  logs: ["local.logs"], audit: ["local.audit"], settings: ["local.settings"], notifications: ["local.notifications"],
  shadow: ["research.shadow-health"],
};
const record = (v: unknown): v is Record<string, unknown> => !!v && typeof v === "object" && !Array.isArray(v);
const text = (v: unknown): v is string => typeof v === "string" && v.length > 0 && v.length <= 2048;
const date = (v: unknown) => typeof v === "string" && /(?:Z|[+-]\d{2}:\d{2})$/.test(v) && Number.isFinite(Date.parse(v));
function valid(body: unknown, page: SystemPage): body is ApiEnvelope<SystemView> {
  if (!record(body) || !record(body.data) || !record(body.provenance)
    || !text(body.request_id) || !date(body.as_of) || !text(body.source_revision)
    || body.provenance.source !== "local.system-api" || body.provenance.revision !== body.source_revision
    || !["AVAILABLE", "PARTIAL", "UNAVAILABLE", "EMPTY"].includes(String(body.status))
    || body.data.page !== page || !Array.isArray(body.data.sources)
    || body.data.sources.length !== owners[page].length) return false;
  const process = body.data.process;
  if (page === "overview" || page === "infrastructure") {
    if (!record(process) || process.scope !== "local-api-process" || !Number.isSafeInteger(process.pid)
      || Number(process.pid) <= 0 || !text(process.python_version) || typeof process.uptime_seconds !== "number"
      || !Number.isFinite(process.uptime_seconds) || process.uptime_seconds < 0) return false;
  } else if (process !== null) return false;
  const sourceValid = body.data.sources.every((source, index) => {
    if (!record(source) || !record(source.evidence) || !Array.isArray(source.items) || source.items.length > 100) return false;
    const e = source.evidence;
    const available = e.status === "AVAILABLE";
    return e.source === owners[page][index] && ["AVAILABLE", "UNAVAILABLE"].includes(String(e.status))
      && ["FRESH", "STALE", "UNKNOWN"].includes(String(e.freshness))
      && (e.source_revision === null || text(e.source_revision))
      && (e.as_of === null || date(e.as_of)) && (e.source_updated_at === null || date(e.source_updated_at))
      && (e.reason === null || text(e.reason))
      && (available ? e.freshness === "FRESH" && text(e.source_revision) && date(e.as_of) && date(e.source_updated_at) && e.reason === null : source.items.length === 0 && text(e.reason))
      && (!available || Date.parse(String(e.as_of)) <= Date.parse(String(body.as_of)) && Date.parse(String(body.as_of)) - Date.parse(String(e.as_of)) <= 60000)
      && (source.next_cursor === null || (typeof source.next_cursor === "string" && /^\d{1,5}$/.test(source.next_cursor) && Number(source.next_cursor) <= 10000 && available))
      && new Set(source.items.map((item) => record(item) ? item.id : undefined)).size === source.items.length
      && source.items.every((item) => record(item) && text(item.id) && item.id.length <= 128 && typeof item.label === "string" && item.label.length <= 2048 && typeof item.text === "string" && item.text.length <= 2048 && (item.detail === undefined || typeof item.detail === "string" && item.detail.length <= 2048));
  });
  if (!sourceValid) return false;
  const sources = body.data.sources as SystemView["sources"];
  const count = sources.filter(source => source.evidence.status === "AVAILABLE").length;
  const status = process || count > 0 && count < sources.length ? "PARTIAL" : count === 0 ? "UNAVAILABLE" : sources.some(source => source.items.length > 0) ? "AVAILABLE" : "EMPTY";
  return body.status === status;
}
export async function getSystemRead(page: SystemPage, query: { limit?: number; cursor?: string; filter?: string } = {}, signal?: AbortSignal): Promise<ApiEnvelope<SystemView>> {
  if (!(page in owners) || (query.limit !== undefined && (!Number.isInteger(query.limit) || query.limit < 1 || query.limit > 100)) || (query.filter?.length ?? 0) > 128 || (query.cursor !== undefined && (!/^\d{1,5}$/.test(query.cursor) || Number(query.cursor) > 10000))) throw new Error("Invalid System query");
  const params = new URLSearchParams();
  if (query.limit !== undefined) params.set("limit", String(query.limit));
  if (query.cursor !== undefined) params.set("cursor", query.cursor);
  if (query.filter) params.set("filter", query.filter);
  const response = await fetch(`/api/v1/system/${page}${params.size ? `?${params}` : ""}`, { method: "GET", credentials: "omit", cache: "no-store", headers: { Accept: "application/json" }, signal });
  if (!response.ok) throw new Error(`System read failed (${response.status})`);
  const body: unknown = await response.json().catch(() => null);
  if (!valid(body, page)) throw new Error("System API returned a malformed read model.");
  return body;
}
