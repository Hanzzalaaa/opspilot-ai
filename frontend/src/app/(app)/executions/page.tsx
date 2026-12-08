"use client";

import * as React from "react";
import { RotateCcw } from "lucide-react";
import { Loaded, Notice, PageHeader, RefreshButton } from "@/components/data-state";
import { InlineJson, KeyValue, Section } from "@/components/key-value";
import { StatusBadge } from "@/components/status-badge";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { Select } from "@/components/ui/input";
import { Sheet } from "@/components/ui/sheet";
import { Table, Td, Th, Tr } from "@/components/ui/table";
import { Tabs } from "@/components/ui/tabs";
import { useToast } from "@/components/ui/toast";
import { api, query } from "@/lib/api";
import { dateTime, dateTimeSeconds, duration, label, usd } from "@/lib/format";
import type { DeadLetter, Execution, ExecutionDetail } from "@/lib/types";
import { useAction, useApi } from "@/lib/use-api";

const MODULES = ["recruitment", "sales", "finance"];
const STATUSES = ["running", "waiting", "succeeded", "failed"];

export default function ExecutionsPage() {
  const toast = useToast();
  const [tab, setTab] = React.useState<"runs" | "dead">("runs");
  const [module, setModule] = React.useState("");
  const [status, setStatus] = React.useState("");
  const [open, setOpen] = React.useState<string | null>(null);
  const runs = useApi<Execution[]>(`/api/executions${query({ module, status })}`);
  const dead = useApi<DeadLetter[]>("/api/dead-letters");
  const detail = useApi<ExecutionDetail>(open ? `/api/executions/${open}` : null);
  const action = useAction();

  async function retry(id: string) {
    await action.run(
      id,
      async () => {
        await api(`/api/executions/${id}/retry`, { method: "POST" });
        toast.ok("Retry started", id);
      },
      (e) => toast.error("Retry refused", e.message),
    );
    runs.refresh();
    dead.refresh();
    detail.refresh();
  }

  const d = detail.data;
  return (
    <>
      <PageHeader title="Workflow Executions" description="Every run of every workflow, its steps and what it cost. The latest 200.">
        <RefreshButton onClick={() => { runs.refresh(); dead.refresh(); }} loading={runs.loading || dead.loading} />
      </PageHeader>

      <Tabs
        className="mb-4"
        value={tab}
        onChange={setTab}
        tabs={[
          { id: "runs", label: "Executions", count: runs.data?.length },
          { id: "dead", label: "Dead letters", count: dead.data?.length },
        ]}
      />

      {tab === "runs" ? (
        <Card>
          <div className="flex items-center gap-2 border-b border-line px-4 py-2">
            <Select className="w-44" value={module} onChange={(e) => setModule(e.target.value)} aria-label="Module">
              <option value="">All modules</option>
              {MODULES.map((m) => (
                <option key={m} value={m}>
                  {label(m)}
                </option>
              ))}
            </Select>
            <Select className="w-44" value={status} onChange={(e) => setStatus(e.target.value)} aria-label="Status">
              <option value="">All statuses</option>
              {STATUSES.map((s) => (
                <option key={s} value={s}>
                  {label(s)}
                </option>
              ))}
            </Select>
          </div>
          <Loaded q={runs} empty={module || status ? "No execution matches these filters." : "No workflow has run yet."}>
            {(rows) => (
              <Table>
                <thead>
                  <tr>
                    <Th>Workflow</Th>
                    <Th>Module</Th>
                    <Th>Entity</Th>
                    <Th>Status</Th>
                    <Th right>Attempts</Th>
                    <Th right>Cost</Th>
                    <Th>Started</Th>
                    <Th right>Duration</Th>
                    <Th />
                  </tr>
                </thead>
                <tbody>
                  {rows.map((e) => (
                    <Tr key={e.id} onClick={() => setOpen(e.id)}>
                      <Td className="font-mono text-xs font-medium">{e.workflow_key}</Td>
                      <Td>
                        <Badge tone="grey">{e.module}</Badge>
                      </Td>
                      <Td className="whitespace-nowrap">
                        {e.entity_type ?? "—"} <span className="font-mono text-xs text-muted">{e.entity_id}</span>
                      </Td>
                      <Td>
                        <StatusBadge status={e.status} />
                      </Td>
                      <Td right>{e.attempts}</Td>
                      <Td right>{usd(e.cost_usd)}</Td>
                      <Td className="num whitespace-nowrap text-muted">{dateTimeSeconds(e.started_at)}</Td>
                      <Td right>{duration(e.started_at, e.finished_at)}</Td>
                      <Td right>
                        {e.status === "failed" ? (
                          <Button size="sm" busy={action.busy === e.id} onClick={(ev) => { ev.stopPropagation(); retry(e.id); }}>
                            <RotateCcw /> Retry
                          </Button>
                        ) : null}
                      </Td>
                    </Tr>
                  ))}
                </tbody>
              </Table>
            )}
          </Loaded>
        </Card>
      ) : (
        <Card>
          <Loaded q={dead} empty="No open dead letters: nothing is waiting for a manual retry.">
            {(rows) => (
              <Table>
                <thead>
                  <tr>
                    <Th>Workflow</Th>
                    <Th>Error</Th>
                    <Th>Payload</Th>
                    <Th>Status</Th>
                    <Th>Created</Th>
                    <Th />
                  </tr>
                </thead>
                <tbody>
                  {rows.map((x) => (
                    <Tr key={x.id}>
                      <Td className="font-mono text-xs font-medium">{x.workflow_key}</Td>
                      <Td className="max-w-md break-words text-red-700">{x.error}</Td>
                      <Td className="max-w-sm">
                        <InlineJson data={x.payload} />
                      </Td>
                      <Td>
                        <StatusBadge status={x.status} />
                      </Td>
                      <Td className="num whitespace-nowrap text-muted">{dateTime(x.created_at)}</Td>
                      <Td right className="whitespace-nowrap">
                        <Button size="sm" variant="ghost" onClick={() => setOpen(x.execution_id)}>
                          Open run
                        </Button>{" "}
                        <Button size="sm" busy={action.busy === x.execution_id} onClick={() => retry(x.execution_id)}>
                          <RotateCcw /> Retry
                        </Button>
                      </Td>
                    </Tr>
                  ))}
                </tbody>
              </Table>
            )}
          </Loaded>
        </Card>
      )}

      <Sheet
        open={open !== null}
        onClose={() => setOpen(null)}
        wide
        title={d ? d.workflow_key : "Execution"}
        subtitle={
          d ? (
            <>
              <StatusBadge status={d.status} />
              <span className="font-mono">{d.id}</span>
            </>
          ) : undefined
        }
        actions={
          <>
            <RefreshButton onClick={detail.refresh} loading={detail.loading} />
            {d?.status === "failed" ? (
              <Button size="sm" variant="primary" busy={action.busy === d.id} onClick={() => retry(d.id)}>
                <RotateCcw /> Retry
              </Button>
            ) : null}
          </>
        }
      >
        <Loaded q={detail}>
          {(x) => (
            <>
              {x.error ? (
                <Notice tone="error">
                  <p className="font-medium">Error</p>
                  <p className="mt-0.5 whitespace-pre-wrap break-words font-mono text-xs">{x.error}</p>
                </Notice>
              ) : null}
              <Section title="Run">
                <KeyValue
                  data={{
                    module: x.module,
                    entity: x.entity_type ? `${x.entity_type} ${x.entity_id ?? ""}` : null,
                    attempts: x.attempts,
                    cost: usd(x.cost_usd),
                    started: dateTimeSeconds(x.started_at),
                    finished: dateTimeSeconds(x.finished_at),
                    duration: duration(x.started_at, x.finished_at),
                    idempotency_key: (x as ExecutionDetail & { idempotency_key?: string | null }).idempotency_key ?? null,
                  }}
                />
              </Section>
              <Section title={`Event timeline (${x.events.length})`}>
                {x.events.length === 0 ? (
                  <p className="text-[14px] text-muted">No steps recorded.</p>
                ) : (
                  <ol className="relative space-y-3 before:absolute before:inset-y-1 before:left-[5px] before:w-px before:bg-line">
                    {x.events.map((ev, i) => (
                      <li key={ev.id} className="relative pl-6">
                        <span
                          className={
                            "absolute left-0 top-1 size-[11px] rounded-full border-2 border-surface " +
                            (ev.status === "ok" ? "bg-emerald-500" : ev.status === "retry" ? "bg-amber-500" : "bg-red-500")
                          }
                          aria-hidden
                        />
                        <div className="flex flex-wrap items-baseline gap-2">
                          <span className="num text-xs text-muted">{i + 1}.</span>
                          <span className="font-mono text-xs font-medium">{ev.step}</span>
                          {ev.status !== "ok" ? <StatusBadge status={ev.status} /> : null}
                          <span className="num ml-auto text-xs text-muted">{dateTimeSeconds(ev.at)}</span>
                        </div>
                        <div className="mt-0.5">
                          <InlineJson data={ev.detail} />
                        </div>
                      </li>
                    ))}
                  </ol>
                )}
              </Section>
              <Section title={`LLM usage (${x.llm_usage.length})`}>
                {x.llm_usage.length === 0 ? (
                  <p className="text-[14px] text-muted">This run did not call a model.</p>
                ) : (
                  <div className="-m-4">
                    <Table>
                      <thead>
                        <tr>
                          <Th>Purpose</Th>
                          <Th>Model</Th>
                          <Th right>Input tokens</Th>
                          <Th right>Output tokens</Th>
                          <Th right>Cost</Th>
                          <Th>At</Th>
                        </tr>
                      </thead>
                      <tbody>
                        {x.llm_usage.map((u) => (
                          <Tr key={u.id}>
                            <Td>{label(u.purpose)}</Td>
                            <Td className="font-mono text-xs">{u.model}</Td>
                            <Td right>{u.input_tokens}</Td>
                            <Td right>{u.output_tokens}</Td>
                            <Td right>{usd(u.cost_usd)}</Td>
                            <Td className="num whitespace-nowrap text-muted">{dateTimeSeconds(u.at)}</Td>
                          </Tr>
                        ))}
                      </tbody>
                    </Table>
                  </div>
                )}
              </Section>
              <Section title="Input">
                <KeyValue data={x.input} />
              </Section>
              <Section title="Result">
                <KeyValue data={x.result} />
              </Section>
            </>
          )}
        </Loaded>
      </Sheet>
    </>
  );
}
