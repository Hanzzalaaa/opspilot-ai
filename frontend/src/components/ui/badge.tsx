import * as React from "react";
import { cn } from "@/lib/utils";

export type Tone = "neutral" | "amber" | "green" | "red" | "grey" | "accent";

const tones: Record<Tone, string> = {
  neutral: "bg-surface text-ink-2 border-line-strong",
  amber: "bg-amber-50 text-amber-800 border-amber-200",
  green: "bg-emerald-50 text-emerald-800 border-emerald-200",
  red: "bg-red-50 text-red-700 border-red-200",
  grey: "bg-zinc-100 text-zinc-600 border-zinc-200",
  accent: "bg-accent-soft text-accent border-accent-line",
};

export function Badge({ tone = "neutral", className, ...props }: React.HTMLAttributes<HTMLSpanElement> & { tone?: Tone }) {
  return (
    <span
      className={cn("inline-flex items-center gap-1 whitespace-nowrap rounded border px-1.5 py-px text-[11px] font-medium leading-4", tones[tone], className)}
      {...props}
    />
  );
}
