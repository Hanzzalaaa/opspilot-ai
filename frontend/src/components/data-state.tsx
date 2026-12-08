"use client";

import * as React from "react";
import { Lock, RefreshCw, TriangleAlert } from "lucide-react";
import { Button } from "@/components/ui/button";
import { getUser, type ApiError } from "@/lib/api";
import { label } from "@/lib/format";
import type { Query } from "@/lib/use-api";
import { cn } from "@/lib/utils";

export function Notice({ tone = "info", icon, children, className }: { tone?: "info" | "error" | "warn"; icon?: React.ReactNode; children: React.ReactNode; className?: string }) {
  return (
    <div
      className={cn(
        "flex items-start gap-2 rounded-md border px-3 py-2 text-[14px]",
        tone === "error" && "border-red-200 bg-red-50 text-red-800",
        tone === "warn" && "border-amber-200 bg-amber-50 text-amber-900",
        tone === "info" && "border-line bg-sunken text-ink-2",
        className,
      )}
    >
      {icon ? <span className="mt-0.5 shrink-0 [&_svg]:size-3.5">{icon}</span> : null}
      <div className="min-w-0 flex-1">{children}</div>
    </div>
  );
}

export function Forbidden() {
  const [role, setRole] = React.useState<string | null>(null);
  React.useEffect(() => setRole(getUser()?.role ?? null), []);
  return (
    <Notice icon={<Lock />} className="m-4">
      Your role{role ? ` (${label(role).toLowerCase()})` : ""} cannot view this.
    </Notice>
  );
}

export function ErrorNotice({ error, onRetry }: { error: ApiError; onRetry?: () => void }) {
  if (error.status === 403) return <Forbidden />;
  return (
    <Notice tone="error" icon={<TriangleAlert />} className="m-4">
      <div className="flex items-center justify-between gap-3">
        <span className="break-words">{error.message}</span>
        {onRetry ? (
          <Button size="sm" onClick={onRetry}>
            Try again
          </Button>
        ) : null}
      </div>
    </Notice>
  );
}

export function Empty({ children }: { children: React.ReactNode }) {
  return <p className="px-4 py-8 text-center text-[14px] text-muted">{children}</p>;
}

export function Loading({ rows = 3 }: { rows?: number }) {
  return (
    <div className="space-y-2 p-4" aria-busy="true" aria-label="Loading">
      {Array.from({ length: rows }, (_, i) => (
        <div key={i} className="h-4 animate-pulse rounded bg-zinc-100" style={{ width: `${90 - i * 15}%` }} />
      ))}
    </div>
  );
}

/** Loading, "your role cannot view this", error and empty states for one query; the children get the data. */
export function Loaded<T>({ q, empty = "Nothing here yet.", children }: { q: Query<T>; empty?: string; children: (data: T) => React.ReactNode }) {
  if (q.error) return <ErrorNotice error={q.error} onRetry={q.refresh} />;
  if (q.data === undefined) return <Loading />;
  if (Array.isArray(q.data) && q.data.length === 0) return <Empty>{empty}</Empty>;
  return <>{children(q.data)}</>;
}

export function RefreshButton({ onClick, loading, label: text = "Refresh" }: { onClick: () => void; loading?: boolean; label?: string }) {
  return (
    <Button size="sm" onClick={onClick} aria-label={text}>
      <RefreshCw className={cn(loading && "animate-spin")} />
      {text}
    </Button>
  );
}

export function PageHeader({ title, description, children }: { title: string; description?: string; children?: React.ReactNode }) {
  return (
    <div className="mb-5 flex flex-wrap items-end justify-between gap-3">
      <div className="min-w-0">
        <h1 className="display text-[28px] font-semibold leading-tight">{title}</h1>
        {description ? <p className="mt-1 max-w-[70ch] text-[15px] text-muted">{description}</p> : null}
      </div>
      {children ? <div className="flex flex-wrap items-center gap-2">{children}</div> : null}
    </div>
  );
}
