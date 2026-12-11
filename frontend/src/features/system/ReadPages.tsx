import { useEffect, useState } from "react";
import { Notice } from "../../components/Notice";
import { Input, Table } from "@cloudflare/kumo";
import { Button } from "../../components/Button";
import { getSystemRead, type SystemPage, type SystemView } from "../../api/system";
import type { ApiEnvelope } from "../../api/types";
import { formatWitaTimestamp } from "../../app/time";
import "./system.css";

const titles: Record<SystemPage, string> = { overview: "System overview", "market-data": "Market data", infrastructure: "Infrastructure", logs: "Logs", audit: "Audit", settings: "Settings", notifications: "Notifications", shadow: "Shadow health" };
export function SystemReadPage({ page }: { page: SystemPage }) {
  const [snapshot, setResponse] = useState<ApiEnvelope<SystemView> | null>(null);
  const response = snapshot?.data.page === page ? snapshot : null;
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);
  const [reload, setReload] = useState(0);
  const [draft, setDraft] = useState("");
  const [query, setQuery] = useState({ page, filter: "", cursor: "0" });
  const [detail, setDetail] = useState<string | null>(null);
  const filter = query.page === page && (page === "logs" || page === "audit") ? query.filter : "";
  const cursor = query.page === page ? query.cursor : "0";
  const lastKnown = response !== null && (loading || error !== null);
  useEffect(() => { setDraft(""); setQuery({ page, filter: "", cursor: "0" }); }, [page]);
  useEffect(() => {
    const controller = new AbortController();
    let active = true;
    setLoading(true); setError(null); setDetail(null);
    setResponse(previous => previous?.data.page === page ? previous : null);
    getSystemRead(page, { limit: 50, filter, cursor }, controller.signal).then(result => {
      if (active) setResponse(result);
    }).catch(() => { if (active) setError("System read could not be loaded. Retry to request fresh evidence."); })
      .finally(() => { if (active) setLoading(false); });
    return () => { active = false; controller.abort(); };
  }, [page, filter, cursor, reload]);
  const refresh = () => setReload(value => value + 1);
  return <main className="workspace system-read">
    <header className="page-heading"><div><h1>{titles[page]}</h1><p>Owned local reads · external readiness requires separate evidence</p></div><Button onClick={refresh} disabled={loading}>Refresh</Button></header>
    {(page === "logs" || page === "audit") && <form className="system-filter" onSubmit={event => { event.preventDefault(); setQuery({ page, filter: draft, cursor: "0" }); refresh(); }}>
      <label htmlFor="system-filter">Filter entries</label><Input id="system-filter" aria-label="Filter entries" maxLength={128} value={draft} onChange={event => setDraft(event.target.value)} />
      <Button type="submit" variant="primary" disabled={loading}>Apply filter</Button>
    </form>}
    {cursor !== "0" && <Button disabled={loading} onClick={() => setQuery({ page, filter, cursor: "0" })}>First page</Button>}
    {loading && <Notice tone="info" role="status">Loading System evidence…</Notice>}
    {error && <Notice tone="info" role="alert"><p>{error}</p><Button size="sm" onClick={refresh}>Try again</Button></Notice>}
    {lastKnown && <Notice tone="info" role="status">Last known evidence · STALE. {loading ? "Refreshing…" : "Refresh failed."} Values are not current readiness.</Notice>}
    {response && <>
      {response.data.process && <section className="data-panel"><h2>Local API process</h2><p>Observation describes this process only. Host, feeds, backups and clock qualification remain separate.</p><dl className="system-facts"><dt>PID</dt><dd>{response.data.process.pid}</dd><dt>Python version</dt><dd>{response.data.process.python_version}</dd><dt>Process uptime · seconds</dt><dd>{response.data.process.uptime_seconds.toFixed(1)}</dd></dl></section>}
      {response.data.sources.map(source => <section className="data-panel" key={source.evidence.source}>
        <h2>{source.evidence.source}</h2><p role="status">{lastKnown ? "LAST KNOWN · STALE" : `${source.evidence.status} · ${source.evidence.freshness}`}</p>
        {source.evidence.reason && <p className="resource-reason">{source.evidence.reason.replaceAll("_", " ")}</p>}
        <dl className="system-facts"><dt>Source revision</dt><dd>{source.evidence.source_revision ?? "UNAVAILABLE"}</dd><dt>Observed · WITA</dt><dd>{source.evidence.as_of ? formatWitaTimestamp(source.evidence.as_of) : "UNAVAILABLE"}</dd></dl>
        {source.evidence.status === "AVAILABLE" && <div className="table-scroll"><Table className="read-table"><Table.Header><Table.Row><Table.Head>Entry</Table.Head><Table.Head>Text</Table.Head><Table.Head>Detail</Table.Head></Table.Row></Table.Header><Table.Body>
          {source.items.length ? source.items.map(item => <Table.Row key={item.id}><Table.Cell>{item.label}</Table.Cell><Table.Cell>{item.text}</Table.Cell><Table.Cell>{item.detail !== undefined ? <Button size="sm" onClick={() => setDetail(item.detail!)}>View detail</Button> : "UNAVAILABLE"}</Table.Cell></Table.Row>) : <Table.Row><Table.Cell colSpan={3}>No entries match this read.</Table.Cell></Table.Row>}
        </Table.Body></Table></div>}
        {source.next_cursor && <Button disabled={loading || lastKnown} onClick={() => setQuery({ page, filter, cursor: source.next_cursor! })}>Next page</Button>}
      </section>)}
      {detail !== null && <section className="data-panel" aria-label="Entry detail"><h2>Entry detail</h2><p className="system-detail">{detail}</p><Button size="sm" onClick={() => setDetail(null)}>Close detail</Button></section>}
    </>}
    <footer className="workspace-foot">Read-only System inspection. Production and Research retain separate authority.</footer>
  </main>;
}
