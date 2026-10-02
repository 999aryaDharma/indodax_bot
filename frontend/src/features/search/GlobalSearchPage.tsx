import { useEffect, useState } from "react";
import { Button } from "../../components/Button";
import { Notice } from "../../components/Notice";
import { Input } from "@cloudflare/kumo";
import { MagnifyingGlass } from "@phosphor-icons/react";
import {
  MIN_QUERY,
  SEARCH_KINDS,
  searchEntities,
  type SearchGroup,
  type SearchKind,
} from "./searchEntities";

const isKind = (value: string | null): value is SearchKind =>
  SEARCH_KINDS.some((entry) => entry.kind === value);

/** Entity lookup across Production and Research; every hit states its entity type. */
export function GlobalSearchPage({
  query,
  kind,
  onNavigate,
}: {
  query: string;
  kind: string | null;
  onNavigate: (path: string) => void;
}) {
  const [draft, setDraft] = useState(query);
  const [groups, setGroups] = useState<SearchGroup[] | null>(null);
  const [failure, setFailure] = useState<string | null>(null);
  const kinds = isKind(kind) ? [kind] : undefined;
  const tooShort = query.trim().length < MIN_QUERY;

  useEffect(() => setDraft(query), [query]);
  useEffect(() => {
    setGroups(null);
    setFailure(null);
    if (tooShort) return;
    const controller = new AbortController();
    searchEntities(query, kinds, controller.signal)
      .then((result) => {
        if (!controller.signal.aborted) setGroups(result);
      })
      .catch((error: unknown) => {
        if (!controller.signal.aborted) {
          setFailure(error instanceof Error ? error.message : "Search failed.");
        }
      });
    return () => controller.abort();
    // `kinds` is derived from `kind`; depending on the primitives avoids a new array each render.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [query, kind, tooShort]);

  const submit = (event: React.FormEvent) => {
    event.preventDefault();
    const next = draft.trim();
    onNavigate(`/search?q=${encodeURIComponent(next)}${isKind(kind) ? `&kind=${kind}` : ""}`);
  };

  return (
    <main className="workspace">
      <header className="page-heading">
        <div>
          <h1>Search</h1>
          <p>Recognises entity identifiers across Production and Research. Every result states its entity type.</p>
        </div>
      </header>
      <form className="search-form" onSubmit={submit} role="search">
        <MagnifyingGlass size={16} aria-hidden="true" />
        <Input
          value={draft}
          aria-label="Search entities"
          placeholder="Order, candidate, release, experiment or dataset id"
          onChange={(event) => setDraft(event.target.value)}
        />
        <span className="muted">Enter to open</span>
      </form>

      {tooShort && (
        <Notice tone="info" role="status">
          Type at least {MIN_QUERY} characters to search.
        </Notice>
      )}
      {!tooShort && groups === null && failure === null && (
        <Notice tone="info" role="status">
          Searching…
        </Notice>
      )}
      {failure !== null && (
        <Notice tone="critical" role="alert">
          <strong>Search failed</strong>
          <p>{failure}</p>
        </Notice>
      )}
      {groups?.map((group) => (
        <section className="search-group" key={group.kind} aria-label={group.label}>
          <h2>
            {group.label}
            {group.status === "ok" ? <span className="count">{group.hits.length}</span> : null}
            {group.status === "unavailable" && <span className="badge-chip badge-unknown">UNAVAILABLE</span>}
            {group.status === "error" && <span className="badge-chip badge-warning">ERROR</span>}
          </h2>
          {group.status !== "ok" && <p className="muted">{group.message}</p>}
          {group.status === "ok" && group.hits.length === 0 && (
            <p className="muted">No {group.label.toLowerCase()} match “{query.trim()}”.</p>
          )}
          {group.hits.map((hit) => (
            <Button variant="ghost"
              type="button"
              className="search-hit"
              data-hit
              key={`${hit.entity}:${hit.id}`}
              onClick={() => onNavigate(hit.path)}
            >
              <span className="entity-tag">{hit.entity}</span>
              <span className="hit-main">
                <strong>{hit.title}</strong>
                <span className="muted">{hit.detail}</span>
              </span>
              {hit.state && <span className="badge-chip badge-draft">{hit.state}</span>}
            </Button>
          ))}
          {group.truncated && (
            <p className="muted">
              Searched the first {group.searched} records only; refine the query to narrow the match.
            </p>
          )}
        </section>
      ))}
      <footer className="workspace-foot">
        Results are limited to this operator's read scope. Entities outside it are neither listed nor counted.
      </footer>
    </main>
  );
}
