const UNAVAILABLE = "UNAVAILABLE";

/** "1000000000.5" → "1.000.000.000,5" (Indonesian grouping, no float rounding of the digits). */
export function groupDigits(value: string): string {
  const [whole, fraction] = value.replace(/^\+/, "").split(".");
  const negative = whole.startsWith("-");
  const digits = negative ? whole.slice(1) : whole;
  const grouped = digits.replace(/\B(?=(\d{3})+(?!\d))/g, ".");
  return `${negative ? "-" : ""}${grouped}${fraction ? `,${fraction}` : ""}`;
}

function trimZeros(value: string): string {
  return value.includes(".") ? value.replace(/\.?0+$/, "") : value;
}

export function formatIdr(value: string | null): string {
  return value === null ? UNAVAILABLE : `Rp ${groupDigits(trimZeros(value))}`;
}

export function formatPlain(value: string | null): string {
  return value === null ? UNAVAILABLE : groupDigits(trimZeros(value));
}

export function formatPct(value: string | null): string {
  if (value === null) return UNAVAILABLE;
  const n = Number(value);
  return `${n >= 0 ? "+" : "-"}${Math.abs(n).toFixed(2).replace(".", ",")}%`;
}

export function formatRatio(value: string | null): string {
  if (value === null) return UNAVAILABLE;
  return `1 : ${trimZeros(Number(value).toFixed(2)).replace(".", ",")}`;
}

export function formatCountdown(expiresAt: string, now: Date): string {
  const ms = new Date(expiresAt).getTime() - now.getTime();
  if (ms <= 0) return "Expired";
  const total = Math.floor(ms / 1000);
  const hours = Math.floor(total / 3600);
  const minutes = Math.floor((total % 3600) / 60);
  const seconds = total % 60;
  return hours > 0 ? `${hours}h ${minutes}m` : `${minutes}m ${String(seconds).padStart(2, "0")}s`;
}

/** Hide currencies the account holds none of: Indodax lists every listed coin at zero. */
export function nonZeroBalances<T extends { available?: string | null; hold?: string | null; total?: string | null }>(rows: readonly T[]): T[] {
  return rows.filter((row) => [row.available, row.hold, row.total].some((v) => v != null && Number(v) !== 0));
}
