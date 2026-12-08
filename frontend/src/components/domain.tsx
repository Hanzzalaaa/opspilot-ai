"use client";

import * as React from "react";
import { ArrowDownLeft, ArrowUpRight } from "lucide-react";
import { Chips, KeyValue } from "@/components/key-value";
import { Empty, Notice } from "@/components/data-state";
import { StatusBadge } from "@/components/status-badge";
import { Badge } from "@/components/ui/badge";
import { Select } from "@/components/ui/input";
import { Table, Td, Th, Tr } from "@/components/ui/table";
import { useToast } from "@/components/ui/toast";
import { api } from "@/lib/api";
import { count, dateTime, label, percent, usd } from "@/lib/format";
import type { Conversation, Issue, Json, Research, Review, SalesReport, Trail } from "@/lib/types";
import { InlineJson } from "@/components/key-value";

function Sub({ title, children }: { title: string; children: React.ReactNode }) {
  return (
    <div>
      <h4 className="mb-1.5 text-xs font-semibold text-ink-2">{title}</h4>
      {children}
    </div>
  );
}

function Bullets({ items, none }: { items: unknown[] | undefined; none: string }) {
  if (!items || items.length === 0) return <p className="text-[13px] text-muted">{none}</p>;
  return (
    <ul className="list-disc space-y-1 pl-4 text-[13px]">
      {items.map((x, i) => (
        <li key={i} className="break-words">
          {typeof x === "string" ? x : JSON.stringify(x)}
        </li>
      ))}
    </ul>
  );
}

/** The AI's review of a résumé: each requirement, whether the résumé documents it, and the quoted evidence. */
export function ReviewEvidence({ review }: { review: Review | null | undefined }) {
  if (!review || Object.keys(review).length === 0) return <p className="text-[13px] text-muted">No review has been prepared yet.</p>;
  return (
    <div className="space-y-4">
      {review.summary ? <p className="text-[13px]">{review.summary}</p> : null}
      <div className="overflow-hidden rounded-md border border-line">
        <Table>
          <thead>
            <tr>
              <Th className="w-1/4">Requirement</Th>
              <Th className="w-28">Status</Th>
              <Th>Evidence quoted from the résumé</Th>
            </tr>
          </thead>
          <tbody>
            {(review.requirement_evidence ?? []).map((e, i) => (
              <Tr key={i}>
                <Td className="font-medium">{e.requirement}</Td>
                <Td>
                  <StatusBadge status={e.status} />
                </Td>
                <Td>{e.evidence ? <q className="text-ink-2">{e.evidence}</q> : <span className="text-muted">No evidence found</span>}</Td>
              </Tr>
            ))}
          </tbody>
        </Table>
        {(review.requirement_evidence ?? []).length === 0 ? <Empty>No requirements were checked.</Empty> : null}
      </div>
      <div className="grid grid-cols-2 gap-4">
        <Sub title="Missing or unclear">
          <Bullets items={review.missing_or_unclear} none="Nothing missing." />
        </Sub>
        <Sub title="To verify before deciding">
          <Bullets items={review.needs_recruiter_verification} none="Nothing flagged." />
        </Sub>
        <Sub title="Suggested interview questions">
          <Bullets items={review.interview_questions} none="No questions suggested." />
        </Sub>
        <Sub title="Relevant experience">
          <Bullets items={review.relevant_experience} none="None documented." />
        </Sub>
      </div>
      <Sub title="Relevant skills">
        <Chips items={review.relevant_skills} />
      </Sub>
    </div>
  );
}

export function ExtractedResume({ extracted }: { extracted: Json | null | undefined }) {
  if (!extracted || Object.keys(extracted).length === 0) return <p className="text-[13px] text-muted">Nothing has been extracted yet.</p>;
  const { skills, ...rest } = extracted as Json & { skills?: unknown[] };
  return (
    <div className="space-y-3">
      <KeyValue data={rest} />
      <Sub title="Skills">
        <Chips items={Array.isArray(skills) ? skills : []} />
      </Sub>
    </div>
  );
}

