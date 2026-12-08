import * as React from "react";
import { cn } from "@/lib/utils";

export type Tone = "neutral" | "amber" | "green" | "red" | "grey" | "accent";

const tones: Record<Tone, string> = {
  neutral: "bg-surface text-ink-2 border-line-strong",
  amber: "bg-wait-soft text-amber-900 border-amber-200",
  green: "bg-emerald-50 text-emerald-800 border-emerald-200",
  red: "bg-red-50 text-red-700 border-red-200",
  grey: "bg-sunken text-ink-2 border-line",
  accent: "bg-accent-soft text-accent border-accent-line",
};

export function Badge({ tone = "neutral", className, ...props }: React.HTMLAttributes<HTMLSpanElement> & { tone?: Tone }) {
  return (
    <span
      className={cn("inline-flex items-center gap-1 whitespace-nowrap rounded-full border px-2 py-px text-[12px] font-medium leading-5", tones[tone], className)}
      {...props}
    />
  );
}
