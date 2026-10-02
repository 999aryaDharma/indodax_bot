import { ControlPlaneError, getProductionOrdersPage, getProductionRelease } from "../../api/client";
import {
  getResearchCollection,
  researchIdentity,
  type ResearchCollection,
  type ResearchItem,
} from "../../api/research";

/** The seven entity kinds named by the design's search surfaces, in display order. */
export const SEARCH_KINDS = [
  { kind: "orders", label: "Orders", entity: "ORDER" },
  { kind: "agents", label: "Agents", entity: "AGENT" },
  { kind: "candidates", label: "Candidates", entity: "CANDIDATE" },
  { kind: "releases", label: "Releases", entity: "RELEASE" },
  { kind: "incidents", label: "Incidents", entity: "INCIDENT" },
  { kind: "experiments", label: "Experiments", entity: "EXPERIMENT" },
  { kind: "datasets", label: "Datasets", entity: "DATASET" },
] as const;

export type SearchKind = (typeof SEARCH_KINDS)[number]["kind"];
export type SearchHit = {
  entity: string;
  id: string;
  title: string;
  detail: string;
  state: string | null;
  path: string;
};
export type SearchGroup = {
  kind: SearchKind;
  label: string;
  status: "ok" | "unavailable" | "error";
  message: string | null;
  hits: SearchHit[];
  /** Records examined; with `truncated` the group says it did not look at everything. */
  searched: number;
  truncated: boolean;
};

export const MIN_QUERY = 2;
const DEFAULT_MAX_PAGES = 5;
const RESEARCH_KINDS: Partial<Record<SearchKind, ResearchCollection>> = {
  agents: "agents",
  candidates: "candidates",
  experiments: "experiments",
  datasets: "datasets",
};

const normalize = (value: unknown) => String(value ?? "").toLowerCase().replaceAll("_", "-");
const matches = (query: string, ...fields: unknown[]) =>
  fields.some((field) => field !== null && field !== undefined && normalize(field).includes(query));
const messageOf = (error: unknown) =>
  error instanceof Error ? error.message : "The source could not be read.";

function empty(kind: SearchKind): SearchGroup {
  const meta = SEARCH_KINDS.find((entry) => entry.kind === kind)!;
  return {
    kind,
    label: meta.label,
    status: "ok",
    message: null,
    hits: [],
    searched: 0,
    truncated: false,
  };
}

async function searchOrders(query: string, signal?: AbortSignal): Promise<SearchGroup> {
  const group = empty("orders");
  const envelope = await getProductionOrdersPage(0, 200, signal);
  const view = envelope.data;
  if (view.evidence.status === "UNAVAILABLE" || view.evidence.status === "UNKNOWN") {
    return {
      ...group,
      status: "unavailable",
      message: `Order source unavailable: ${view.evidence.reason ?? "no reason reported"}.`,
    };
  }
  group.searched = view.data.length;
  group.truncated = view.total !== null && view.total > view.data.length;
  group.hits = view.data
    .filter((order) =>
      matches(query, order.internal_order_id, order.venue_order_id, order.pair),
    )
    .map((order) => ({
      entity: "ORDER",
      id: order.internal_order_id,
      title: order.internal_order_id,
      detail: `${order.pair.toUpperCase()} · ${order.side.toUpperCase()} · qty ${order.desired_qty} · filled ${order.filled_qty}`,
      state: order.state,
      path: `/production/orders?order=${encodeURIComponent(order.internal_order_id)}`,
    }));
  return group;
}

async function searchReleases(query: string, signal?: AbortSignal): Promise<SearchGroup> {
  const group = empty("releases");
  const view = (await getProductionRelease(signal)).data;
  if (view.evidence.status === "UNAVAILABLE" || view.evidence.status === "UNKNOWN") {
    return {
      ...group,
      status: "unavailable",
      message: `Release source unavailable: ${view.evidence.reason ?? "no reason reported"}.`,
    };
  }
  group.searched = view.release_id ? 1 : 0;
  if (view.release_id && matches(query, view.release_id)) {
    group.hits = [
      {
        entity: "RELEASE",
        id: view.release_id,
        title: view.release_id,
        detail: `verified ${view.verified === null ? "unknown" : view.verified ? "yes" : "no"}`,
        state: view.status,
        path: "/production/releases",
      },
    ];
  }
  return group;
}

async function searchResearch(
  kind: SearchKind,
  collection: ResearchCollection,
  query: string,
  maxPages: number,
  signal?: AbortSignal,
): Promise<SearchGroup> {
  const group = empty(kind);
  const meta = SEARCH_KINDS.find((entry) => entry.kind === kind)!;
  let cursor: string | null = null;
  for (let page = 0; page < maxPages; page += 1) {
    const envelope = await getResearchCollection(collection, cursor, signal);
    if (envelope.status === "UNAVAILABLE" || envelope.status === "UNKNOWN") {
      return { ...group, status: "unavailable", message: `${meta.label} source unavailable.` };
    }
    const list = envelope.data;
    if (list === null) return group;
    group.searched += list.items.length;
    for (const item of list.items as ResearchItem[]) {
      const id = researchIdentity(item);
      if (!matches(query, id, item.experiment_id, item.candidate_id, item.agent_id, item.name)) continue;
      const name = typeof item.name === "string" ? item.name : null;
      group.hits.push({
        entity: meta.entity,
        id,
        title: name ?? id,
        detail: [name && name !== id ? id : null, item.pair, item.status]
          .filter((part) => typeof part === "string" && part.length > 0)
          .join(" · "),
        state: typeof item.status === "string" ? item.status : null,
        path: `/research/${collection}?selected=${encodeURIComponent(id)}`,
      });
    }
    cursor = list.next_cursor;
    if (cursor === null) return group;
  }
  group.truncated = cursor !== null;
  return group;
}

/** Look entities up across Production and Research through the existing read endpoints. */
export async function searchEntities(
  rawQuery: string,
  kinds: readonly SearchKind[] = SEARCH_KINDS.map((entry) => entry.kind),
  signal?: AbortSignal,
  options: { maxPages?: number } = {},
): Promise<SearchGroup[]> {
  const query = normalize(rawQuery.trim());
  if (query.length < MIN_QUERY) return [];
  const maxPages = options.maxPages ?? DEFAULT_MAX_PAGES;
  const wanted = SEARCH_KINDS.filter((entry) => kinds.includes(entry.kind)).map((entry) => entry.kind);

  return Promise.all(
    wanted.map(async (kind): Promise<SearchGroup> => {
      try {
        if (kind === "orders") return await searchOrders(query, signal);
        if (kind === "releases") return await searchReleases(query, signal);
        if (kind === "incidents") {
          return {
            ...empty(kind),
            status: "unavailable",
            message: "No incident source is configured on this console.",
          };
        }
        return await searchResearch(kind, RESEARCH_KINDS[kind]!, query, maxPages, signal);
      } catch (error) {
        if (signal?.aborted) throw error;
        const code = error instanceof ControlPlaneError ? ` (${error.code})` : "";
        return { ...empty(kind), status: "error", message: `${messageOf(error)}${code}` };
      }
    }),
  );
}