export function IssueList({ issues }: { issues: Issue[] | null | undefined }) {
  if (!issues || issues.length === 0) return <p className="text-[13px] text-muted">No validation issues.</p>;
  return (
    <ul className="space-y-2">
      {issues.map((x, i) => (
        <li key={i} className="rounded-md border border-line px-3 py-2 text-[13px]">
          <div className="flex flex-wrap items-center gap-2">
            <StatusBadge status={x.severity} />
            <span className="font-mono text-xs text-ink-2">{x.rule}</span>
          </div>
          <p className="mt-1">{x.message}</p>
          {x.expected !== null || x.found !== null ? (
            <p className="num mt-0.5 text-xs text-muted">
              Expected <span className="text-ink-2">{x.expected ?? "—"}</span> · Found <span className="text-ink-2">{x.found ?? "—"}</span>
            </p>
          ) : null}
        </li>
      ))}
    </ul>
  );
}

export function ConversationTimeline({ items }: { items: Conversation[] }) {
  if (items.length === 0) return <p className="text-[13px] text-muted">No messages yet.</p>;
  return (
    <ol className="space-y-2">
      {items.map((c) => (
        <li key={c.id} className="rounded-md border border-line px-3 py-2">
          <div className="flex flex-wrap items-center gap-2 text-xs text-muted">
            {c.direction === "in" ? <ArrowDownLeft className="size-3.5 text-emerald-600" /> : <ArrowUpRight className="size-3.5 text-accent" />}
            <span className="font-medium text-ink-2">{c.direction === "in" ? "Received" : "Sent"}</span>
            <Badge tone="grey">{c.channel}</Badge>
            {c.intent ? <Badge>{label(c.intent)}</Badge> : null}
            <span className="num ml-auto">{dateTime(c.at)}</span>
          </div>
          {c.subject ? <p className="mt-1.5 text-[13px] font-medium">{c.subject}</p> : null}
          {c.body ? <p className="mt-1 whitespace-pre-wrap break-words text-[13px] text-ink-2">{c.body}</p> : null}
        </li>
      ))}
    </ol>
  );
}

/** Research keeps what was verified apart from what was assumed. */
export function ResearchView({ research }: { research: Research | null | undefined }) {
  if (!research || Object.keys(research).length === 0) return <p className="text-[13px] text-muted">No research yet.</p>;
  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center gap-2 text-[13px]">
        <span className="font-medium">{research.company || "Unknown company"}</span>
        {research.industry ? <Badge>{research.industry}</Badge> : null}
        {research.research_status ? <StatusBadge status={research.research_status} text={`Research ${research.research_status}`} /> : null}
      </div>
      {research.company_summary ? <p className="text-[13px] text-ink-2">{research.company_summary}</p> : null}
      <div className="grid grid-cols-2 gap-3">
        <div className="rounded-md border border-emerald-200 bg-emerald-50/50 p-3">
          <h4 className="mb-1.5 text-xs font-semibold text-emerald-900">Verified facts</h4>
          <Bullets items={research.verified_facts} none="No verified facts." />
        </div>
        <div className="rounded-md border border-amber-200 bg-amber-50/50 p-3">
          <h4 className="mb-1.5 text-xs font-semibold text-amber-900">Assumptions (not verified)</h4>
          <Bullets items={research.assumptions} none="No assumptions." />
        </div>
      </div>
      <Sub title="Potential use cases">
        <Bullets items={research.potential_use_cases} none="None identified." />
      </Sub>
      <Sub title="Sources">
        {research.source_urls && research.source_urls.length > 0 ? (
          <ul className="space-y-0.5 text-[13px]">
            {research.source_urls.map((u) => (
              <li key={u}>
                <a href={u} target="_blank" rel="noreferrer" className="break-all text-accent underline-offset-2 hover:underline">
                  {u}
                </a>
              </li>
            ))}
          </ul>
        ) : (
          <p className="text-[13px] text-muted">No source URLs.</p>
        )}
      </Sub>
    </div>
  );
}

