"use client";

import Link from "next/link";
import { Metric, SalesReportBody } from "@/components/domain";
import { Empty, Loaded, PageHeader, RefreshButton } from "@/components/data-state";
import { StatusBadge } from "@/components/status-badge";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardBody, CardHeader } from "@/components/ui/card";
import { api } from "@/lib/api";
import { count, dateTime, label, seconds, usd } from "@/lib/format";
import type { Approval, Notification, Overview, SalesReport } from "@/lib/types";
import { useApi } from "@/lib/use-api";
import { cn } from "@/lib/utils";

interface RecruitmentMetrics {
  total_applications: number;
  pending_recruiter_reviews: number;
  interviews_scheduled: number;
  interview_cancellations: number;
  average_processing_seconds: number | null;
  pending_onboarding_tasks: number;
  workflow_cost_usd: number;
  estimated_admin_hours_saved: number;
}

/** One of the three automations: its count is the way in. */
function ModuleRow({ name, value, noun, href }: { name: string; value: number | undefined; noun: string; href: string }) {
  return (
    <Link href={href} className="group flex items-baseline justify-between gap-4 border-b border-line px-5 py-4 last:border-b-0 hover:bg-sunken">
      <span>
        <span className="block text-[15px] font-medium text-ink group-hover:underline">{name}</span>
        <span className="text-[13px] text-muted">{noun}</span>
      </span>
      <span className="display num text-[34px] font-semibold leading-none">{value === undefined ? "–" : count(value)}</span>
    </Link>
  );
}

