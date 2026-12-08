"use client";

import * as React from "react";
import { Ban, Headset, Phone, PhoneOff, Sparkles } from "lucide-react";
import { AutonomySelect, BlockedNotice, ConversationTimeline, ResearchView, SalesReportBody } from "@/components/domain";
import { Loaded, Notice, PageHeader, RefreshButton } from "@/components/data-state";
import { InlineJson, KeyValue, Section } from "@/components/key-value";
import { QuickForm } from "@/components/quick-form";
import { Flag, StatusBadge } from "@/components/status-badge";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardBody, CardHeader } from "@/components/ui/card";
import { Select } from "@/components/ui/input";
import { Sheet } from "@/components/ui/sheet";
import { Table, Td, Th, Tr } from "@/components/ui/table";
import { Tabs } from "@/components/ui/tabs";
import { useToast } from "@/components/ui/toast";
import { api, query } from "@/lib/api";
import { dateTime, label, seconds, usd } from "@/lib/format";
import type { Call, Json, Lead, LeadDetail, SalesReport } from "@/lib/types";
import { useAction, useApi, useLinked, useLiveWhile } from "@/lib/use-api";

const STATUSES = ["NEW", "RESEARCHED", "OUTREACH_PREPARED", "CONTACTED", "RESPONDED", "QUALIFIED", "MEETING_BOOKED", "HANDED_OFF", "FOLLOW_UP_PENDING", "UNSUBSCRIBED", "MANUAL_REVIEW", "FAILED", "CLOSED"];
type Tab = "leads" | "add" | "reply" | "reports";

function NextAction({ action }: { action: Json | null | undefined }) {
  if (!action || !action.next_action) return <span className="text-muted">—</span>;
  return (
    <div>
      <div className="flex flex-wrap items-center gap-1.5">
        <Badge tone="accent">{label(action.next_action)}</Badge>
        {action.requires_approval ? <Badge tone="amber">Needs approval</Badge> : null}
      </div>
      {action.reason ? <p className="mt-0.5 text-xs text-muted">{String(action.reason)}</p> : null}
    </div>
  );
}

function SimulateReply({ from, leads, onDone }: { from?: string; leads?: Lead[]; onDone: () => void }) {
  const [result, setResult] = React.useState<Json | null>(null);
  const options = (leads ?? []).filter((l) => l.email).map((l) => ({ value: l.email as string, label: `${l.name || l.email} — ${l.company || "no company"}` }));
  return (
    <div className="space-y-3">
      <QuickForm
        key={from ?? "any"}
        submit="Send as the lead"
        fields={[
          from !== undefined
            ? { name: "from", label: "From", initial: from, required: true }
            : { name: "from", label: "From (lead)", type: "select" as const, required: true, options, placeholder: "Choose a lead…" },
          { name: "channel", label: "Channel", type: "select", initial: "email", options: [{ value: "email", label: "Email" }, { value: "voice", label: "Voice" }] },
          { name: "subject", label: "Subject", wide: true, placeholder: "Re: your message" },
          { name: "body", label: "Message", type: "textarea", required: true, placeholder: "Sounds interesting — can we talk on Thursday at 3pm?" },
        ]}
        onSubmit={async (v) => {
          setResult(await api<Json>("/api/sales/inbound", { body: v }));
          onDone();
        }}
      />
      {result ? (
        <Notice>
          <p className="mb-1 font-medium">The agent handled the reply</p>
          <KeyValue data={result} hideEmpty />
        </Notice>
      ) : null}
    </div>
  );
}

