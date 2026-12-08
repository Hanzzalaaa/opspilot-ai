"use client";

import * as React from "react";
import { ExtractedResume, IssueList, ResearchView, ReviewEvidence } from "@/components/domain";
import { Loaded, Notice, PageHeader, RefreshButton } from "@/components/data-state";
import { KeyValue } from "@/components/key-value";
import { StatusBadge } from "@/components/status-badge";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { Input, Select } from "@/components/ui/input";
import { Tabs } from "@/components/ui/tabs";
import { useToast } from "@/components/ui/toast";
import { api, getUser, query } from "@/lib/api";
import { dateTime, label, money } from "@/lib/format";
import type { Approval, Issue, Json, Research, Review } from "@/lib/types";
import { useApi, useLinked } from "@/lib/use-api";
import { cn } from "@/lib/utils";

function Block({ title, children }: { title: string; children: React.ReactNode }) {
  return (
    <div>
      <h3 className="mb-1.5 text-[13px] font-semibold text-ink">{title}</h3>
      {children}
    </div>
  );
}

function Amount({ name, value, currency, strong }: { name: string; value: unknown; currency: string | null; strong?: boolean }) {
  return (
    <div className="rounded-md border border-line px-3 py-2">
      <p className="text-xs text-muted">{name}</p>
      <p className={"num mt-0.5 " + (strong ? "text-[17px] font-semibold" : "text-[14px] font-medium")}>{money(value, currency)}</p>
    </div>
  );
}

/** Each kind of approval shows what the person deciding needs to read; anything unknown falls back to a key/value view. */
function Payload({ approval }: { approval: Approval }) {
  const p = approval.payload ?? {};
  if (approval.kind === "candidate_review") {
    const { review, extracted, ...rest } = p as { review?: Review; extracted?: Json } & Json;
    return (
      <div className="space-y-4">
        <KeyValue data={rest} hideEmpty />
        <Block title="Evidence review">
          <ReviewEvidence review={review} />
        </Block>
        <details className="rounded-md border border-line">
          <summary className="cursor-pointer px-3 py-2 text-xs font-medium text-ink-2">Extracted résumé fields</summary>
          <div className="border-t border-line p-3">
            <ExtractedResume extracted={extracted} />
          </div>
        </details>
      </div>
    );
  }
  if (approval.kind === "outreach") {
    const { action, research, ...rest } = p as { action?: Json; research?: Research } & Json;
    const { email_subject, email_body, reason, next_action, ...other } = (action ?? {}) as Json;
    return (
      <div className="space-y-4">
        <div className="flex flex-wrap items-center gap-2 text-[14px]">
          {next_action ? <Badge tone="accent">{label(next_action)}</Badge> : null}
          {rest.replying ? <Badge>Reply to the lead</Badge> : <Badge tone="grey">First contact / follow-up</Badge>}
        </div>
        <Block title="Why the agent proposes this">
          <p className="text-[14px]">{reason ? String(reason) : "No reason given."}</p>
        </Block>
        {email_subject || email_body ? (
          <Block title="Drafted email">
            <div className="rounded-md border border-line bg-zinc-50/60">
              <p className="border-b border-line px-3 py-2 text-[14px]">
                <span className="text-muted">Subject </span>
                <span className="font-medium">{String(email_subject ?? "")}</span>
              </p>
              <p className="whitespace-pre-wrap break-words px-3 py-2 text-[14px] leading-5">{String(email_body ?? "")}</p>
            </div>
          </Block>
        ) : null}
        <Block title="Other details">
          <KeyValue data={other} hideEmpty />
        </Block>
        <details className="rounded-md border border-line">
          <summary className="cursor-pointer px-3 py-2 text-xs font-medium text-ink-2">Research behind this message</summary>
          <div className="border-t border-line p-3">
            <ResearchView research={research} />
          </div>
        </details>
      </div>
    );
  }
  if (approval.kind.startsWith("invoice")) {
    const { subtotal, tax, total, currency, issues, explanation, ...rest } = p as { issues?: Issue[] } & Json;
    const cur = typeof currency === "string" ? currency : null;
    return (
      <div className="space-y-4">
        <KeyValue data={rest} hideEmpty />
        <div className="grid grid-cols-3 gap-2">
          <Amount name="Subtotal" value={subtotal} currency={cur} />
          <Amount name="Tax" value={tax} currency={cur} />
          <Amount name="Total" value={total} currency={cur} strong />
        </div>
        {explanation ? (
          <Block title="Explanation">
            <p className="text-[14px]">{String(explanation)}</p>
          </Block>
        ) : null}
        <Block title="Validation issues">
          <IssueList issues={issues} />
        </Block>
      </div>
    );
  }
  return <KeyValue data={p} />;
}

function actionVariant(action: string): "primary" | "danger" | "outline" {
  if (action.startsWith("approve") || action === "hire" || action === "confirm") return "primary";
  if (action.startsWith("reject") || action === "decline") return "danger";
  return "outline";
}

