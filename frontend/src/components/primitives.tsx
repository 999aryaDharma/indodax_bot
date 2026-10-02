import type { ReactNode } from "react";
import {
  CheckCircle,
  Checks,
  CircleNotch,
  HourglassMedium,
  Prohibit,
  WarningCircle,
  X,
} from "@phosphor-icons/react";

export type Tone = "info" | "good" | "warn" | "crit" | "neutral" | "research" | "recovery";

const ORDER_STATES: Record<string, { tone: Tone; icon: ReactNode }> = {
  ACKNOWLEDGED: { tone: "info", icon: <CheckCircle size={12} weight="bold" /> },
  OPEN: { tone: "info", icon: <CheckCircle size={12} weight="bold" /> },
  NEW: { tone: "neutral", icon: <CircleNotch size={12} weight="bold" /> },
  SUBMITTING: { tone: "info", icon: <CircleNotch size={12} weight="bold" /> },
  PARTIALLY_FILLED: { tone: "info", icon: <CircleNotch size={12} weight="bold" /> },
  CANCEL_PENDING: { tone: "warn", icon: <HourglassMedium size={12} weight="bold" /> },
  UNKNOWN: { tone: "crit", icon: <WarningCircle size={12} weight="bold" /> },
  FILLED: { tone: "neutral", icon: <Checks size={12} weight="bold" /> },
  CANCELLED: { tone: "neutral", icon: <X size={12} weight="bold" /> },
  REJECTED: { tone: "neutral", icon: <Prohibit size={12} weight="bold" /> },
};

/** Status is never colour-only: every badge carries an icon and the state text (DESIGN.md §12). */
export function StatusBadge({ tone, icon, children }: { tone: Tone; icon?: ReactNode; children: ReactNode }) {
  return (
    <span className={`badge badge--${tone}`}>
      {icon}
      {children}
    </span>
  );
}

export function OrderStateBadge({ state }: { state: string }) {
  const spec = ORDER_STATES[state] ?? { tone: "neutral" as Tone, icon: null };
  return (
    <StatusBadge tone={spec.tone} icon={spec.icon}>
      {state}
    </StatusBadge>
  );
}

export function Panel({
  title,
  meta,
  actions,
  children,
  flush,
}: {
  title?: ReactNode;
  meta?: ReactNode;
  actions?: ReactNode;
  children: ReactNode;
  flush?: boolean;
}) {
  return (
    <section className={`panel ${flush ? "panel--flush" : ""}`}>
      {(title || meta || actions) && (
        <header className="panel__head">
          {title && <h2>{title}</h2>}
          {meta && <span className={`panel__meta ${typeof meta === "string" && meta.length > 44 ? "panel__meta--long" : ""}`}>{meta}</span>}
          {actions && <div className="panel__actions">{actions}</div>}
        </header>
      )}
      {children}
    </section>
  );
}

export function Segmented<T extends string>({
  label,
  value,
  options,
  onChange,
}: {
  label: string;
  value: T;
  options: { value: T; label: string }[];
  onChange: (value: T) => void;
}) {
  return (
    <div className="segmented" role="group" aria-label={label}>
      {options.map((option) => (
        <button
          type="button"
          key={option.value}
          aria-pressed={option.value === value}
          onClick={() => onChange(option.value)}
        >
          {option.label}
        </button>
      ))}
    </div>
  );
}

export function FilterSelect({
  label,
  value,
  options,
  onChange,
}: {
  label: string;
  value: string;
  options: string[];
  onChange: (value: string) => void;
}) {
  return (
    <label className="filter-select">
      <span>{label}</span>
      <select value={value} onChange={(event) => onChange(event.target.value)}>
        {options.map((option) => (
          <option key={option} value={option}>
            {option}
          </option>
        ))}
      </select>
    </label>
  );
}

export function StateChip({ tone, icon, label, count }: { tone: Tone; icon?: ReactNode; label: string; count: number }) {
  return (
    <span className="state-chip">
      <StatusBadge tone={tone} icon={icon}>
        {label}
      </StatusBadge>
      <b>{count}</b>
    </span>
  );
}


export type GridColumn<T> = {
  label: string;
  cell: (row: T) => ReactNode;
  align?: "num" | "mono" | "muted";
};

/** Compact data table (DESIGN.md §18): sticky header, numeric alignment, optional row click. */
export function GridTable<T>({
  columns,
  rows,
  rowKey,
  empty,
  onRowClick,
  rowClass,
}: {
  columns: GridColumn<T>[];
  rows: T[];
  rowKey: (row: T) => string;
  empty: ReactNode;
  onRowClick?: (row: T) => void;
  rowClass?: (row: T) => string | undefined;
}) {
  return (
    <div className="grid-table-scroll">
      <table className="grid-table">
        <thead>
          <tr>
            {columns.map((column) => (
              <th scope="col" key={column.label} className={column.align === "num" ? "num" : undefined}>
                {column.label}
              </th>
            ))}
          </tr>
        </thead>
        <tbody>
          {rows.length ? (
            rows.map((row) => (
              <tr
                key={rowKey(row)}
                className={rowClass?.(row)}
                data-clickable={onRowClick ? "true" : undefined}
                onClick={onRowClick ? () => onRowClick(row) : undefined}
              >
                {columns.map((column) => (
                  <td key={column.label} className={column.align}>
                    {column.cell(row)}
                  </td>
                ))}
              </tr>
            ))
          ) : (
            <tr className="empty-row">
              <td colSpan={columns.length}>{empty}</td>
            </tr>
          )}
        </tbody>
      </table>
    </div>
  );
}


export type MetricItem = { label: string; value: ReactNode; note?: ReactNode; tone?: "good" | "crit" };

/** Row of plain labelled values (DESIGN.md §16): not cards, so a page never becomes a KPI wall. */
export function MetricStrip({ items, label }: { items: MetricItem[]; label: string }) {
  return (
    <section className="metric-strip" aria-label={label}>
      {items.map((item) => (
        <div key={item.label}>
          <span>{item.label}</span>
          <strong className={item.tone === "good" ? "good-text" : item.tone === "crit" ? "critical-text" : undefined}>
            {item.value}
          </strong>
          {item.note && <small>{item.note}</small>}
        </div>
      ))}
    </section>
  );
}

export { ORDER_STATES };