function CallCard({ call }: { call: Call }) {
  return (
    <li className="rounded-md border border-line">
      <div className="flex flex-wrap items-center gap-2 border-b border-line px-3 py-2 text-xs text-muted">
        <StatusBadge status={call.status} />
        {call.outcome ? <Badge>{label(call.outcome)}</Badge> : null}
        <span>{call.direction === "in" ? "Inbound" : "Outbound"}</span>
        <span className="num">{seconds(call.duration_s)}</span>
        <span className="num">cost {usd(call.cost_usd)}</span>
        <span className="num ml-auto">{dateTime(call.started_at)}</span>
      </div>
      <div className="space-y-3 p-3 text-[13px]">
        <div>
          <h4 className="mb-1 text-xs font-semibold text-ink-2">Summary</h4>
          <p className={call.summary ? "whitespace-pre-wrap" : "text-muted"}>{call.summary || "No summary yet."}</p>
        </div>
        <div>
          <h4 className="mb-1 text-xs font-semibold text-ink-2">Tools used ({call.tool_calls.length})</h4>
          {call.tool_calls.length === 0 ? (
            <p className="text-muted">The agent used no tools.</p>
          ) : (
            <ul className="space-y-1.5">
              {call.tool_calls.map((t, i) => (
                <li key={i} className="rounded border border-line bg-zinc-50/60 px-2 py-1.5">
                  <p className="flex items-center gap-2">
                    <span className="font-mono text-xs font-medium">{t.tool}</span>
                    {typeof t.ms === "number" ? <span className="num text-xs text-muted">{t.ms} ms</span> : null}
                  </p>
                  <p className="mt-0.5 text-xs text-muted">Arguments</p>
                  <InlineJson data={t.arguments} />
                  <p className="mt-0.5 text-xs text-muted">Result</p>
                  <InlineJson data={t.result} />
                </li>
              ))}
            </ul>
          )}
        </div>
        <details>
          <summary className="cursor-pointer text-xs font-semibold text-ink-2">Transcript ({call.transcript.length} turns)</summary>
          {call.transcript.length === 0 ? (
            <p className="mt-1 text-muted">No transcript was recorded.</p>
          ) : (
            <ol className="mt-2 space-y-1.5">
              {call.transcript.map((t, i) => (
                <li key={i} className="grid grid-cols-[4.5rem_1fr] gap-2">
                  <span className="text-xs font-medium capitalize text-muted">{t.speaker ?? "?"}</span>
                  <span className="whitespace-pre-wrap">{t.text}</span>
                </li>
              ))}
            </ol>
          )}
        </details>
      </div>
    </li>
  );
}

