export const money = (n: number | null | undefined, digits = 0) =>
  n == null || Number.isNaN(n)
    ? "-"
    : n.toLocaleString("en-US", { style: "currency", currency: "USD", minimumFractionDigits: digits, maximumFractionDigits: digits });

export const num = (n: number | null | undefined, digits = 0) =>
  n == null || Number.isNaN(n) ? "-" : n.toLocaleString("en-US", { maximumFractionDigits: digits, minimumFractionDigits: digits });

export const pct = (n: number | null | undefined) => (n == null ? "-" : `${n > 0 ? "+" : ""}${n.toFixed(1)}%`);

/** Accepts epoch seconds or an ISO string. */
export function toDate(v: number | string | null | undefined): Date | null {
  if (v == null || v === "") return null;
  const d = typeof v === "number" ? new Date(v * 1000) : new Date(v);
  return Number.isNaN(d.getTime()) ? null : d;
}

export function dateTime(v: number | string | null | undefined): string {
  const d = toDate(v);
  return d ? d.toLocaleString("en-US", { month: "short", day: "numeric", hour: "2-digit", minute: "2-digit" }) : "-";
}

export function timeOnly(v: number | string | null | undefined): string {
  const d = toDate(v);
  return d ? d.toLocaleTimeString("en-US", { hour: "2-digit", minute: "2-digit", second: "2-digit" }) : "-";
}

export function ago(v: number | string | null | undefined): string {
  const d = toDate(v);
  if (!d) return "-";
  const s = Math.round((Date.now() - d.getTime()) / 1000);
  if (s < 60) return `${Math.max(s, 0)}s ago`;
  if (s < 3600) return `${Math.floor(s / 60)}m ago`;
  if (s < 86400) return `${Math.floor(s / 3600)}h ago`;
  return `${Math.floor(s / 86400)}d ago`;
}

export const shortId = (id: string | null | undefined, n = 8) => (id ? id.slice(0, n) : "-");

export const CATEGORIES = ["headphones", "speakers", "chargers", "cables", "wearables", "peripherals"];

export function pretty(v: unknown): string {
  if (typeof v === "string") return v;
  try {
    return JSON.stringify(v, null, 2);
  } catch {
    return String(v);
  }
}