export function TrailList({ items }: { items: Trail[] | undefined }) {
  if (!items || items.length === 0) return <p className="text-[13px] text-muted">No audit entries.</p>;
  return (
    <ol className="space-y-2">
      {items.map((t, i) => (
        <li key={i} className="border-l-2 border-line pl-3 text-[13px]">
          <div className="flex flex-wrap items-baseline gap-2">
            <span className="font-mono text-xs font-medium">{t.action}</span>
            <span className="text-xs text-muted">by {t.actor}</span>
            <span className="num ml-auto text-xs text-muted">{dateTime(t.at)}</span>
          </div>
          <div className="mt-0.5">
            <InlineJson data={t.detail} />
          </div>
        </li>
      ))}
    </ol>
  );
}

export const AUTONOMY_LEVELS = [
  { level: 0, name: "Disabled", description: "No outreach is sent." },
  { level: 1, name: "Co-Pilot", description: "Every outreach waits for a person's approval." },
  { level: 2, name: "Smart Hybrid", description: "Routine outreach is sent; sensitive actions wait for approval." },
  { level: 3, name: "Autopilot", description: "Outreach is sent within policy without waiting." },
];

/** Bound to GET /api/sales/settings and PUT /api/sales/settings/autonomy (sales managers only). */
export function AutonomySelect({ level, onChanged }: { level: number | undefined; onChanged: () => void }) {
  const toast = useToast();
  const [busy, setBusy] = React.useState(false);
  async function change(next: number) {
    setBusy(true);
    try {
      const out = await api<{ autonomy_level: number }>("/api/sales/settings/autonomy", { method: "PUT", body: { level: next } });
      toast.ok("Autonomy level changed", `Now ${out.autonomy_level}: ${AUTONOMY_LEVELS[out.autonomy_level]?.name ?? ""}`);
    } catch (e) {
      toast.error("Autonomy level not changed", e instanceof Error ? e.message : String(e));
    } finally {
      setBusy(false);
      onChanged();
    }
  }
  return (
    <label className="flex items-center gap-2 text-xs text-muted">
      Autonomy
      <Select className="w-44" disabled={busy || level === undefined} value={level ?? ""} onChange={(e) => change(Number(e.target.value))} aria-label="Sales autonomy level">
        {level === undefined ? <option value="">…</option> : null}
        {AUTONOMY_LEVELS.map((a) => (
          <option key={a.level} value={a.level}>
            {a.level} · {a.name}
          </option>
        ))}
      </Select>
    </label>
  );
}

export function Metric({ name, value, hint }: { name: string; value: React.ReactNode; hint?: string }) {
  return (
    <div className="flex items-baseline justify-between gap-3 border-b border-line py-1.5 text-[13px] last:border-b-0">
      <span className="text-muted">
        {name}
        {hint ? <span className="ml-1 text-[11px]">({hint})</span> : null}
      </span>
      <span className="num font-medium">{value}</span>
    </div>
  );
}

export function SalesReportBody({ report }: { report: SalesReport }) {
  return (
    <div>
      <Metric name="Leads processed" value={count(report.leads_processed)} />
      <Metric name="Emails sent" value={count(report.outreach_executed?.emails)} />
      <Metric name="Calls placed" value={count(report.outreach_executed?.calls)} />
      <Metric name="Response rate" value={percent(report.response_rate)} />
      <Metric name="Meetings booked" value={count(report.meetings_booked)} />
      <Metric name="Pending follow-ups" value={count(report.pending_follow_ups)} />
      <Metric name="LLM cost" value={usd(report.cost_usd?.llm)} />
      <Metric name="Voice cost" value={usd(report.cost_usd?.voice)} />
      <Metric name="Cost per interaction" value={usd(report.cost_per_interaction_usd)} />
      <Metric name="Failed executions" value={count(report.failed_executions)} />
      <Metric name="CRM updates waiting" value={count(report.crm_updates_waiting)} />
    </div>
  );
}

export function BlockedNotice({ reasons }: { reasons: string[] }) {
  return (
    <Notice tone="error">
      <p className="font-medium">The policy engine refused this action.</p>
      <ul className="mt-1 list-disc pl-4">
        {reasons.map((r) => (
          <li key={r}>{label(r)}</li>
        ))}
      </ul>
    </Notice>
  );
}
