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
import type { Notification, Overview, SalesReport } from "@/lib/types";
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

function Stat({ name, value, href, tone }: { name: string; value: number | undefined; href?: string; tone?: "amber" | "red" }) {
  const body = (
    <div className={cn("rounded-lg border border-line bg-surface px-4 py-3", href && "transition-colors hover:border-line-strong")}>
      <p className="text-xs text-muted">{name}</p>
      <p className={cn("num mt-1 text-2xl font-semibold tracking-tight", value && tone === "amber" && "text-amber-700", value && tone === "red" && "text-red-700")}>
        {value === undefined ? "—" : count(value)}
      </p>
    </div>
  );
  return href ? <Link href={href}>{body}</Link> : body;
}

export default function OverviewPage() {
  const overview = useApi<Overview>("/api/overview");
  const metrics = useApi<RecruitmentMetrics>("/api/recruitment/metrics");
  const daily = useApi<SalesReport>("/api/sales/reports/daily");
  const notes = useApi<Notification[]>("/api/notifications");
  const all = [overview, metrics, daily, notes];
  const o = overview.data;

  async function markRead(id: number) {
    await api(`/api/notifications/${id}/read`, { method: "POST" }).catch(() => undefined);
    notes.refresh();
  }

  return (
    <>
      <PageHeader title="Overview" description="What is running, what is waiting on a person, and what it costs.">
        <RefreshButton onClick={() => all.forEach((q) => q.refresh())} loading={all.some((q) => q.loading)} />
      </PageHeader>

      {overview.error ? (
        <Card className="mb-4">
          <Loaded q={overview}>{() => null}</Loaded>
        </Card>
      ) : (
        <div className="mb-4 grid grid-cols-4 gap-3 xl:grid-cols-7">
          <Stat name="Candidates" value={o?.candidates} href="/recruitment" />
          <Stat name="Leads" value={o?.leads} href="/sales" />
          <Stat name="Invoices" value={o?.invoices} href="/finance" />
          <Stat name="Pending approvals" value={o?.pending_approvals} href="/approvals" tone="amber" />
          <Stat name="Open dead letters" value={o?.open_dead_letters} href="/executions" tone="red" />
          <Stat name="Scheduled actions" value={o?.scheduled_actions} href="/settings" />
          <Stat name="LLM tokens" value={o?.llm_tokens} />
        </div>
      )}

      <div className="grid grid-cols-3 items-start gap-4">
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
                      <span className="num text-[13px] font-medium">{count(n)}</span>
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

        <Card className="col-span-2">
          <CardHeader title="Latest notifications" description="Addressed to your role" />
          <Loaded q={notes} empty="No notifications.">
            {(list) => (
              <ul>
                {list.slice(0, 10).map((n) => (
                  <li key={n.id} className="flex items-start gap-3 border-b border-line px-4 py-2 last:border-b-0">
                    <span className={cn("mt-1.5 size-1.5 shrink-0 rounded-full", n.read ? "bg-zinc-300" : "bg-accent")} aria-label={n.read ? "Read" : "Unread"} />
                    <div className="min-w-0 flex-1">
                      <p className={cn("truncate text-[13px]", !n.read && "font-medium")}>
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