function ApprovalCard({ approval, onDecided }: { approval: Approval; onDecided: () => void }) {
  const toast = useToast();
  const [note, setNote] = React.useState("");
  const [busy, setBusy] = React.useState<string | null>(null);
  const [error, setError] = React.useState<string | null>(null);
  const [role, setRole] = React.useState<string | null>(null);
  React.useEffect(() => setRole(getUser()?.role ?? null), []);
  const pending = approval.status === "pending";
  const mayDecide = role === null || role === "admin" || role === approval.required_role;

  async function decide(action: string) {
    setBusy(action);
    setError(null);
    try {
      await api(`/api/approvals/${approval.id}/decide`, { body: { action, note } });
      toast.ok(`${label(action)}: ${approval.title}`);
      onDecided();
    } catch (e) {
      // 403 (not your role) and 409 (already decided) carry the server's own sentence.
      setError(e instanceof Error ? e.message : String(e));
    } finally {
      setBusy(null);
    }
  }

  return (
    <Card className="overflow-visible">
      <header className="flex flex-wrap items-start justify-between gap-3 border-b border-line px-4 py-3">
        <div className="min-w-0">
          <h2 className="text-sm font-semibold">{approval.title}</h2>
          <p className="mt-1 flex flex-wrap items-center gap-1.5 text-xs text-muted">
            <Badge tone="grey">{approval.module}</Badge>
            <Badge>{label(approval.kind)}</Badge>
            <span>
              {approval.entity_type} <span className="font-mono">{approval.entity_id}</span>
            </span>
            <span>· requested {dateTime(approval.created_at)}</span>
          </p>
        </div>
        <div className="flex shrink-0 items-center gap-1.5 text-xs text-muted">
          Decided by
          <Badge tone="accent">{label(approval.required_role)}</Badge>
          <StatusBadge status={pending ? "pending" : approval.decision} text={pending ? "Pending" : label(approval.decision)} />
        </div>
      </header>
      <div className="p-4">
        <Payload approval={approval} />
      </div>
      <footer className="sticky bottom-0 space-y-2 rounded-b-2xl border-t border-line bg-sunken px-4 py-3">
        {pending ? (
          <>
            {!mayDecide ? <p className="text-xs text-muted">Only a {label(approval.required_role).toLowerCase()} or an admin may decide this; the server will refuse other roles.</p> : null}
            <div className="flex flex-wrap items-center gap-2">
              <Input className="min-w-56 flex-1" value={note} onChange={(e) => setNote(e.target.value)} placeholder="Optional note, kept in the audit log" aria-label="Note" />
              {approval.actions.map((a) => (
                <Button key={a} variant={actionVariant(a)} busy={busy === a} disabled={busy !== null} onClick={() => decide(a)}>
                  {label(a)}
                </Button>
              ))}
            </div>
            {error ? <Notice tone="error">{error}</Notice> : null}
          </>
        ) : (
          <KeyValue data={{ decision: label(approval.decision), note: approval.note, decided_by: approval.decided_by, decided_at: dateTime(approval.decided_at) }} hideEmpty />
        )}
      </footer>
    </Card>
  );
}

export default function ApprovalsPage() {
  const [status, setStatus] = React.useState<"pending" | "decided">("pending");
  const [module, setModule] = React.useState("");
  const q = useApi<Approval[]>(`/api/approvals${query({ status, module })}`);
  const [picked, setPicked] = React.useState<string | null>(null);
  useLinked("id", setPicked);

  return (
    <>
      <PageHeader title="Approvals" description="Decisions the agents may not take alone. Each one names the role that decides it.">
        <Select className="w-44" value={module} onChange={(e) => setModule(e.target.value)} aria-label="Module">
          <option value="">All modules</option>
          <option value="recruitment">Recruitment</option>
          <option value="sales">Sales</option>
          <option value="finance">Finance</option>
        </Select>
        <RefreshButton onClick={q.refresh} loading={q.loading} />
      </PageHeader>

      <Tabs
        className="mb-4"
        value={status}
        onChange={setStatus}
        tabs={[
          { id: "pending", label: "Pending", count: status === "pending" ? q.data?.length : undefined },
          { id: "decided", label: "Decided", count: status === "decided" ? q.data?.length : undefined },
        ]}
      />

      <Loaded q={q} empty={status === "pending" ? "Nothing is waiting for a decision." : "No decisions have been recorded yet."}>
        {(list) => {
          // An inbox: the queue on the left, one decision at a time on the right.
          const current = list.find((a) => a.id === picked) ?? list[0];
          return (
            <div className="grid grid-cols-1 items-start gap-5 lg:grid-cols-[minmax(260px,340px)_1fr]">
              <Card className="lg:sticky lg:top-6 lg:max-h-[calc(100vh-3rem)] lg:overflow-y-auto">
                <ul>
                  {list.map((a) => {
                    const on = a.id === current.id;
                    return (
                      <li key={a.id} className="border-b border-line last:border-b-0">
                        <button
                          type="button"
                          aria-current={on ? "true" : undefined}
                          onClick={() => setPicked(a.id)}
                          className={cn("block w-full border-l-[3px] px-4 py-3 text-left transition-colors", on ? "border-wait bg-sunken" : "border-transparent hover:bg-sunken")}
                        >
                          <span className={cn("block text-[14px] leading-snug", on ? "font-semibold text-ink" : "font-medium text-ink-2")}>{a.title}</span>
                          <span className="mt-1 block text-[13px] text-muted">
                            {label(a.module)}, for the {label(a.required_role).toLowerCase()}
                          </span>
                          <span className="num block text-[12px] text-muted">{dateTime(a.created_at)}</span>
                        </button>
                      </li>
                    );
                  })}
                </ul>
              </Card>
              <ApprovalCard key={current.id} approval={current} onDecided={q.refresh} />
            </div>
          );
        }}
      </Loaded>
    </>
  );
}
