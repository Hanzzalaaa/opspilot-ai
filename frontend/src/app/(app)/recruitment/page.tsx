"use client";

import * as React from "react";
import { Check, UserCheck } from "lucide-react";
import { ConversationTimeline, ExtractedResume, ReviewEvidence } from "@/components/domain";
import { Loaded, Notice, PageHeader, RefreshButton } from "@/components/data-state";
import { Chips, KeyValue, Section } from "@/components/key-value";
import { QuickForm } from "@/components/quick-form";
import { StatusBadge } from "@/components/status-badge";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardBody, CardHeader } from "@/components/ui/card";
import { Select } from "@/components/ui/input";
import { Sheet } from "@/components/ui/sheet";
import { Table, Td, Th, Tr } from "@/components/ui/table";
import { Tabs } from "@/components/ui/tabs";
import { useToast } from "@/components/ui/toast";
import { api, query } from "@/lib/api";
import { dateTime, day, label, money } from "@/lib/format";
import type { Candidate, CandidateDetail, Employee, Job } from "@/lib/types";
import { useAction, useApi, useLinked, useLiveWhile } from "@/lib/use-api";

const STATUSES = ["received", "processing", "pending_review", "info_requested", "manual_review", "slots_offered", "interview_scheduled", "hire_pending", "hired", "rejected", "withdrawn"];
type Tab = "candidates" | "jobs" | "apply" | "onboarding";

