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
  PARTIAL: { tone: "info", icon: <CircleNotch size={12} weight="bold" /> },
  CANCEL_PENDING: { tone: "warn", icon: <HourglassMedium size={12} weight="bold" /> },
  UNKNOWN: { tone: "crit", icon: <WarningCircle size={12} weight="bold" /> },
  FILLED: { tone: "neutral", icon: <Checks size={12} weight="bold" /> },
  CANCELED: { tone: "neutral", icon: <X size={12} weight="bold" /> },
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
          {meta && <span className="panel__meta">{meta}</span>}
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

export { ORDER_STATES };
