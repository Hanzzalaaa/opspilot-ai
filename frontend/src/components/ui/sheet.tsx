"use client";

import * as React from "react";
import { X } from "lucide-react";
import { cn } from "@/lib/utils";

/** A panel that slides in from the right for a record's detail. Escape or the backdrop closes it. */
export function Sheet({ open, onClose, title, subtitle, actions, wide, children }: { open: boolean; onClose: () => void; title: React.ReactNode; subtitle?: React.ReactNode; actions?: React.ReactNode; wide?: boolean; children: React.ReactNode }) {
  const panel = React.useRef<HTMLDivElement>(null);

  React.useEffect(() => {
    if (!open) return;
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") onClose();
    };
    document.addEventListener("keydown", onKey);
    const previous = document.body.style.overflow;
    document.body.style.overflow = "hidden";
    panel.current?.focus();
    return () => {
      document.removeEventListener("keydown", onKey);
      document.body.style.overflow = previous;
    };
  }, [open, onClose]);

  if (!open) return null;
  return (
    <div className="fixed inset-0 z-40">
      <div className="absolute inset-0 bg-[#14181c]/40" style={{ animation: "fade-in 120ms ease-out" }} onClick={onClose} aria-hidden />
      <div
        ref={panel}
        role="dialog"
        aria-modal="true"
        tabIndex={-1}
        className={cn("absolute inset-y-0 right-0 flex w-full flex-col border-l border-line bg-canvas shadow-xl outline-none", wide ? "max-w-4xl" : "max-w-2xl")}
        style={{ animation: "sheet-in 160ms ease-out" }}
      >
        <header className="flex items-start justify-between gap-3 border-b border-line bg-surface px-5 py-3">
          <div className="min-w-0">
            <h2 className="display truncate text-xl font-semibold">{title}</h2>
            {subtitle ? <div className="mt-0.5 flex flex-wrap items-center gap-2 text-xs text-muted">{subtitle}</div> : null}
          </div>
          <div className="flex shrink-0 items-center gap-2">
            {actions}
            <button type="button" onClick={onClose} aria-label="Close" className="rounded-md p-1.5 text-muted hover:bg-zinc-100 hover:text-ink">
              <X className="size-4" />
            </button>
          </div>
        </header>
        <div className="flex-1 space-y-4 overflow-y-auto p-5">{children}</div>
      </div>
    </div>
  );
}
