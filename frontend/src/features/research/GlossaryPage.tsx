import { useEffect, useMemo, useState } from "react";
import { Input } from "@cloudflare/kumo";
import { MagnifyingGlass } from "@phosphor-icons/react";
import { Panel } from "../../components/primitives";
import { Empty, Shell } from "./Registries";
import { GLOSSARY, GLOSSARY_CATEGORIES, type GlossaryCategory, type GlossaryEntry } from "./glossary";
import "./GlossaryPage.css";

export const termAnchor = (term: string) =>
  `istilah-${term.toLowerCase().normalize("NFKD").replace(/[^a-z0-9]+/g, "-").replace(/^-|-$/g, "")}`;

const fold = (text: string) => text.toLowerCase().normalize("NFKD").replace(/[̀-ͯ]/g, "");

function matches(entry: GlossaryEntry, query: string): boolean {
  if (!query) return true;
  const haystack = fold([entry.term, ...(entry.aka ?? []), entry.text, entry.where ?? ""].join(" "));
  return fold(query).split(/\s+/).every((word) => haystack.includes(word));
}

const initialQuery = () => (typeof window === "undefined" ? "" : new URLSearchParams(window.location.search).get("q") ?? "");

export function GlossaryPage() {
  const [query, setQuery] = useState(initialQuery);
  const [category, setCategory] = useState<GlossaryCategory | "all">("all");
  const found = useMemo(() => GLOSSARY.filter((entry) => matches(entry, query.trim())), [query]);
  const counts = useMemo(() => {
    const byCategory = new Map<GlossaryCategory, number>();
    for (const entry of found) byCategory.set(entry.category, (byCategory.get(entry.category) ?? 0) + 1);
    return byCategory;
  }, [found]);
  const groups = GLOSSARY_CATEGORIES
    .filter((group) => category === "all" || group.id === category)
    .map((group) => ({ ...group, entries: found.filter((e) => e.category === group.id).sort((a, b) => a.term.localeCompare(b.term, "id")) }))
    .filter((group) => group.entries.length > 0);
  const shown = groups.reduce((sum, group) => sum + group.entries.length, 0);

  // A link to #istilah-… (from another page) scrolls to that term once it is on screen.
  useEffect(() => {
    const id = typeof window === "undefined" ? "" : window.location.hash.slice(1);
    if (id) document.getElementById(id)?.scrollIntoView({ block: "center" });
  }, []);

  return (
    <Shell
      title="Kamus Istilah"
      subtitle={`${GLOSSARY.length} istilah yang muncul di konsol ini, dijelaskan dengan bahasa sehari-hari. Ketik kata apa saja yang kamu lihat di layar.`}
      onRefresh={() => setQuery("")}
      error={null}
    >
      <div className="gl-tools">
        <label className="gl-search">
          <MagnifyingGlass size={16} aria-hidden="true" />
          <Input aria-label="Cari istilah" placeholder="Cari, misalnya: drawdown, RECOVERY, C07, fee" value={query} onChange={(event) => setQuery(event.target.value)} />
        </label>
        <div className="gl-cats" role="group" aria-label="Pilih kategori">
          <button type="button" aria-pressed={category === "all"} onClick={() => setCategory("all")}>
            Semua <b>{found.length}</b>
          </button>
          {GLOSSARY_CATEGORIES.map((group) => (
            <button key={group.id} type="button" aria-pressed={category === group.id} disabled={!counts.get(group.id)} onClick={() => setCategory(group.id)}>
              {group.label} <b>{counts.get(group.id) ?? 0}</b>
            </button>
          ))}
        </div>
        <p className="gl-count" role="status">{query ? `${shown} istilah cocok dengan “${query}”` : `${shown} istilah`}</p>
      </div>

      {groups.length === 0 ? (
        <Panel><Empty title="Tidak ada istilah yang cocok" text="Coba kata lain, atau hapus kata pencarian untuk melihat semua istilah." /></Panel>
      ) : (
        groups.map((group) => (
          <Panel key={group.id} title={group.label} meta={`${group.entries.length} istilah`}>
            <p className="gl-intro">{group.intro}</p>
            <dl className="gl-list">
              {group.entries.map((entry) => (
                <div key={entry.term} id={termAnchor(entry.term)} className="gl-entry">
                  <dt>
                    <a href={`#${termAnchor(entry.term)}`}>{entry.term}</a>
                    {entry.aka && entry.aka.length > 0 && <span className="gl-aka">{entry.aka.join(" · ")}</span>}
                  </dt>
                  <dd>
                    {entry.text}
                    {entry.where && <span className="gl-where">Terlihat di: {entry.where}</span>}
                  </dd>
                </div>
              ))}
            </dl>
          </Panel>
        ))
      )}
    </Shell>
  );
}
