import * as React from "react";
import { DASH, isMoneyKey, label } from "@/lib/format";
import { cn } from "@/lib/utils";

function isPlain(v: unknown): v is Record<string, unknown> {
  return typeof v === "object" && v !== null && !Array.isArray(v);
}

function isEmpty(v: unknown): boolean {
  return v === null || v === undefined || v === "" || (Array.isArray(v) && v.length === 0) || (isPlain(v) && Object.keys(v).length === 0);
}

export function Value({ value, name = "" }: { value: unknown; name?: string }): React.ReactElement {
  if (isEmpty(value)) return <span className="text-muted">{DASH}</span>;
  if (typeof value === "boolean") return <span>{value ? "Yes" : "No"}</span>;
  if (typeof value === "number") return <span className="num">{isMoneyKey(name) ? value.toFixed(2) : String(value)}</span>;
  if (typeof value === "string") {
    if (/^https?:\/\//.test(value))
      return (
        <a href={value} target="_blank" rel="noreferrer" className="break-all text-accent underline-offset-2 hover:underline">
          {value}
        </a>
      );
    return <span className={cn("whitespace-pre-wrap break-words", /^[\d.,-]+$/.test(value) && "num")}>{value}</span>;
  }
  if (Array.isArray(value)) {
    if (value.every((v) => !isPlain(v) && !Array.isArray(v))) {
      return (
        <ul className="space-y-0.5">
          {value.map((v, i) => (
            <li key={i} className="break-words">
              {String(v)}
            </li>
          ))}
        </ul>
      );
    }
    return (
      <div className="space-y-2">
        {value.map((v, i) => (
          <div key={i} className="rounded border border-line bg-zinc-50/60 px-2 py-1.5">
            <Value value={v} name={name} />
          </div>
        ))}
      </div>
    );
  }
  return <KeyValue data={value as Record<string, unknown>} nested />;
}

/** A tidy label/value view of any JSON object, so no payload is ever dumped raw. */
export function KeyValue({ data, nested, hideEmpty, className }: { data: Record<string, unknown> | null | undefined; nested?: boolean; hideEmpty?: boolean; className?: string }) {
  const entries = Object.entries(data ?? {}).filter(([, v]) => !hideEmpty || !isEmpty(v));
  if (entries.length === 0) return <span className="text-[13px] text-muted">{DASH}</span>;
  return (
    <dl className={cn("grid grid-cols-[minmax(7rem,max-content)_1fr] gap-x-4 gap-y-1.5 text-[13px]", nested && "gap-y-1", className)}>
      {entries.map(([k, v]) => (
        <React.Fragment key={k}>
          <dt className="text-muted">{label(k)}</dt>
          <dd className="min-w-0">
            <Value value={v} name={k} />
          </dd>
        </React.Fragment>
      ))}
    </dl>
  );
}

/** One line of JSON for dense tables (audit detail, event detail). */
export function InlineJson({ data }: { data: unknown }) {
  if (isEmpty(data)) return <span className="text-muted">{DASH}</span>;
  if (!isPlain(data)) return <span className="font-mono text-xs">{JSON.stringify(data)}</span>;
  return (
    <span className="flex flex-wrap gap-x-3 gap-y-0.5 text-xs">
      {Object.entries(data).map(([k, v]) => (
        <span key={k} className="min-w-0 break-all">
          <span className="text-muted">{k}</span> <span className="font-mono text-ink-2">{typeof v === "string" ? v : JSON.stringify(v)}</span>
        </span>
      ))}
    </span>
  );
}

export function Section({ title, aside, children, className }: { title: string; aside?: React.ReactNode; children: React.ReactNode; className?: string }) {
  return (
    <section className={cn("rounded-lg border border-line bg-surface", className)}>
      <header className="flex items-center justify-between gap-2 border-b border-line px-4 py-2">
        <h3 className="text-xs font-semibold uppercase tracking-wide text-muted">{title}</h3>
        {aside}
      </header>
      <div className="p-4">{children}</div>
    </section>
  );
}

export function Chips({ items }: { items: unknown[] | null | undefined }) {
  if (!items || items.length === 0) return <span className="text-[13px] text-muted">{DASH}</span>;
  return (
    <div className="flex flex-wrap gap-1">
      {items.map((s, i) => (
        <span key={i} className="rounded border border-line bg-zinc-50 px-1.5 py-px text-xs text-ink-2">
          {String(s)}
        </span>
      ))}
    </div>
  );
}
