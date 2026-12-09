import { useMemo, useState, type ReactNode } from "react";
import {
  flexRender,
  getCoreRowModel,
  getPaginationRowModel,
  getSortedRowModel,
  useReactTable,
  type ColumnDef,
  type PaginationState,
  type SortingState,
} from "@tanstack/react-table";
import { Badge, Button as KumoButton, LayerCard, Pagination, Select, Table, Tabs, Text } from "@cloudflare/kumo";
import {
  CaretDown,
  CaretUp,
  CaretUpDown,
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
  /** The value this column sorts by; a column without one is not sortable. Null sorts last. */
  sort?: (row: T) => string | number | null | undefined;
};

/** Compact data table (DESIGN.md §18) on TanStack Table: sortable headers where a column gives
 * `sort`, `initialSort` for the first order, `pageSize` to page long lists, optional row click. */
export function GridTable<T>({
  columns,
  rows,
  rowKey,
  empty,
  onRowClick,
  rowClass,
  pageSize,
  initialSort,
}: {
  columns: GridColumn<T>[];
  rows: T[];
  rowKey: (row: T) => string;
  empty: ReactNode;
  onRowClick?: (row: T) => void;
  rowClass?: (row: T) => string | undefined;
  pageSize?: number;
  initialSort?: { label: string; desc?: boolean };
}) {
  // Ids are positions: labels may repeat or be empty (an action column), TanStack needs them unique.
  const first = initialSort ? columns.findIndex((column) => column.label === initialSort.label) : -1;
  const [sorting, setSorting] = useState<SortingState>(first >= 0 ? [{ id: `c${first}`, desc: initialSort?.desc ?? false }] : []);
  const [pagination, setPagination] = useState<PaginationState>({ pageIndex: 0, pageSize: pageSize ?? Number.MAX_SAFE_INTEGER });
  const defs = useMemo<ColumnDef<T>[]>(
    () => columns.map((column, index) => ({
      id: `c${index}`,
      header: column.label,
      // A missing value is `undefined` so TanStack keeps it last in both directions.
      accessorFn: (row) => column.sort?.(row) ?? undefined,
      enableSorting: column.sort !== undefined,
      sortUndefined: "last",
      sortingFn: (a, b, id) => compareSortValues(a.getValue(id), b.getValue(id)),
      cell: (info) => column.cell(info.row.original),
      meta: column,
    })),
    [columns],
  );
  const table = useReactTable({
    data: rows,
    columns: defs,
    state: { sorting, pagination },
    onSortingChange: (next) => { setSorting(next); setPagination((p) => ({ ...p, pageIndex: 0 })); },
    onPaginationChange: setPagination,
    getRowId: (row) => rowKey(row),
    getCoreRowModel: getCoreRowModel(),
    getSortedRowModel: getSortedRowModel(),
    getPaginationRowModel: getPaginationRowModel(),
    autoResetPageIndex: false,
  });
  const pages = Math.max(1, table.getPageCount());
  if (pagination.pageIndex >= pages) table.setPageIndex(pages - 1); // a refresh that shrinks the list never strands an empty page
  const page = Math.min(pagination.pageIndex, pages - 1) + 1;
  const shown = table.getRowModel().rows;
  return (
    <>
      <div className="grid-table-scroll">
        <Table className="grid-table">
          <Table.Header>
            {table.getHeaderGroups().map((group) => (
              <Table.Row key={group.id}>
                {group.headers.map((header) => {
                  const column = header.column.columnDef.meta as GridColumn<T>;
                  const sorted = header.column.getIsSorted();
                  return (
                    <Table.Head
                      key={header.id}
                      className={column.align === "num" ? "num" : undefined}
                      aria-sort={sorted === "asc" ? "ascending" : sorted === "desc" ? "descending" : header.column.getCanSort() ? "none" : undefined}
                    >
                      {header.column.getCanSort() ? (
                        <button type="button" className="sort-head" onClick={header.column.getToggleSortingHandler()} title={`Sort by ${column.label}`}>
                          {column.label}
                          {sorted === "asc" ? <CaretUp size={11} weight="bold" aria-hidden /> : sorted === "desc" ? <CaretDown size={11} weight="bold" aria-hidden /> : <CaretUpDown size={11} aria-hidden className="sort-head__idle" />}
                        </button>
                      ) : column.label}
                    </Table.Head>
                  );
                })}
              </Table.Row>
            ))}
          </Table.Header>
          <Table.Body>
            {shown.length ? (
              shown.map((row) => (
                <Table.Row
                  key={row.id}
                  className={rowClass?.(row.original)}
                  data-clickable={onRowClick ? "true" : undefined}
                  onClick={onRowClick ? () => onRowClick(row.original) : undefined}
                >
                  {row.getVisibleCells().map((cell) => (
                    <Table.Cell key={cell.id} className={(cell.column.columnDef.meta as GridColumn<T>).align}>
                      {flexRender(cell.column.columnDef.cell, cell.getContext())}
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
      {pageSize && rows.length > pageSize && (
        <div className="table-note grid-table-pager">
          <span>
            {(page - 1) * pageSize + 1}–{Math.min(page * pageSize, rows.length)} of {rows.length}
          </span>
          <Pagination page={page} setPage={(next: number) => table.setPageIndex(next - 1)} perPage={pageSize} totalCount={rows.length} controls="simple" />
        </div>
      )}
    </>
  );
}

/** Numbers compare as numbers (including numeric strings such as Decimal text), the rest as text. */
export function compareSortValues(a: unknown, b: unknown): number {
  if (a == null || b == null) return a == null ? (b == null ? 0 : 1) : -1;
  const x = typeof a === "number" ? a : Number(a);
  const y = typeof b === "number" ? b : Number(b);
  if (a !== "" && b !== "" && Number.isFinite(x) && Number.isFinite(y)) return x - y;
  return String(a).localeCompare(String(b));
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
