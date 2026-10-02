import { useEffect, useMemo, useRef, useState } from "react";
import { Input } from "@cloudflare/kumo";
import { MagnifyingGlass } from "@phosphor-icons/react";
import { routes } from "../../app/context";
import { MIN_QUERY, SEARCH_KINDS } from "./searchEntities";

const DEFAULT_LABELS = ["System Overview", "Orders", "Positions", "Portfolio", "Risk", "Reconciliation"];
const MAX_NAVIGATION = 8;

type Entry = { id: string; label: string; path: string; section: "Navigate" | "Search" };

/** Navigation and lookup only: the palette never exposes a guarded action. */
export function CommandPalette({
  open,
  onClose,
  onNavigate,
}: {
  open: boolean;
  onClose: () => void;
  onNavigate: (path: string) => void;
}) {
  const [query, setQuery] = useState("");
  const [active, setActive] = useState(0);
  const inputRef = useRef<HTMLInputElement | null>(null);

  useEffect(() => {
    if (!open) return;
    setQuery("");
    setActive(0);
    inputRef.current?.focus();
  }, [open]);

  const trimmed = query.trim();
  const entries = useMemo<Entry[]>(() => {
    const needle = trimmed.toLowerCase();
    const navigation = (
      needle === ""
        ? DEFAULT_LABELS.map((label) => routes.find((route) => route.label === label)).filter(
            (route): route is (typeof routes)[number] => route !== undefined,
          )
        : routes.filter((route) => route.label.toLowerCase().includes(needle))
    )
      .slice(0, MAX_NAVIGATION)
      .map((route) => ({
        id: `nav:${route.path}`,
        label: route.label,
        path: route.path,
        section: "Navigate" as const,
      }));
    const lookups =
      trimmed.length >= MIN_QUERY
        ? SEARCH_KINDS.map((entry) => ({
            id: `search:${entry.kind}`,
            label: `Search ${entry.kind} for “${trimmed}”`,
            path: `/search?q=${encodeURIComponent(trimmed)}&kind=${entry.kind}`,
            section: "Search" as const,
          }))
        : [];
    return [...navigation, ...lookups];
  }, [trimmed]);

  if (!open) return null;

  const choose = (entry: Entry | undefined) => {
    if (!entry) return;
    onNavigate(entry.path);
    onClose();
  };
  const onKeyDown = (event: React.KeyboardEvent) => {
    if (event.key === "Escape") {
      event.preventDefault();
      onClose();
    } else if (event.key === "ArrowDown") {
      event.preventDefault();
      setActive((index) => (entries.length === 0 ? 0 : (index + 1) % entries.length));
    } else if (event.key === "ArrowUp") {
      event.preventDefault();
      setActive((index) => (entries.length === 0 ? 0 : (index - 1 + entries.length) % entries.length));
    } else if (event.key === "Enter") {
      event.preventDefault();
      choose(entries[active]);
    }
  };

  const hasNavigation = entries.some((entry) => entry.section === "Navigate");
  const sections = (["Navigate", "Search"] as const).filter((section) =>
    entries.some((entry) => entry.section === section),
  );

  return (
    <div className="palette-backdrop" role="presentation" onMouseDown={onClose}>
      <div
        className="palette"
        role="dialog"
        aria-modal="true"
        aria-label="Command palette"
        onMouseDown={(event) => event.stopPropagation()}
        onKeyDown={onKeyDown}
      >
        <div className="palette-input">
          <MagnifyingGlass size={16} aria-hidden="true" />
          <Input
            ref={inputRef}
            value={query}
            placeholder="Search orders, agents, candidates, releases, incidents, experiments, datasets"
            aria-label="Command palette search"
            autoComplete="off"
            onChange={(event) => {
              setQuery(event.target.value);
              setActive(0);
            }}
          />
          <kbd>Esc</kbd>
        </div>
        <div className="palette-list" role="listbox" aria-label="Results">
          {sections.map((section) => (
            <div key={section} className="palette-section">
              <div className="palette-heading">{section}</div>
              {entries
                .map((entry, index) => ({ entry, index }))
                .filter(({ entry }) => entry.section === section)
                .map(({ entry, index }) => (
                  <div
                    key={entry.id}
                    role="option"
                    aria-selected={index === active}
                    className={`palette-option ${index === active ? "active" : ""}`}
                    onMouseEnter={() => setActive(index)}
                    onClick={() => choose(entry)}
                  >
                    {entry.label}
                  </div>
                ))}
            </div>
          ))}
          {!hasNavigation && trimmed !== "" && (
            <div className="palette-empty">No page matches “{trimmed}”.</div>
          )}
        </div>
        <div className="palette-foot">
          <span>Up/Down move · Enter open · Esc close</span>
          <span>Navigation and lookup only. Guarded actions are not available from the palette.</span>
        </div>
      </div>
    </div>
  );
}
