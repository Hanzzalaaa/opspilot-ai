/** Display helpers. Money is never parsed for arithmetic: a string is shown exactly as the API sent it. */

export const DASH = "—";

export function money(value: unknown, currency?: string | null): string {
  if (value === null || value === undefined || value === "") return DASH;
  // The API sends decimals as strings ("2550.00"). A number only appears with the SQLite dev database; pad it for display.
  const text = typeof value === "number" ? value.toFixed(2) : String(value);
  return currency ? `${currency} ${text}` : text;
}

export function usd(value: unknown): string {
  if (value === null || value === undefined || value === "") return DASH;
  const text = typeof value === "number" ? value.toFixed(value !== 0 && Math.abs(value) < 0.01 ? 6 : 4) : String(value);
  return `$${text}`;
}

function parse(value: unknown): Date | null {
  if (typeof value !== "string" || !value) return null;
  // Timestamps are UTC; some databases drop the offset.
  const iso = /[zZ]|[+-]\d\d:?\d\d$/.test(value) ? value : `${value}Z`;
  const d = new Date(iso);
  return Number.isNaN(d.getTime()) ? null : d;
}

const DATE_TIME = new Intl.DateTimeFormat("en-GB", { day: "2-digit", month: "short", year: "numeric", hour: "2-digit", minute: "2-digit", hour12: false });
const DATE_TIME_S = new Intl.DateTimeFormat("en-GB", { day: "2-digit", month: "short", hour: "2-digit", minute: "2-digit", second: "2-digit", hour12: false });

export function dateTime(value: unknown): string {
  const d = parse(value);
  return d ? DATE_TIME.format(d) : DASH;
}

export function dateTimeSeconds(value: unknown): string {
  const d = parse(value);
  return d ? DATE_TIME_S.format(d) : DASH;
}

/** A calendar date ("2026-12-01") is shown as it is: it has no time zone to convert. */
export function day(value: unknown): string {
  return typeof value === "string" && value ? value.slice(0, 10) : DASH;
}

export function duration(start: unknown, end: unknown): string {
  const a = parse(start);
  const b = parse(end);
  if (!a || !b) return DASH;
  return seconds((b.getTime() - a.getTime()) / 1000);
}

export function seconds(s: number | null | undefined): string {
  if (s === null || s === undefined) return DASH;
  if (s < 1) return `${Math.round(s * 1000)} ms`;
  if (s < 60) return `${s.toFixed(1)} s`;
  const m = Math.floor(s / 60);
  if (m < 60) return `${m} m ${Math.round(s % 60)} s`;
  return `${Math.floor(m / 60)} h ${m % 60} m`;
}

export function label(value: unknown): string {
  if (value === null || value === undefined || value === "") return DASH;
  const text = String(value).replace(/[_.]/g, " ").trim();
  return text.charAt(0).toUpperCase() + text.slice(1).toLowerCase();
}

export function count(value: unknown): string {
  return typeof value === "number" ? value.toLocaleString("en-US") : value === null || value === undefined ? DASH : String(value);
}

export function percent(value: unknown): string {
  return typeof value === "number" ? `${(value * 100).toFixed(0)}%` : DASH;
}

export function isMoneyKey(key: string): boolean {
  return /(amount|total|salary|subtotal|tax|commission|overtime$|reimbursements|deductions|net_payable|unit_price|expected|found)/.test(key) && !/hours|version|status/.test(key);
}
