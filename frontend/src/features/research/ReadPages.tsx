import { useEffect, useState } from "react";
import { Button } from "@cloudflare/kumo";
import { getResearchCollection, getResearchCoverage, getResearchDetail, isResearchCollection, ResearchError, researchArtifactFields, researchFields, researchIdentity } from "../../api/research";
import type { ResearchCollection, ResearchCoverage, ResearchEnvelope, ResearchItem, ResearchList } from "../../api/research";
import "./ReadPages.css";

type Snapshot<T> = { response: ResearchEnvelope<T> | null; error: string | null; loading: boolean };
function useRead<T>(load: (signal: AbortSignal) => Promise<ResearchEnvelope<T>>, identity: unknown[], revision: number, enabled = true): Snapshot<T> {
  const key = JSON.stringify(identity);
  const [state, setState] = useState<Snapshot<T> & { key: string }>({ key, response: null, error: null, loading: true });
  useEffect(() => {
    if (!enabled) { setState({ key, response: null, error: null, loading: false }); return; }
    const controller = new AbortController(); let current = true;
    setState(previous => ({ key, response: previous.key === key ? previous.response : null, error: null, loading: true }));
    load(controller.signal).then(response => { if (current) setState({ key, response, error: null, loading: false }); }, error => {
      if (current) setState(previous => ({ key, response: previous.key === key ? previous.response : null, error: error instanceof ResearchError ? error.message : "Research read failed.", loading: false }));
    });
    return () => { current = false; controller.abort(); };
    // The request identity is supplied explicitly; callbacks intentionally remain inline.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [key, revision, enabled]);
  return enabled && state.key === key ? state : { response: null, error: null, loading: enabled };
}
function Notice<T>({ state, retry }: { state: Snapshot<T>; retry: () => void }) {
  const status = state.response?.status;
  const message = state.error ?? (status === "UNAVAILABLE" ? "Research source unavailable" : status === "UNKNOWN" ? "Research source state UNKNOWN" : status === "EMPTY" ? "No records returned" : null);
  const lastKnown = state.response !== null && (state.loading || state.error !== null);
  return <>{lastKnown && <p className="read-notice" role="status">Last known evidence · STALE. {state.loading ? "Refreshing…" : "Refresh failed."} Values are not current readiness.</p>}
    {state.loading ? <div className="read-notice" role="status">Loading Research data…</div> : message ? <div className={`read-notice ${state.error ? "is-critical" : ""}`} role={state.error ? "alert" : "status"}><p>{message}</p><Button variant="secondary" onClick={retry}>Retry</Button></div> : null}</>;
}
function Facts({ item }: { item: ResearchItem }) {
  const metadata = item.metadata as ResearchItem | undefined;
  const metrics = item.metrics as ResearchItem | undefined;
  const keys = researchFields.filter(key => key in item || (metadata && key in metadata) || (metrics && key in metrics));
  const value = (key: string) => key in item ? item[key] : metadata && key in metadata ? metadata[key] : metrics?.[key];
  return <><div>{value("freshness") === "STALE" && <p className="read-notice stale-evidence" role="alert">STALE · last reported Research evidence.</p>}</div><dl className="resource-facts research-facts">{keys.map(key => <div key={key}><dt>{key.replaceAll("_", " ")}</dt><dd>{value(key) === null || value(key) === undefined ? "UNKNOWN" : typeof value(key) === "boolean" ? (value(key) ? "YES" : "NO") : String(value(key))}</dd></div>)}
    {!keys.includes("source") && <div><dt>Source</dt><dd>UNKNOWN · not supplied</dd></div>}
    {!keys.includes("sharpe_ratio") && <div><dt>Sharpe ratio</dt><dd>UNKNOWN · not supplied</dd></div>}
    {researchArtifactFields.map(key => { const ref = value(key) as ResearchItem | undefined; return ref ? <div key={key}><dt>{key.replaceAll("_", " ")}</dt><dd>{["kind", "id", "version", "sha256", "schema_version"].map(field => <div key={field}>{field} · {String(ref[field])}</div>)}</dd></div> : null; })}
  </dl></>;
}
function Coverage({ data }: { data: ResearchCoverage }) {
  return <section className="data-panel"><div className="panel-heading"><h2>Dataset coverage</h2></div>
    <Facts item={{ dataset_id: data.dataset_id, artifact_ref: data.artifact_ref }} />
    <p className="research-period">Requested period · {data.requested_start} — {data.requested_end}</p>
    <div className="table-scroll"><table className="read-table"><thead><tr>{["Pair", "Requested bars", "Actual bars", "Missing", "Eligible"].map(label => <th scope="col" key={label}>{label}</th>)}</tr></thead><tbody>{Object.entries(data.per_pair).map(([pair, row]) => <tr key={pair}><th scope="row">{pair}</th>{["requested_bars", "actual_bars", "missing", "eligible"].map(key => <td key={key}>{row[key] == null ? "UNKNOWN" : typeof row[key] === "boolean" ? row[key] ? "YES" : "NO" : String(row[key])}</td>)}</tr>)}</tbody></table></div>
    {!Object.keys(data.per_pair).length && <p className="resource-reason">No pair coverage supplied.</p>}
    {Object.entries(data.per_pair).map(([pair, row]) => <section key={pair} className="research-pair-evidence"><h3 className="subsection-heading">{pair} · actual coverage</h3><Facts item={row} /><dl className="resource-facts">{["actual_start", "actual_end", "bar_count", "duplicate_count"].map(key => <div key={key}><dt>{key.replaceAll("_", " ")}</dt><dd>{row[key] == null ? "UNKNOWN" : String(row[key])}</dd></div>)}</dl><p className="resource-reason">Missing intervals · {row.missing_intervals === undefined ? "UNKNOWN" : (row.missing_intervals as string[][]).length === 0 ? "None reported" : (row.missing_intervals as string[][]).map(interval => interval.join(" — ")).join("; ")}</p></section>)}
    <h3 className="subsection-heading">Top exclusions</h3>{data.top_exclusions?.length ? data.top_exclusions.slice(0, 10).map((row, index) => <Facts key={index} item={row} />) : <p className="resource-reason">{data.top_exclusions === null ? "UNKNOWN · exclusions not computed." : "No exclusions supplied."}</p>}
    <p className="resource-reason">Untracked error rate · {data.untracked_error_rate ?? "UNKNOWN"}</p>
  </section>;
}
function CollectionPage({ collection }: { collection: ResearchCollection }) {
  const [cursors, setCursors] = useState<(string | null)[]>([null]);
  const [selected, setSelected] = useState<string | null>(null);
  const [coverageOpen, setCoverageOpen] = useState(false);
  const [filter, setFilter] = useState("");
  const [listRevision, setListRevision] = useState(0);
  const [detailRevision, setDetailRevision] = useState(0);
  const [coverageRevision, setCoverageRevision] = useState(0);
  const cursor = cursors[cursors.length - 1];
  const list = useRead<ResearchList>(signal => getResearchCollection(collection, cursor, signal), [collection, cursor], listRevision);
  const detail = useRead<ResearchItem>(signal => getResearchDetail(collection, selected!, signal), [collection, selected], detailRevision, selected !== null);
  const coverage = useRead<ResearchCoverage>(signal => getResearchCoverage(selected!, signal), [collection, selected], coverageRevision, selected !== null && coverageOpen);
  const retry = () => selected === null ? setListRevision(v => v + 1) : coverageOpen ? setCoverageRevision(v => v + 1) : setDetailRevision(v => v + 1);
  const active = coverageOpen ? coverage : selected === null ? list : detail;
  const rows = list.response?.data?.items.filter(item => `${researchIdentity(item)} ${item.name ?? ""} ${item.status ?? ""}`.toLowerCase().includes(filter.toLowerCase())) ?? [];
  const next = list.response?.data?.next_cursor;
  return <main className="workspace research-read-page">
    <header className="page-heading"><div><h1>{collection.replaceAll("-", " ")}</h1><p>Research Workbench · isolated read-only evidence</p></div><Button variant="secondary" onClick={retry} disabled={active.loading}>Refresh</Button></header>
    {collection === "tournament" && <p className="read-notice">Rank is not Production qualification. Eligibility remains separate evidence.</p>}
    {collection === "portfolio-shadow" && <p className="read-notice">Shared simulated capital · separate from isolated tournament portfolios.</p>}
    {selected !== null && <div className="research-controls"><Button variant="secondary" onClick={() => { setSelected(null); setCoverageOpen(false); }}>Back to results</Button>{collection === "datasets" && !coverageOpen && <Button variant="secondary" onClick={() => setCoverageOpen(true)}>Dataset coverage</Button>}{coverageOpen && <Button variant="secondary" onClick={() => setCoverageOpen(false)}>Back to detail</Button>}</div>}
    <Notice state={active as Snapshot<unknown>} retry={retry} />
    {active.response?.status === "PARTIAL" && <p className="read-notice" role="status">PARTIAL · evidence may be incomplete.</p>}
    {selected === null && list.response?.data && <section className="data-panel">
      <div className="panel-heading"><h2>Results</h2><label className="research-filter">Filter current page<input type="search" value={filter} onChange={event => setFilter(event.target.value)} /></label></div>
      <p className="resource-reason">Current page filter · {list.response.data.total_count} records reported by source</p>
      <div className="table-scroll"><table className="read-table"><thead><tr><th scope="col">Identity</th><th scope="col">Name</th><th scope="col">Status</th></tr></thead><tbody>{rows.map(item => <tr key={researchIdentity(item)}><td><Button variant="secondary" onClick={() => { setSelected(researchIdentity(item)); setCoverageOpen(false); }}>{researchIdentity(item)}</Button></td><td>{String(item.name ?? "UNKNOWN")}</td><td>{String(item.status ?? "UNKNOWN")}</td></tr>)}</tbody></table></div>
      {!rows.length && <p className="resource-reason">{list.response.data.items.length ? "No records match current page filter." : "No records in this collection."}</p>}
      <div className="table-footer"><Button variant="secondary" disabled={cursors.length === 1 || list.loading} onClick={() => { setCursors(v => v.slice(0, -1)); setFilter(""); }}>Previous page</Button><span>Page {cursors.length}</span><Button variant="secondary" disabled={!next || cursors.includes(next) || list.loading} onClick={() => { if (next) setCursors(v => [...v, next]); setFilter(""); }}>Next page</Button></div>
    </section>}
    {selected !== null && !coverageOpen && detail.response?.data && <section className="data-panel"><div className="panel-heading"><h2>{researchIdentity(detail.response.data)}</h2></div><Facts item={detail.response.data} /><p className="resource-reason">Production eligibility · {typeof detail.response.data.is_qualified === "boolean" ? detail.response.data.is_qualified ? "QUALIFIED as reported" : "NOT QUALIFIED" : "UNKNOWN · no qualification evidence supplied"}</p></section>}
    {coverageOpen && coverage.response?.data && <Coverage data={coverage.response.data} />}
    <footer className="workspace-foot">Research evidence only. Production authority remains isolated.</footer>
  </main>;
}
export function ResearchReadPage({ collection }: { collection: ResearchCollection }) {
  return isResearchCollection(collection) ? <CollectionPage key={collection} collection={collection} /> : <main className="workspace"><h1>Unknown Research collection</h1><p>No read was requested.</p></main>;
}