export default function RecruitmentPage() {
  const toast = useToast();
  const [tab, setTab] = React.useState<Tab>("candidates");
  const [jobId, setJobId] = React.useState("");
  const [status, setStatus] = React.useState("");
  const [open, setOpen] = React.useState<string | null>(null);
  const [applied, setApplied] = React.useState<{ candidate_id: string; duplicate: boolean; status: string } | null>(null);

  const jobs = useApi<Job[]>("/api/recruitment/jobs");
  const candidates = useApi<Candidate[]>(`/api/recruitment/candidates${query({ job_id: jobId, status })}`);
  const employees = useApi<Employee[]>(tab === "onboarding" ? "/api/recruitment/employees" : null);
  const detail = useApi<CandidateDetail>(open ? `/api/recruitment/candidates/${open}` : null);
  // A new application is read by the worker for a few seconds: keep the list and the open record current meanwhile.
  useLiveWhile(candidates, (candidates.data ?? []).some((c) => c.status === "received" || c.status === "processing"));
  useLiveWhile(detail, detail.data?.status === "received" || detail.data?.status === "processing");
  useLinked("candidate", setOpen);
  useLinked("employee", React.useCallback(() => setTab("onboarding"), []));
  const action = useAction();

  const jobTitle = (id: string) => jobs.data?.find((j) => j.id === id)?.title ?? id;

  function refreshAll() {
    jobs.refresh();
    candidates.refresh();
    employees.refresh();
  }

  async function requestHire(id: string) {
    await action.run(
      "hire",
      async () => {
        const out = await api<{ approval_id: string }>(`/api/recruitment/candidates/${id}/request-hire`, { method: "POST" });
        toast.ok("Hire requested", `Approval ${out.approval_id} is waiting for the hiring manager.`);
      },
      (e) => toast.error("Hire not requested", e.status === 403 ? "Only a recruiter may request a hire." : e.message),
    );
    detail.refresh();
    candidates.refresh();
  }

  async function taskDone(id: string) {
    await action.run(
      id,
      () => api(`/api/recruitment/onboarding-tasks/${id}/done`, { method: "POST" }),
      (e) => toast.error("Task not updated", e.message),
    );
    employees.refresh();
  }

  const c = detail.data;
  return (
    <>
      <PageHeader title="Recruitment" description="Applications are extracted and reviewed against the job; a recruiter decides every next step.">
        <RefreshButton onClick={refreshAll} loading={jobs.loading || candidates.loading || employees.loading} />
      </PageHeader>

      <Tabs
        className="mb-4"
        value={tab}
        onChange={setTab}
        tabs={[
          { id: "candidates", label: "Candidates", count: candidates.data?.length },
          { id: "jobs", label: "Jobs", count: jobs.data?.length },
          { id: "apply", label: "Submit application" },
          { id: "onboarding", label: "Onboarding" },
        ]}
      />

      {tab === "candidates" ? (
        <Card>
          <div className="flex items-center gap-2 border-b border-line px-4 py-2">
            <Select className="w-72" value={jobId} onChange={(e) => setJobId(e.target.value)} aria-label="Job">
              <option value="">All jobs</option>
              {(jobs.data ?? []).map((j) => (
                <option key={j.id} value={j.id}>
                  {j.title}
                </option>
              ))}
            </Select>
            <Select className="w-52" value={status} onChange={(e) => setStatus(e.target.value)} aria-label="Status">
              <option value="">All statuses</option>
              {STATUSES.map((s) => (
                <option key={s} value={s}>
                  {label(s)}
                </option>
              ))}
            </Select>
          </div>
          <Loaded q={candidates} empty={jobId || status ? "No candidate matches these filters." : "No applications yet. Use “Submit application” to add one."}>
            {(rows) => (
              <Table>
                <thead>
                  <tr>
                    <Th>Candidate</Th>
                    <Th>Job</Th>
                    <Th>Status</Th>
                    <Th>Source</Th>
                    <Th>Received</Th>
                    <Th>Processed</Th>
                  </tr>
                </thead>
                <tbody>
                  {rows.map((r) => (
                    <Tr key={r.id} onClick={() => setOpen(r.id)}>
                      <Td>
                        <p className="font-medium">{r.name ?? "Name not found"}</p>
                        <p className="text-xs text-muted">{r.email ?? "No email on the résumé"}</p>
                      </Td>
                      <Td>{jobTitle(r.job_id)}</Td>
                      <Td>
                        <StatusBadge status={r.status} />
                      </Td>
                      <Td>
                        <Badge tone="grey">{r.source}</Badge>
                      </Td>
                      <Td className="num whitespace-nowrap text-muted">{dateTime(r.created_at)}</Td>
                      <Td className="num whitespace-nowrap text-muted">{dateTime(r.processed_at)}</Td>
                    </Tr>
                  ))}
                </tbody>
              </Table>
            )}
          </Loaded>
        </Card>
      ) : null}

      {tab === "jobs" ? (
        <div className="grid grid-cols-3 gap-4">
          <Card className="col-span-2 self-start">
            <CardHeader title="Jobs" />
            <Loaded q={jobs} empty="No jobs yet. Create the first one with the form.">
              {(rows) => (
                <Table>
                  <thead>
                    <tr>
                      <Th>Title</Th>
                      <Th>Required skills</Th>
                      <Th right>Min. years</Th>
                      <Th right>Salary range</Th>
                      <Th>Location</Th>
                      <Th>Status</Th>
                    </tr>
                  </thead>
                  <tbody>
                    {rows.map((j) => (
                      <Tr key={j.id}>
                        <Td>
                          <p className="font-medium">{j.title}</p>
                          <p className="text-xs text-muted">
                            {label(j.employment_type)} · {j.interview_stages.join(" → ") || "No interview stages"}
                          </p>
                        </Td>
                        <Td>
                          <Chips items={j.required_skills} />
                        </Td>
                        <Td right>{j.min_experience_years}</Td>
                        <Td right>{j.salary_min === null && j.salary_max === null ? "—" : `${money(j.salary_min, j.currency)} – ${money(j.salary_max)}`}</Td>
                        <Td>
                          <p>{j.location}</p>
                          <p className="text-xs text-muted">{j.timezone}</p>
                        </Td>
                        <Td>
                          <StatusBadge status={j.status} />
                        </Td>
                      </Tr>
                    ))}
                  </tbody>
                </Table>
              )}
            </Loaded>
          </Card>
          <Card className="self-start">
            <CardHeader title="New job" description="Recruiters only" />
            <CardBody>
              <QuickForm
                submit="Create job"
                fields={[
                  { name: "title", label: "Title", required: true, wide: true },
                  { name: "description", label: "Description", type: "textarea", required: true, hint: "Indexed so the review can quote the role's requirements." },
                  { name: "required_skills", label: "Required skills", type: "list", wide: true, placeholder: "Python, FastAPI, Docker", hint: "Comma-separated" },
                  { name: "min_experience_years", label: "Min. experience (years)", type: "integer" },
                  { name: "employment_type", label: "Employment type", type: "select", initial: "full_time", options: ["full_time", "part_time", "contract", "internship"].map((v) => ({ value: v, label: label(v) })) },
                  { name: "salary_min", label: "Salary min", type: "decimal" },
                  { name: "salary_max", label: "Salary max", type: "decimal" },
                  { name: "currency", label: "Currency", placeholder: "USD" },
                  { name: "location", label: "Location", placeholder: "Remote" },
                  { name: "timezone", label: "Time zone", placeholder: "Asia/Karachi", wide: true },
                  { name: "interview_stages", label: "Interview stages", type: "list", wide: true, placeholder: "Technical interview, Hiring manager conversation", hint: "Comma-separated" },
                  { name: "required_documents", label: "Onboarding documents", type: "list", wide: true, placeholder: "Government ID, Signed NDA", hint: "Comma-separated" },
                ]}
                onSubmit={async (v) => {
                  const job = await api<Job>("/api/recruitment/jobs", { body: v });
                  toast.ok("Job created", job.title);
                  jobs.refresh();
                }}
              />
            </CardBody>
          </Card>
        </div>
      ) : null}

      {tab === "apply" ? (
        <div className="grid grid-cols-2 gap-4">
          <Card className="self-start">
            <CardHeader title="Submit an application" description="The public form candidates use: no sign-in is needed for this request" />
            <CardBody>
              <QuickForm
                submit="Submit application"
                fields={[
                  { name: "job_id", label: "Job", type: "select", required: true, wide: true, options: (jobs.data ?? []).map((j) => ({ value: j.id, label: j.title })) },
                  { name: "name", label: "Name", hint: "Optional: read from the résumé when empty" },
                  { name: "email", label: "Email", type: "email", hint: "Optional: read from the résumé when empty" },
                  { name: "file", label: "Résumé", type: "file", required: true, wide: true, accept: ".pdf,.docx,.txt", hint: "PDF, DOCX or text, 10 MB at most" },
                ]}
                onSubmit={async (v) => {
                  const form = new FormData();
                  form.set("job_id", String(v.job_id));
                  if (v.name) form.set("name", String(v.name));
                  if (v.email) form.set("email", String(v.email));
                  form.set("file", v.file as File);
                  const out = await api<{ candidate_id: string; duplicate: boolean; status: string }>("/api/recruitment/applications", { form, anonymous: true });
                  setApplied(out);
                  candidates.refresh();
                }}
              />
            </CardBody>
          </Card>
          <div className="space-y-3">
            {applied ? (
              <Notice tone={applied.duplicate ? "warn" : "info"}>
                <p className="font-medium">{applied.duplicate ? "This application was already on file." : "Application received."}</p>
                <p className="mt-0.5 text-xs">
                  Candidate <span className="font-mono">{applied.candidate_id}</span> · status {label(applied.status).toLowerCase()}
                </p>
                <Button size="sm" className="mt-2" onClick={() => { setTab("candidates"); setOpen(applied.candidate_id); }}>
                  Open candidate
                </Button>
              </Notice>
            ) : (
              <Notice>After a résumé arrives it is stored, its fields are extracted, and a review is prepared for a recruiter under Approvals.</Notice>
            )}
          </div>
        </div>
      ) : null}

      {tab === "onboarding" ? (
        <Loaded q={employees} empty="No employees yet. A hired candidate appears here with their onboarding tasks.">
          {(list) => (
            <div className="grid grid-cols-2 gap-4">
              {list.map((e) => {
                const tasks = e.tasks ?? [];
                const done = tasks.filter((t) => t.status === "done").length;
                return (
                  <Card key={e.id} className="self-start">
                    <CardHeader
                      title={e.name}
                      description={`${e.title || "No title"} · ${e.email}`}
                      actions={
                        <>
                          {tasks.length > 0 ? (
                            <span className="num text-xs text-muted">
                              {done}/{tasks.length} done
                            </span>
                          ) : null}
                          <StatusBadge status={e.status} />
                        </>
                      }
                    />
                    {tasks.length === 0 ? (
                      <p className="px-4 py-3 text-[14px] text-muted">No onboarding tasks. Start date {day(e.start_date)}.</p>
                    ) : (
                      <ul>
                        {tasks.map((t) => (
                          <li key={t.id} className="flex items-center gap-3 border-b border-line px-4 py-2 last:border-b-0">
                            <span className="min-w-0 flex-1 truncate text-[14px]">{t.title}</span>
                            <Badge tone="grey">{t.kind}</Badge>
                            <StatusBadge status={t.status} />
                            {t.status !== "done" ? (
                              <Button size="sm" busy={action.busy === t.id} onClick={() => taskDone(t.id)}>
                                <Check /> Mark done
                              </Button>
                            ) : (
                              <span className="w-[92px]" />
                            )}
                          </li>
                        ))}
                      </ul>
                    )}
                  </Card>
                );
              })}
            </div>
          )}
        </Loaded>
      ) : null}

      <Sheet
        open={open !== null}
        onClose={() => setOpen(null)}
        wide
        title={c ? (c.name ?? "Name not found") : "Candidate"}
        subtitle={
          c ? (
            <>
              <StatusBadge status={c.status} />
              <span>{c.job?.title ?? c.job_id}</span>
              <span className="font-mono">{c.id}</span>
            </>
          ) : undefined
        }
        actions={
          <>
            <RefreshButton onClick={detail.refresh} loading={detail.loading} />
            {c?.status === "interview_scheduled" ? (
              <Button size="sm" variant="primary" busy={action.busy === "hire"} onClick={() => requestHire(c.id)}>
                <UserCheck /> Request hire
              </Button>
            ) : null}
          </>
        }
      >
        <Loaded q={detail}>
          {(x) => (
            <>
              <Section title="Contact">
                <KeyValue data={{ email: x.email, phone: x.phone, time_zone: x.timezone, source: x.source, received: dateTime(x.created_at), processed: dateTime(x.processed_at) }} />
              </Section>
              <Section title="Evidence review" aside={<span className="text-xs text-muted">Prepared by the AI; a recruiter decides</span>}>
                <ReviewEvidence review={x.review} />
              </Section>
              <Section title="Extracted résumé fields">
                <ExtractedResume extracted={x.extracted} />
              </Section>
              <Section title={`Offered slots (${x.offered_slots.length})`}>
                {x.offered_slots.length === 0 ? (
                  <p className="text-[14px] text-muted">No interview slots have been offered.</p>
                ) : (
                  <ul className="num flex flex-wrap gap-2 text-[14px]">
                    {x.offered_slots.map((s) => (
                      <li key={s} className="rounded border border-line px-2 py-1">
                        {dateTime(s)}
                      </li>
                    ))}
                  </ul>
                )}
              </Section>
              <Section title={`Interviews (${x.interviews.length})`}>
                {x.interviews.length === 0 ? (
                  <p className="text-[14px] text-muted">No interview is scheduled.</p>
                ) : (
                  <ul className="space-y-2">
                    {x.interviews.map((i) => (
                      <li key={i.id} className="flex flex-wrap items-center gap-3 rounded-md border border-line px-3 py-2 text-[14px]">
                        <span className="font-medium">{i.stage}</span>
                        <span className="num text-ink-2">
                          {dateTime(i.starts_at)} – {dateTime(i.ends_at).slice(-5)}
                        </span>
                        <StatusBadge status={i.status} />
                        {i.meeting_link ? (
                          <a href={i.meeting_link} target="_blank" rel="noreferrer" className="ml-auto break-all text-accent hover:underline">
                            Meeting link
                          </a>
                        ) : null}
                      </li>
                    ))}
                  </ul>
                )}
              </Section>
              <Section title={`Conversation (${x.conversation.length})`}>
                <ConversationTimeline items={x.conversation} />
              </Section>
            </>
          )}
        </Loaded>
      </Sheet>
    </>
  );
}
