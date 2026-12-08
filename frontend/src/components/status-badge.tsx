import { Badge, type Tone } from "@/components/ui/badge";
import { label } from "@/lib/format";

const TONES: Record<string, Tone> = {
  // waiting on someone or something
  pending: "amber", waiting: "amber", pending_review: "amber", pending_approval: "amber", hire_pending: "amber", info_requested: "amber",
  manual_review: "amber", slots_offered: "amber", submitted: "amber", draft: "amber", queued: "amber", retry: "amber", partial: "amber",
  unclear: "amber", follow_up_pending: "amber", outreach_prepared: "amber", exception: "amber", onboarding: "amber", received: "amber",
  processing: "amber", open: "amber", unknown: "amber",
  // finished well
  succeeded: "green", approved: "green", passed: "green", done: "green", ok: "green", hired: "green", synced: "green", completed: "green",
  documented: "green", active: "green", calculated: "green", qualified: "green", meeting_booked: "green", interview_scheduled: "green",
  closed_won: "green", scheduled: "green", retried: "green", complete: "green", enabled: "green",
  // went wrong or was refused
  failed: "red", blocked: "red", rejected: "red", error: "red", not_found: "red", unsubscribed: "red", cancelled: "red", refunded: "red",
  withdrawn: "red", blacklisted: "red", discarded: "red", missing: "red",
  // inert
  fake: "grey", disabled: "grey", closed: "grey", left: "grey",
  // in motion
  running: "accent", in_progress: "accent", new: "accent", researched: "accent", contacted: "accent", responded: "accent", handed_off: "accent", real: "accent",
};

export function statusTone(status: string | null | undefined): Tone {
  return TONES[String(status ?? "").toLowerCase()] ?? "neutral";
}

export function StatusBadge({ status, text }: { status: string | null | undefined; text?: string }) {
  if (!status) return <span className="text-muted">—</span>;
  return <Badge tone={statusTone(status)}>{text ?? label(status)}</Badge>;
}

export function Flag({ on, yes = "Yes", no = "No" }: { on: boolean | null | undefined; yes?: string; no?: string }) {
  return <Badge tone={on ? "green" : "grey"}>{on ? yes : no}</Badge>;
}
