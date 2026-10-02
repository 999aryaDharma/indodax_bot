import type { ReactNode } from "react";
import { Badge, Button as KumoButton, LayerCard, Select, Table, Tabs, Text } from "@cloudflare/kumo";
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

const BADGE_VARIANT: Record<Tone, "info" | "success" | "warning" | "error" | "neutral" | "purple" | "teal"> = {
  info: "info",
  good: "success",
  warn: "warning",
  crit: "error",
  neutral: "neutral",
  research: "purple",
  recovery: "teal",
};

/** Status is never colour-only: every badge carries an icon and the state text (DESIGN.md §12). */
export function StatusBadge({ tone, icon, children }: { tone: Tone; icon?: ReactNode; children: ReactNode }) {
  return (
    <Badge variant={BADGE_VARIANT[tone]} className="status-badge">
      {icon}
      {children}
    </Badge>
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
    <LayerCard className={`panel ${flush ? "panel--flush" : ""}`}>
      {(title || meta || actions) && (
        <LayerCard.Secondary className="panel__head">
          {title && (
            <Text as="h2" variant="heading" size="lg">
              {title}
            </Text>
          )}
          {meta && (
            <Text as="span" variant="secondary" DANGEROUS_className={`panel__meta ${typeof meta === "string" && meta.length > 44 ? "panel__meta--long" : ""}`}>
              {meta}
            </Text>
          )}
          {actions && <div className="panel__actions">{actions}</div>}
        </LayerCard.Secondary>
      )}
      <LayerCard.Primary className="panel__body">{children}</LayerCard.Primary>
    </LayerCard>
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
      <Tabs variant="segmented" size="sm" value={value} onValueChange={(next) => onChange(next as T)} tabs={options.map((option) => ({ value: option.value, label: option.label }))} />
    </div>
  );
}

/** Underline tab strip (Kumo Tabs): the one tab control for every page. */
export function TabStrip({
  label,
  value,
  options,
  onChange,
}: {
  label: string;
  value: string;
  options: { value: string; label: string }[];
  onChange: (value: string) => void;
}) {
  return (
    <div className="tab-strip" role="group" aria-label={label}>
      <Tabs variant="underline" value={value} onValueChange={onChange} tabs={options} />
    </div>
  );
}

export function IconButton({ label, onClick, disabled, children }: { label: string; onClick?: () => void; disabled?: boolean; children: ReactNode }) {
  return (
    <KumoButton variant="ghost" shape="square" size="sm" type="button" aria-label={label} disabled={disabled} onClick={onClick}>
      {children}
    </KumoButton>
  );
}

export type SelectOption = { value: string; label: ReactNode };

/** Single-select field (Kumo Select). The label is announced even when it is visually hidden. */
export function SelectField({
  label,
  value,
  options,
  onChange,
  placeholder,
  disabled,
  hideLabel,
  size = "base",
}: {
  label: string;
  value: string;
  options: SelectOption[];
  onChange: (value: string) => void;
  placeholder?: string;
  disabled?: boolean;
  hideLabel?: boolean;
  size?: "xs" | "sm" | "base" | "lg";
}) {
  const props = hideLabel ? { "aria-label": label } : { label };
  return (
    <Select
      {...props}
      size={size}
      className="w-full"
      value={value === "" ? null : value}
      placeholder={placeholder}
      disabled={disabled}
      onValueChange={(next) => onChange(next == null ? "" : String(next))}
      items={options.map((option) => ({ value: option.value, label: <span data-option-value={option.value}>{option.label}</span> }))}
    />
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
    <div className="filter-select">
      <Select
        aria-label={label}
        label={label}
       
        size="sm"
        value={value}
        onValueChange={(next) => onChange(String(next ?? value))}
        items={Object.fromEntries(options.map((option) => [option, option]))}
      />
    </div>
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
      <Table className="grid-table">
        <Table.Header>
          <Table.Row>
            {columns.map((column) => (
              <Table.Head key={column.label} className={column.align === "num" ? "num" : undefined}>
                {column.label}
              </Table.Head>
            ))}
          </Table.Row>
        </Table.Header>
        <Table.Body>
          {rows.length ? (
            rows.map((row) => (
              <Table.Row
                key={rowKey(row)}
                className={rowClass?.(row)}
                data-clickable={onRowClick ? "true" : undefined}
                onClick={onRowClick ? () => onRowClick(row) : undefined}
              >
                {columns.map((column) => (
                  <Table.Cell key={column.label} className={column.align}>
                    {column.cell(row)}
                  </Table.Cell>
                ))}
              </Table.Row>
            ))
          ) : (
            <Table.Row className="empty-row">
              <Table.Cell colSpan={columns.length}>{empty}</Table.Cell>
            </Table.Row>
          )}
        </Table.Body>
      </Table>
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
