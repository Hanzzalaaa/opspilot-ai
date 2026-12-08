"use client";

import * as React from "react";
import { X } from "lucide-react";
import { cn } from "@/lib/utils";

interface Toast {
  id: number;
  title: string;
  description?: string;
  tone: "ok" | "error";
}

const Ctx = React.createContext<{ ok: (title: string, description?: string) => void; error: (title: string, description?: string) => void } | null>(null);

export function ToastProvider({ children }: { children: React.ReactNode }) {
  const [items, setItems] = React.useState<Toast[]>([]);
  const next = React.useRef(1);

  const dismiss = React.useCallback((id: number) => setItems((list) => list.filter((t) => t.id !== id)), []);
  const push = React.useCallback(
    (tone: Toast["tone"], title: string, description?: string) => {
      const id = next.current++;
      setItems((list) => [...list.slice(-3), { id, title, description, tone }]);
      window.setTimeout(() => dismiss(id), tone === "error" ? 9000 : 5000);
    },
    [dismiss],
  );
  const value = React.useMemo(
    () => ({ ok: (title: string, description?: string) => push("ok", title, description), error: (title: string, description?: string) => push("error", title, description) }),
    [push],
  );

  return (
    <Ctx.Provider value={value}>
      {children}
      <div className="pointer-events-none fixed bottom-4 right-4 z-50 flex w-90 max-w-[calc(100vw-2rem)] flex-col gap-2" role="status" aria-live="polite">
        {items.map((t) => (
          <div
            key={t.id}
            className={cn("pointer-events-auto flex items-start gap-3 rounded-lg border bg-surface px-3 py-2.5 shadow-lg", t.tone === "error" ? "border-red-200" : "border-line-strong")}
            style={{ animation: "sheet-in 160ms ease-out" }}
          >
            <span className={cn("mt-1.5 size-2 shrink-0 rounded-full", t.tone === "error" ? "bg-red-500" : "bg-emerald-500")} aria-hidden />
            <div className="min-w-0 flex-1">
              <p className="text-[14px] font-medium text-ink">{t.title}</p>
              {t.description ? <p className="mt-0.5 break-words text-xs text-muted">{t.description}</p> : null}
            </div>
            <button type="button" onClick={() => dismiss(t.id)} aria-label="Dismiss" className="rounded p-0.5 text-muted hover:text-ink">
              <X className="size-3.5" />
            </button>
          </div>
        ))}
      </div>
    </Ctx.Provider>
  );
}

export function useToast() {
  const ctx = React.useContext(Ctx);
  if (!ctx) throw new Error("useToast needs a ToastProvider");
  return ctx;
}