export default function SalesPage() {
  const toast = useToast();
  const [tab, setTab] = React.useState<Tab>("leads");
  const [status, setStatus] = React.useState("");
  const [open, setOpen] = React.useState<string | null>(null);
  const [blocked, setBlocked] = React.useState<string[] | null>(null);
  const [imported, setImported] = React.useState<Json | null>(null);
  // A browser call in progress: the Twilio call object, kept out of state because it is not serialisable.
  const live = React.useRef<{ disconnect: () => void } | null>(null);
  const [talking, setTalking] = React.useState<false | "connecting" | "live">(false);

  const leads = useApi<Lead[]>(`/api/sales/leads${query({ status })}`);
  const settings = useApi<{ autonomy_level: number }>("/api/sales/settings");
  const daily = useApi<SalesReport>(tab === "reports" ? "/api/sales/reports/daily" : null);
  const weekly = useApi<SalesReport>(tab === "reports" ? "/api/sales/reports/weekly" : null);
  const detail = useApi<LeadDetail>(open ? `/api/sales/leads/${open}` : null);
  // A new lead is researched and planned by the worker: keep the list and the open lead current until that is done.
  useLiveWhile(leads, (leads.data ?? []).some((l) => l.status === "NEW" || l.status === "RESEARCHED"));
  useLiveWhile(detail, detail.data?.status === "NEW" || detail.data?.status === "RESEARCHED");
  useLinked("lead", setOpen);
  const action = useAction();

  function openLead(id: string | null) {
    setBlocked(null);
    setOpen(id);
  }

  function refreshLead() {
    detail.refresh();
    leads.refresh();
  }

  async function plan(id: string) {
    await action.run(
      "plan",
      async () => {
        const out = await api<Json>(`/api/sales/leads/${id}/plan`, { method: "POST" });
        const summary = Object.entries(out ?? {}).filter(([, v]) => typeof v !== "object" || v === null).map(([k, v]) => `${label(k)}: ${String(v)}`).join(" · ");
        toast.ok("Next action planned", summary || undefined);
      },
      (e) => toast.error("Planning failed", e.status === 403 ? "Only a sales manager or SDR may ask for a plan." : e.message),
    );
    refreshLead();
  }

  // Talk to the agent from this page, as the lead would: the computer's microphone, no phone and no number.
  async function talk(id: string) {
    setBlocked(null);
    await action.run(
      "talk",
      async () => {
        const out = await api<{ call_id: string; token: string }>(`/api/voice/browser/${id}`, { method: "POST" });
        const { Device } = await import("@twilio/voice-sdk");
        const device = new Device(out.token, { logLevel: "error" });
        const call = await device.connect({ params: { call: out.call_id } });
        live.current = call;
        setTalking("connecting"); // waiting for the microphone and for the agent's side to answer
        call.on("accept", () => setTalking("live"));
        const over = () => {
          live.current = null;
          setTalking(false);
          device.destroy();
          refreshLead();
        };
        call.on("disconnect", over);
        call.on("cancel", over);
        call.on("error", (e: { message?: string }) => {
          toast.error("Browser call failed", e.message ?? "The call could not be connected.");
          over();
        });
        toast.ok("Browser call started", "Allow the microphone if the browser asks, then speak.");
      },
      (e) => {
        if (e.blockedBy.length > 0) setBlocked(e.blockedBy);
        else toast.error("Browser call not started", e.status === 403 && e.message === "access denied" ? "Only a sales manager may start a call." : e.message);
      },
    );
  }

  function hangUp() {
    live.current?.disconnect();
  }

  async function call(id: string) {
    setBlocked(null);
    await action.run(
      "call",
      async () => {
        const out = await api<{ call_id: string }>(`/api/voice/outbound/${id}`, { method: "POST" });
        toast.ok("Voice call started", out.call_id);
      },
      (e) => {
        // A 403 with blocked_by is the policy engine refusing; a plain 403 is the role check.
        if (e.blockedBy.length > 0) setBlocked(e.blockedBy);
        else toast.error("Call not started", e.status === 403 && e.message === "access denied" ? "Only a sales manager may start a voice call." : e.message);
      },
    );
    refreshLead();
  }

  async function blacklist(id: string) {
    if (!window.confirm("Blacklist this lead? No further outreach will be sent to them.")) return;
    await action.run(
      "blacklist",
      async () => {
        await api(`/api/sales/leads/${id}/blacklist`, { method: "POST" });
        toast.ok("Lead blacklisted");
      },
      (e) => toast.error("Not blacklisted", e.status === 403 ? "Only a sales manager may blacklist a lead." : e.message),
    );
    refreshLead();
  }

  const lead = detail.data;
  return (
    <>
      <PageHeader title="Sales" description="Leads are researched, a next action is planned, and the policy engine decides what may be sent.">
        <AutonomySelect level={settings.data?.autonomy_level} onChanged={settings.refresh} />
        <RefreshButton onClick={() => { leads.refresh(); settings.refresh(); daily.refresh(); weekly.refresh(); }} loading={leads.loading || daily.loading || weekly.loading} />
      </PageHeader>

      <Tabs
        className="mb-4"
        value={tab}
        onChange={setTab}
        tabs={[
          { id: "leads", label: "Leads", count: leads.data?.length },
          { id: "add", label: "Add & import" },
          { id: "reply", label: "Simulate reply" },
          { id: "reports", label: "Reports" },
        ]}
      />

      {tab === "leads" ? (
        <Card>
          <div className="flex items-center gap-2 border-b border-line px-4 py-2">
            <Select className="w-52" value={status} onChange={(e) => setStatus(e.target.value)} aria-label="Status">
              <option value="">All statuses</option>
              {STATUSES.map((s) => (
                <option key={s} value={s}>
                  {label(s)}
                </option>
              ))}
            </Select>
          </div>
          <Loaded q={leads} empty={status ? "No lead has this status." : "No leads yet. Add one or import a CSV."}>
            {(rows) => (
              <Table>
                <thead>
                  <tr>
                    <Th>Lead</Th>
                    <Th>Company</Th>
                    <Th>Status</Th>
                    <Th>Email consent</Th>
                    <Th>Voice consent</Th>
                    <Th>Next action</Th>
                    <Th>Created</Th>
                  </tr>
                </thead>
                <tbody>
                  {rows.map((l) => (
                    <Tr key={l.id} onClick={() => openLead(l.id)}>
                      <Td>
                        <p className="font-medium">{l.name || "Unnamed lead"}</p>
                        <p className="text-xs text-muted">{l.email ?? "No email"}</p>
                      </Td>
                      <Td>
                        <p>{l.company || "—"}</p>
                        <p className="text-xs text-muted">{l.title}</p>
                      </Td>
                      <Td>
                        <div className="flex flex-wrap gap-1">
                          <StatusBadge status={l.status} />
                          {l.blacklisted ? <Badge tone="red">Blacklisted</Badge> : null}
                        </div>
                      </Td>
                      <Td>
                        <Flag on={l.consent_email} yes="Granted" no="None" />
                      </Td>
                      <Td>
                        <Flag on={l.consent_voice} yes="Granted" no="None" />
                      </Td>
                      <Td className="max-w-xs">
                        <NextAction action={l.next_action} />
                      </Td>
                      <Td className="num whitespace-nowrap text-muted">{dateTime(l.created_at)}</Td>
                    </Tr>
                  ))}
                </tbody>
              </Table>
            )}
          </Loaded>
        </Card>
      ) : null}

      {tab === "add" ? (
        <div className="grid grid-cols-2 gap-4">
          <Card className="self-start">
            <CardHeader title="Add a lead" description="Research and planning start as soon as it is saved" />
            <CardBody>
              <QuickForm
                submit="Add lead"
                fields={[
                  { name: "name", label: "Name" },
                  { name: "email", label: "Email", type: "email", required: true },
                  { name: "company", label: "Company" },
                  { name: "title", label: "Job title" },
                  { name: "website", label: "Website", placeholder: "https://…" },
                  { name: "phone", label: "Phone", placeholder: "+1 555 010 0000" },
                  { name: "timezone", label: "Time zone", placeholder: "UTC", wide: true },
                  { name: "consent_email", label: "Has consented to email", type: "checkbox" },
                  { name: "consent_voice", label: "Has consented to voice calls", type: "checkbox" },
                ]}
                onSubmit={async (v) => {
                  const out = await api<Json>("/api/sales/leads", { body: v });
                  toast.ok(out.duplicate ? "Lead already exists" : "Lead added", typeof out.lead_id === "string" ? out.lead_id : undefined);
                  leads.refresh();
                }}
              />
            </CardBody>
          </Card>
          <Card className="self-start">
            <CardHeader title="Import a CSV" description="Columns: name, email, phone, company, website, title, timezone, consent_email, consent_voice" />
            <CardBody className="space-y-3">
              <QuickForm
                columns={1}
                submit="Import leads"
                fields={[{ name: "file", label: "CSV file", type: "file", required: true, accept: ".csv,text/csv" }]}
                onSubmit={async (v) => {
                  const form = new FormData();
                  form.set("file", v.file as File);
                  setImported(await api<Json>("/api/sales/leads/import", { form }));
                  leads.refresh();
                }}
              />
              {imported ? (
                <Notice>
                  <p className="mb-1 font-medium">Import finished</p>
                  <KeyValue data={imported} />
                </Notice>
              ) : null}
            </CardBody>
          </Card>
        </div>
      ) : null}

      {tab === "reply" ? (
        <Card className="max-w-2xl">
          <CardHeader title="Simulate a reply" description="Posts an inbound message as if the lead had answered, so you can watch the agent classify it and act" />
          <CardBody>
            <SimulateReply leads={leads.data} onDone={leads.refresh} />
          </CardBody>
        </Card>
      ) : null}

      {tab === "reports" ? (
        <div className="grid grid-cols-2 gap-4">
          <Card>
            <CardHeader title="Daily report" description="Last 24 hours" />
            <Loaded q={daily}>
              {(r) => (
                <CardBody className="py-2">
                  <SalesReportBody report={r} />
                </CardBody>
              )}
            </Loaded>
          </Card>
          <Card>
            <CardHeader title="Weekly report" description="Last 7 days" />
            <Loaded q={weekly}>
              {(r) => (
                <CardBody className="py-2">
                  <SalesReportBody report={r} />
                </CardBody>
              )}
            </Loaded>
          </Card>
        </div>
      ) : null}

      <Sheet
        open={open !== null}
        onClose={() => openLead(null)}
        wide
        title={lead ? lead.name || "Unnamed lead" : "Lead"}
        subtitle={
          lead ? (
            <>
              <StatusBadge status={lead.status} />
              {lead.blacklisted ? <Badge tone="red">Blacklisted</Badge> : null}
              <span>{[lead.title, lead.company].filter(Boolean).join(" at ")}</span>
              <span className="font-mono">{lead.id}</span>
            </>
          ) : undefined
        }
        actions={<RefreshButton onClick={detail.refresh} loading={detail.loading} />}
      >
        <Loaded q={detail}>
          {(x) => (
            <>
              <div className="flex flex-wrap items-center gap-2">
                <Button variant="primary" busy={action.busy === "plan"} onClick={() => plan(x.id)}>
                  <Sparkles /> Plan next action
                </Button>
                <Button busy={action.busy === "call"} onClick={() => call(x.id)}>
                  <Phone /> Start voice call
                </Button>
                {talking ? (
                  <Button variant="danger" onClick={hangUp}>
                    <PhoneOff /> {talking === "live" ? "End browser call" : "Connecting… (allow the microphone)"}
                  </Button>
                ) : (
                  <Button busy={action.busy === "talk"} onClick={() => talk(x.id)}>
                    <Headset /> Talk in browser
                  </Button>
                )}
                <Button variant="danger" className="ml-auto" disabled={x.blacklisted} busy={action.busy === "blacklist"} onClick={() => blacklist(x.id)}>
                  <Ban /> {x.blacklisted ? "Blacklisted" : "Blacklist"}
                </Button>
              </div>
              {blocked ? <BlockedNotice reasons={blocked} /> : null}

              <Section title="Contact and consent">
                <KeyValue data={{ email: x.email, phone: x.phone, website: x.website, time_zone: x.timezone, source: x.source, crm_id: x.crm_id, created: dateTime(x.created_at) }} />
                <div className="mt-3 flex flex-wrap gap-1.5">
                  <Flag on={x.consent_email} yes="Email consent granted" no="No email consent" />
                  <Flag on={x.consent_voice} yes="Voice consent granted" no="No voice consent" />
                </div>
              </Section>

              <Section title="Proposed next action">
                {x.next_action && Object.keys(x.next_action).length > 0 ? (
                  <div className="space-y-3">
                    <NextAction action={x.next_action} />
                    {x.next_action.email_subject || x.next_action.email_body ? (
                      <div className="rounded-md border border-line bg-zinc-50/60">
                        <p className="border-b border-line px-3 py-2 text-[13px]">
                          <span className="text-muted">Subject </span>
                          <span className="font-medium">{String(x.next_action.email_subject ?? "")}</span>
                        </p>
                        <p className="whitespace-pre-wrap px-3 py-2 text-[13px] leading-5">{String(x.next_action.email_body ?? "")}</p>
                      </div>
                    ) : null}
                    <KeyValue
                      hideEmpty
                      data={Object.fromEntries(Object.entries(x.next_action).filter(([k]) => !["next_action", "reason", "requires_approval", "email_subject", "email_body", "lead_id"].includes(k)))}
                    />
                  </div>
                ) : (
                  <p className="text-[13px] text-muted">No action is planned. Use “Plan next action”.</p>
                )}
              </Section>

              <Section title="Research">
                <ResearchView research={x.research} />
              </Section>

              {Object.keys(x.qualification ?? {}).length > 0 ? (
                <Section title="Qualification">
                  <KeyValue data={x.qualification} />
                </Section>
              ) : null}

              <Section title={`Conversation (${x.conversation.length})`}>
                <ConversationTimeline items={x.conversation} />
              </Section>

              <Section title="Simulate a reply from this lead">
                {x.email ? <SimulateReply from={x.email} onDone={refreshLead} /> : <p className="text-[13px] text-muted">This lead has no email address to reply from.</p>}
              </Section>

              <Section title={`Meetings (${x.meetings.length})`}>
                {x.meetings.length === 0 ? (
                  <p className="text-[13px] text-muted">No meeting is booked.</p>
                ) : (
                  <ul className="space-y-2">
                    {x.meetings.map((m) => (
                      <li key={m.id} className="flex flex-wrap items-center gap-3 rounded-md border border-line px-3 py-2 text-[13px]">
                        <span className="num font-medium">
                          {dateTime(m.starts_at)} – {dateTime(m.ends_at).slice(-5)}
                        </span>
                        <Badge tone="grey">booked via {m.booked_via}</Badge>
                        {m.meeting_link ? (
                          <a href={m.meeting_link} target="_blank" rel="noreferrer" className="ml-auto break-all text-accent hover:underline">
                            Meeting link
                          </a>
                        ) : null}
                      </li>
                    ))}
                  </ul>
                )}
              </Section>

              <Section title={`Calls (${x.calls.length})`}>
                {x.calls.length === 0 ? (
                  <p className="text-[13px] text-muted">No voice calls.</p>
                ) : (
                  <ul className="space-y-3">
                    {x.calls.map((c) => (
                      <CallCard key={c.id} call={c} />
                    ))}
                  </ul>
                )}
              </Section>

              <Section title={`Scheduled actions (${x.scheduled.length})`}>
                {x.scheduled.length === 0 ? (
                  <p className="text-[13px] text-muted">Nothing is scheduled for this lead.</p>
                ) : (
                  <ul className="space-y-2">
                    {x.scheduled.map((s) => (
                      <li key={s.id} className="flex flex-wrap items-center gap-3 rounded-md border border-line px-3 py-2 text-[13px]">
                        <span className="font-medium">{label(s.kind)}</span>
                        <span className="num text-ink-2">due {dateTime(s.due_at)}</span>
                        <StatusBadge status={s.status} />
                        <span className="min-w-0 flex-1">
                          <InlineJson data={s.payload} />
                        </span>
                      </li>
                    ))}
                  </ul>
                )}
              </Section>
            </>
          )}
        </Loaded>
      </Sheet>
    </>
  );
}