export default function OverviewPage() {
  const overview = useApi<Overview>("/api/overview");
  const metrics = useApi<RecruitmentMetrics>("/api/recruitment/metrics");
  const daily = useApi<SalesReport>("/api/sales/reports/daily");
  const notes = useApi<Notification[]>("/api/notifications");
  const waiting = useApi<Approval[]>("/api/approvals?status=pending");
  const all = [overview, metrics, daily, notes, waiting];
  const o = overview.data;

  async function markRead(id: number) {
    await api(`/api/notifications/${id}/read`, { method: "POST" }).catch(() => undefined);
    notes.refresh();
  }

  return (
    <>
      <PageHeader title="Overview" description="What needs a decision, what the automations have done, and what it cost.">
        <RefreshButton onClick={() => all.forEach((q) => q.refresh())} loading={all.some((q) => q.loading)} />
      </PageHeader>

      {/* The page's first question: is anything waiting on a person? */}
      <div className="mb-5 grid grid-cols-1 items-stretch gap-5 lg:grid-cols-3">
        <section className="rounded-2xl bg-rail p-6 text-rail-text lg:col-span-2">
          <div className="flex flex-wrap items-end justify-between gap-4">
            <div className="flex items-end gap-4">
              <span className={cn("display num text-[76px] font-semibold leading-[0.85]", o?.pending_approvals ? "text-wait" : "text-white")}>
                {o ? count(o.pending_approvals) : "–"}
              </span>
              <p className="max-w-[34ch] pb-1 text-[17px] leading-snug text-white">
                {o?.pending_approvals === 0 ? "Nothing is waiting on a person. The automations are running on their own." : o?.pending_approvals === 1 ? "decision is waiting on a person" : "decisions are waiting on a person"}
              </p>
            </div>
            {o?.pending_approvals ? (
              <Link href="/approvals" className="inline-flex h-10 items-center rounded-lg bg-wait px-4 text-[14px] font-semibold text-rail hover:bg-[#ffb21f] focus-visible:outline-white">
                Review approvals
              </Link>
            ) : null}
          </div>
          {waiting.data && waiting.data.length > 0 ? (
            <ul className="mt-6 divide-y divide-white/10 border-t border-white/10">
              {waiting.data.slice(0, 4).map((a) => (
                <li key={a.id}>
                  <Link href={`/approvals?id=${a.id}`} className="flex items-baseline justify-between gap-4 py-3 hover:text-white focus-visible:outline-white">
                    <span className="min-w-0 truncate text-[15px] text-white">{a.title}</span>
                    <span className="shrink-0 text-[13px]">
                      {label(a.required_role)}, {dateTime(a.created_at)}
                    </span>
                  </Link>
                </li>
              ))}
            </ul>
          ) : null}
          {waiting.data && waiting.data.length > 4 ? <p className="pt-1 text-[13px]">and {waiting.data.length - 4} more</p> : null}
        </section>

        <Card className="flex flex-col">
          <ModuleRow name="Recruitment" noun="candidates" value={o?.candidates} href="/recruitment" />
          <ModuleRow name="Sales" noun="leads" value={o?.leads} href="/sales" />
          <ModuleRow name="Finance" noun="invoices" value={o?.invoices} href="/finance" />
          <div className="mt-auto flex items-center justify-between gap-3 bg-sunken px-5 py-3 text-[13px] text-ink-2">
            <Link href="/executions" className={cn("hover:underline", o?.open_dead_letters ? "font-semibold text-red-700" : "")}>
              {o ? count(o.open_dead_letters) : "–"} failed runs to retry
            </Link>
            <Link href="/settings" className="hover:underline">
              {o ? count(o.scheduled_actions) : "–"} actions scheduled
            </Link>
          </div>
        </Card>
      </div>
      {overview.error ? (
        <Card className="mb-5">
          <Loaded q={overview}>{() => null}</Loaded>
        </Card>
      ) : null}

      <div className="grid grid-cols-1 items-start gap-5 lg:grid-cols-3">
        <Card>
          <CardHeader title="Workflow executions" description="By status" actions={<Link href="/executions" className="text-xs text-accent hover:underline">View all</Link>} />
          <Loaded q={overview}>
            {(d) =>
              Object.keys(d.executions).length === 0 ? (
                <Empty>No workflow has run yet.</Empty>
              ) : (
                <CardBody className="py-2">
                  {Object.entries(d.executions).map(([status, n]) => (
                    <div key={status} className="flex items-center justify-between border-b border-line py-1.5 last:border-b-0">
                      <StatusBadge status={status} />
                      <span className="num text-[14px] font-medium">{count(n)}</span>
                    </div>
                  ))}
                </CardBody>
              )
            }
          </Loaded>
        </Card>

        <Card>
          <CardHeader title="LLM cost by module" description={o ? `${count(o.llm_tokens)} tokens in total` : undefined} />
          <Loaded q={overview}>
            {(d) =>
              Object.keys(d.llm_cost_usd).length === 0 ? (
                <Empty>No model usage recorded yet.</Empty>
              ) : (
                <CardBody className="py-2">
                  {Object.entries(d.llm_cost_usd).map(([module, cost]) => (
                    <Metric key={module} name={label(module)} value={usd(cost)} />
                  ))}
                </CardBody>
              )
            }
          </Loaded>
        </Card>

        <Card>
          <CardHeader title="Recruitment" description="Pipeline metrics" />
          <Loaded q={metrics}>
            {(m) => (
              <CardBody className="py-2">
                <Metric name="Applications" value={count(m.total_applications)} />
                <Metric name="Pending recruiter reviews" value={count(m.pending_recruiter_reviews)} />
                <Metric name="Interviews scheduled" value={count(m.interviews_scheduled)} />
                <Metric name="Interview cancellations" value={count(m.interview_cancellations)} />
                <Metric name="Average processing time" value={seconds(m.average_processing_seconds)} />
                <Metric name="Pending onboarding tasks" value={count(m.pending_onboarding_tasks)} />
                <Metric name="Workflow cost" value={usd(m.workflow_cost_usd)} />
                <Metric name="Admin hours saved" value={count(m.estimated_admin_hours_saved)} hint="estimate" />
              </CardBody>
            )}
          </Loaded>
        </Card>

        <Card>
          <CardHeader title="Sales" description="Daily report (last 24 hours)" />
          <Loaded q={daily}>
            {(r) => (
              <CardBody className="py-2">
                <SalesReportBody report={r} />
              </CardBody>
            )}
          </Loaded>
        </Card>

        <Card className="lg:col-span-2">
          <CardHeader title="Latest notifications" description="Addressed to your role" />
          <Loaded q={notes} empty="No notifications.">
            {(list) => (
              <ul>
                {list.slice(0, 10).map((n) => (
                  <li key={n.id} className="flex items-start gap-3 border-b border-line px-4 py-2 last:border-b-0">
                    <span className={cn("mt-1.5 size-1.5 shrink-0 rounded-full", n.read ? "bg-zinc-300" : "bg-accent")} aria-label={n.read ? "Read" : "Unread"} />
                    <div className="min-w-0 flex-1">
                      <p className={cn("truncate text-[14px]", !n.read && "font-medium")}>
                        {n.link ? (
                          <Link href={n.link} className="hover:underline" onClick={() => !n.read && markRead(n.id)}>
                            {n.title}
                          </Link>
                        ) : (
                          n.title
                        )}
                      </p>
                      {n.body ? <p className="truncate text-xs text-muted">{n.body}</p> : null}
                      <p className="num mt-0.5 flex items-center gap-2 text-xs text-muted">
                        <Badge tone="grey">{n.module}</Badge>
                        for {label(n.role).toLowerCase()} · {dateTime(n.at)}
                      </p>
                    </div>
                    {!n.read ? (
                      <Button size="sm" variant="ghost" onClick={() => markRead(n.id)}>
                        Mark read
                      </Button>
                    ) : null}
                  </li>
                ))}
              </ul>
            )}
          </Loaded>
        </Card>
      </div>
    </>
  );
}
