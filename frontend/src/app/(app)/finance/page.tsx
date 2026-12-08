"use client";

import * as React from "react";
import { Download, Sheet as SheetIcon } from "lucide-react";
import { IssueList, TrailList } from "@/components/domain";
import { Empty, Loaded, Notice, PageHeader, RefreshButton } from "@/components/data-state";
import { KeyValue, Section, Value } from "@/components/key-value";
import { QuickForm } from "@/components/quick-form";
import { Flag, StatusBadge } from "@/components/status-badge";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardBody, CardHeader } from "@/components/ui/card";
import { Field, Input, Select } from "@/components/ui/input";
import { Sheet } from "@/components/ui/sheet";
import { Table, Td, Th, Tr } from "@/components/ui/table";
import { Tabs } from "@/components/ui/tabs";
import { useToast } from "@/components/ui/toast";
import { api, download, query } from "@/lib/api";
import { dateTime, day, isMoneyKey, label, money } from "@/lib/format";
import type { Commission, CommissionRule, Deal, Employee, Expense, Invoice, InvoiceDetail, Json, PayrollRun, Timesheet, Vendor } from "@/lib/types";
import { useAction, useApi, type Query } from "@/lib/use-api";

type Tab = "invoices" | "payroll" | "commissions" | "time" | "employees" | "vendors" | "reports";
type Names = (id: string) => string;

const PERIOD = "\\d{4}-(0[1-9]|1[0-2])";

function PeriodForm({ submit, busy, onSubmit }: { submit: string; busy: boolean; onSubmit: (period: string) => void }) {
  const [period, setPeriod] = React.useState("");
  return (
    <form
      className="flex items-end gap-2"
      onSubmit={(e) => {
        e.preventDefault();
        onSubmit(period);
      }}
    >
      <Field label="Period">
        <Input type="month" required pattern={PERIOD} placeholder="YYYY-MM" className="num w-40" value={period} onChange={(e) => setPeriod(e.target.value)} />
      </Field>
      <Button type="submit" variant="primary" busy={busy}>
        {submit}
      </Button>
    </form>
  );
}

// ---------------------------------------------------------------- invoices

function Invoices() {
  const toast = useToast();
  const list = useApi<Invoice[]>("/api/finance/invoices");
  const [open, setOpen] = React.useState<string | null>(null);
  const detail = useApi<InvoiceDetail>(open ? `/api/finance/invoices/${open}` : null);
  const inv = detail.data;

  return (
    <div className="space-y-4">
      <Card>
        <CardHeader title="Upload an invoice" description="PDF, image or text, 15 MB at most. It is extracted, validated and sent for approval." />
        <CardBody>
          <QuickForm
            columns={1}
            className="max-w-xl"
            submit="Upload invoice"
            fields={[{ name: "file", label: "Invoice file", type: "file", required: true, accept: ".pdf,.png,.jpg,.jpeg,.txt,.docx" }]}
            onSubmit={async (v) => {
              const form = new FormData();
              form.set("file", v.file as File);
              const out = await api<Json>("/api/finance/invoices", { form });
              toast.ok(out.duplicate ? "Duplicate invoice: already on file" : "Invoice received", typeof out.invoice_id === "string" ? out.invoice_id : undefined);
              list.refresh();
            }}
          />
        </CardBody>
      </Card>

      <Card>
        <CardHeader title="Invoices" actions={<RefreshButton onClick={list.refresh} loading={list.loading} />} />
        <Loaded q={list} empty="No invoices yet.">
          {(rows) => (
            <Table>
              <thead>
                <tr>
                  <Th>Invoice</Th>
                  <Th>Vendor</Th>
                  <Th>Invoice date</Th>
                  <Th>Due</Th>
                  <Th right>Total</Th>
                  <Th>Validation</Th>
                  <Th>Approval</Th>
                  <Th>Issues</Th>
                </tr>
              </thead>
              <tbody>
                {rows.map((i) => (
                  <Tr key={i.id} onClick={() => setOpen(i.id)}>
                    <Td className="font-medium">
                      {i.invoice_number ?? "No number"}
                      {i.duplicate_of ? <Badge tone="red" className="ml-2">Duplicate</Badge> : null}
                    </Td>
                    <Td>{i.vendor_name ?? "—"}</Td>
                    <Td className="num whitespace-nowrap">{day(i.invoice_date)}</Td>
                    <Td className="num whitespace-nowrap">{day(i.due_date)}</Td>
                    <Td right className="font-medium">{money(i.total, i.currency)}</Td>
                    <Td>
                      <StatusBadge status={i.validation_status} />
                    </Td>
                    <Td>
                      <StatusBadge status={i.approval_status} />
                    </Td>
                    <Td className="text-xs text-muted">{i.issues.length === 0 ? "None" : i.issues.map((x) => x.rule).join(", ")}</Td>
                  </Tr>
                ))}
              </tbody>
            </Table>
          )}
        </Loaded>
      </Card>

      <Sheet
        open={open !== null}
        onClose={() => setOpen(null)}
        wide
        title={inv ? `Invoice ${inv.invoice_number ?? "without a number"}` : "Invoice"}
        subtitle={
          inv ? (
            <>
              <StatusBadge status={inv.validation_status} text={`Validation ${inv.validation_status}`} />
              <StatusBadge status={inv.approval_status} text={`Approval ${inv.approval_status}`} />
              <span className="font-mono">{inv.id}</span>
            </>
          ) : undefined
        }
        actions={<RefreshButton onClick={detail.refresh} loading={detail.loading} />}
      >
        <Loaded q={detail}>
          {(x) => (
            <>
              <div className="grid grid-cols-3 gap-2">
                {(["subtotal", "tax", "total"] as const).map((k) => (
                  <div key={k} className="rounded-lg border border-line bg-surface px-3 py-2">
                    <p className="text-xs text-muted">{label(k)}</p>
                    <p className={"num mt-0.5 font-semibold " + (k === "total" ? "text-base" : "text-[13px]")}>{money(x[k], x.currency)}</p>
                  </div>
                ))}
              </div>
              {x.explanation ? (
                <Section title="Explanation">
                  <p className="text-[13px]">{x.explanation}</p>
                </Section>
              ) : null}
              <Section title={`Validation issues (${x.issues.length})`}>
                <IssueList issues={x.issues} />
              </Section>
              <Section title="Record">
                <KeyValue
                  data={{ vendor: x.vendor_name, invoice_date: x.invoice_date, due_date: x.due_date, currency: x.currency, duplicate_of: x.duplicate_of, approver: x.approver_id, approved_at: x.approved_at ? dateTime(x.approved_at) : null, received: dateTime(x.created_at) }}
                />
              </Section>
              <Section title="Extracted values" aside={<span className="text-xs text-muted">Exactly what the model returned</span>}>
                <KeyValue data={Object.fromEntries(Object.entries(x.extracted ?? {}).filter(([k]) => k !== "line_items"))} />
              </Section>
              <Section title={`Line items (${x.line_items.length})`}>
                {x.line_items.length === 0 ? <p className="text-[13px] text-muted">No line items were extracted.</p> : <div className="-m-4"><RowsTable rows={x.line_items} /></div>}
              </Section>
              <Section title="Audit trail">
                <TrailList items={x.audit_trail} />
              </Section>
            </>
          )}
        </Loaded>
      </Sheet>
    </div>
  );
}

// ---------------------------------------------------------------- payroll

function Payroll({ names }: { names: Names }) {
  const toast = useToast();
  const runs = useApi<PayrollRun[]>("/api/finance/payroll/runs");
  const action = useAction();
  const [refused, setRefused] = React.useState<Record<string, string>>({});
  const [sheets, setSheets] = React.useState<Record<string, { rows: number; url: string }>>({});

  async function run(period: string) {
    await action.run(
      "run",
      async () => {
        const out = await api<PayrollRun>("/api/finance/payroll/runs", { body: { period } });
        toast.ok(`Payroll ${out.period} calculated`, `Status: ${label(out.status).toLowerCase()}`);
      },
      (e) => toast.error("Payroll not run", e.message),
    );
    runs.refresh();
  }

  async function exportRun(r: PayrollRun, target: "csv" | "sheets") {
    setRefused((old) => ({ ...old, [r.id]: "" }));
    await action.run(
      `${target}:${r.id}`,
      async () => {
        if (target === "csv") await download(`/api/finance/exports/payroll.csv${query({ period: r.period })}`, `payroll-${r.period}.csv`);
        else {
          const out = await api<{ rows: number; url: string }>(`/api/finance/exports/payroll/sheets${query({ period: r.period })}`, { method: "POST" });
          setSheets((old) => ({ ...old, [r.id]: out }));
        }
      },
      // 409: the run is not approved, so nothing may leave the system.
      (e) => setRefused((old) => ({ ...old, [r.id]: e.message })),
    );
    runs.refresh();
  }

  return (
    <div className="space-y-4">
      <Card>
        <CardHeader title="Run payroll" description="Calculates every active employee from contract, approved timesheet, commissions and expenses, then asks for approval" actions={<RefreshButton onClick={runs.refresh} loading={runs.loading} />} />
        <CardBody>
          <PeriodForm submit="Run payroll" busy={action.busy === "run"} onSubmit={run} />
        </CardBody>
      </Card>

      <Loaded q={runs} empty="No payroll run yet.">
        {(list) => (
          <>
            {list.map((r) => (
              <Card key={r.id}>
                <CardHeader
                  title={
                    <span className="flex items-center gap-2">
                      <span className="num">Payroll {r.period}</span>
                      <StatusBadge status={r.status} />
                    </span>
                  }
                  description={`Created ${dateTime(r.created_at)}${r.approved_at ? ` · approved ${dateTime(r.approved_at)}` : ""}${r.exported_at ? ` · exported ${dateTime(r.exported_at)}` : ""}`}
                  actions={
                    <>
                      <span className="num mr-2 text-[13px] font-semibold">Total {money(r.total, r.items[0]?.currency)}</span>
                      <Button size="sm" busy={action.busy === `csv:${r.id}`} onClick={() => exportRun(r, "csv")}>
                        <Download /> Export CSV
                      </Button>
                      <Button size="sm" busy={action.busy === `sheets:${r.id}`} onClick={() => exportRun(r, "sheets")}>
                        <SheetIcon /> Export to Sheets
                      </Button>
                    </>
                  }
                />
                {refused[r.id] ? (
                  <Notice tone="warn" className="m-4">
                    Export refused: {refused[r.id]}
                  </Notice>
                ) : null}
                {sheets[r.id] ? (
                  <Notice className="m-4">
                    {sheets[r.id].rows} row{sheets[r.id].rows === 1 ? "" : "s"} written to Sheets: <Value value={sheets[r.id].url} />
                  </Notice>
                ) : null}
                {r.items.length === 0 ? (
                  <Empty>This run has no items.</Empty>
                ) : (
                  <Table>
                    <thead>
                      <tr>
                        <Th>Employee</Th>
                        <Th right>Base</Th>
                        <Th right>Commission</Th>
                        <Th right>Overtime</Th>
                        <Th right>Reimbursements</Th>
                        <Th right>Deductions</Th>
                        <Th right>Net payable</Th>
                        <Th>Status</Th>
                        <Th>Notes</Th>
                      </tr>
                    </thead>
                    <tbody>
                      {r.items.map((i) => (
                        <Tr key={i.id}>
                          <Td>
                            <p className="font-medium">{names(i.employee_id)}</p>
                            <p className="text-xs text-muted">Contract v{i.contract_version}</p>
                          </Td>
                          <Td right>{money(i.base_salary)}</Td>
                          <Td right>{money(i.commission)}</Td>
                          <Td right>{money(i.overtime)}</Td>
                          <Td right>{money(i.reimbursements)}</Td>
                          <Td right>{money(i.deductions)}</Td>
                          <Td right className="font-semibold">{money(i.net_payable, i.currency)}</Td>
                          <Td>
                            <StatusBadge status={i.status} />
                          </Td>
                          <Td className="max-w-xs text-xs text-ink-2">{i.notes.length === 0 ? <span className="text-muted">—</span> : i.notes.map((n, k) => <p key={k}>{n}</p>)}</Td>
                        </Tr>
                      ))}
                    </tbody>
                  </Table>
                )}
              </Card>
            ))}
          </>
        )}
      </Loaded>
    </div>
  );
}

// ---------------------------------------------------------------- commissions

function Commissions({ names }: { names: Names }) {
  const toast = useToast();
  const commissions = useApi<Commission[]>("/api/finance/commissions");
  const deals = useApi<Deal[]>("/api/finance/deals");
  const rules = useApi<CommissionRule[]>("/api/finance/commission-rules");
  const action = useAction();
  const all = [commissions, deals, rules];

  async function calculate(period: string) {
    await action.run(
      "calc",
      async () => {
        const out = await api<{ period: string; commissions: string[] }>("/api/finance/commissions/calculate", { body: { period } });
        toast.ok(`Commissions for ${out.period}`, `${out.commissions?.length ?? 0} calculated; each waits for approval.`);
      },
      (e) => toast.error("Commissions not calculated", e.message),
    );
    commissions.refresh();
  }

  async function approve(id: string) {
    await action.run(
      id,
      async () => {
        await api(`/api/finance/deals/${id}/approve`, { method: "POST" });
        toast.ok("Deal approved for commission");
      },
      (e) => toast.error("Deal not approved", e.message),
    );
    deals.refresh();
  }

  return (
    <div className="space-y-4">
      <Card>
        <CardHeader title="Calculate commissions" description="From approved, closed-won deals in the period, by each employee's rule version" actions={<RefreshButton onClick={() => all.forEach((q) => q.refresh())} loading={all.some((q) => q.loading)} />} />
        <CardBody>
          <PeriodForm submit="Calculate" busy={action.busy === "calc"} onSubmit={calculate} />
        </CardBody>
      </Card>

      <Card>
        <CardHeader title="Commissions" />
        <Loaded q={commissions} empty="No commissions calculated yet.">
          {(rows) => (
            <Table>
              <thead>
                <tr>
                  <Th>Period</Th>
                  <Th>Employee</Th>
                  <Th>Kind</Th>
                  <Th>Rule</Th>
                  <Th right>Deals total</Th>
                  <Th right>Commission</Th>
                  <Th>Status</Th>
                  <Th>Calculated</Th>
                </tr>
              </thead>
              <tbody>
                {rows.map((c) => (
                  <Tr key={c.id}>
                    <Td className="num">{c.period}</Td>
                    <Td className="font-medium">{names(c.employee_id)}</Td>
                    <Td>
                      <Badge tone={c.kind === "adjustment" ? "amber" : "grey"}>{label(c.kind)}</Badge>
                      {c.deal_id ? <span className="ml-1 font-mono text-xs text-muted">{c.deal_id}</span> : null}
                    </Td>
                    <Td className="font-mono text-xs">{c.rule_version}</Td>
                    <Td right>{money(c.deals_total)}</Td>
                    <Td right className="font-semibold">{money(c.amount)}</Td>
                    <Td>
                      <StatusBadge status={c.status} />
                    </Td>
                    <Td className="num whitespace-nowrap text-muted">{dateTime(c.created_at)}</Td>
                  </Tr>
                ))}
              </tbody>
            </Table>
          )}
        </Loaded>
      </Card>

      <div className="grid grid-cols-3 gap-4">
        <Card className="col-span-2 self-start">
          <CardHeader title="Deals" description="Closed deals read from the CRM; only approved ones earn commission" />
          <Loaded q={deals} empty="No deals have been synced from the CRM.">
            {(rows) => (
              <Table>
                <thead>
                  <tr>
                    <Th>Deal</Th>
                    <Th>Owner</Th>
                    <Th right>Amount</Th>
                    <Th>Status</Th>
                    <Th>Closed on</Th>
                    <Th>Approved</Th>
                    <Th />
                  </tr>
                </thead>
                <tbody>
                  {rows.map((d) => (
                    <Tr key={d.id}>
                      <Td>
                        <p className="font-medium">{d.name}</p>
                        <p className="font-mono text-xs text-muted">{d.crm_id}</p>
                      </Td>
                      <Td className="font-mono text-xs">{d.owner_id}</Td>
                      <Td right>{money(d.amount, d.currency)}</Td>
                      <Td>
                        <StatusBadge status={d.status} />
                      </Td>
                      <Td className="num whitespace-nowrap">{day(d.closed_on)}</Td>
                      <Td>
                        <Flag on={d.approved} yes="Approved" no="Not approved" />
                      </Td>
                      <Td right>
                        {!d.approved ? (
                          <Button size="sm" variant="primary" busy={action.busy === d.id} onClick={() => approve(d.id)}>
                            Approve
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
        <Card className="self-start">
          <CardHeader title="Commission rules" description="Marginal tiers on the month's deal total" />
          <Loaded q={rules} empty="No commission rules.">
            {(rows) => (
              <ul>
                {rows.map((r) => (
                  <li key={r.version} className="border-b border-line px-4 py-3 last:border-b-0">
                    <p className="flex items-center gap-2 text-[13px]">
                      <Badge tone="accent">{r.version}</Badge>
                      <span className="font-medium">{r.description}</span>
                    </p>
                    <p className="num mt-0.5 text-xs text-muted">Effective from {day(r.effective_from)}</p>
                    <ul className="num mt-2 space-y-0.5 text-[13px]">
                      {r.tiers.map((t, i) => (
                        <li key={i} className="flex justify-between">
                          <span className="text-muted">{t.up_to === null ? "Above the last tier" : `Up to ${t.up_to}`}</span>
                          <span>rate {t.rate}</span>
                        </li>
                      ))}
                    </ul>
                  </li>
                ))}
              </ul>
            )}
          </Loaded>
        </Card>
      </div>
    </div>
  );
}

// ---------------------------------------------------------------- timesheets and expenses

function TimeAndExpenses({ names }: { names: Names }) {
  const timesheets = useApi<Timesheet[]>("/api/finance/timesheets");
  const expenses = useApi<Expense[]>("/api/finance/expenses");
  return (
    <div className="space-y-4">
      <Card>
        <CardHeader title="Timesheets" actions={<RefreshButton onClick={timesheets.refresh} loading={timesheets.loading} />} />
        <Loaded q={timesheets} empty="No timesheets have been submitted.">
          {(rows) => (
            <Table>
              <thead>
                <tr>
                  <Th>Period</Th>
                  <Th>Employee</Th>
                  <Th right>Regular hours</Th>
                  <Th right>Overtime hours</Th>
                  <Th>Overtime approved</Th>
                  <Th>Status</Th>
                  <Th>Issues</Th>
                  <Th>Submitted</Th>
                </tr>
              </thead>
              <tbody>
                {rows.map((t) => (
                  <Tr key={t.id}>
                    <Td className="num">{t.period}</Td>
                    <Td className="font-medium">{names(t.employee_id)}</Td>
                    <Td right>{money(t.regular_hours)}</Td>
                    <Td right>{money(t.overtime_hours)}</Td>
                    <Td>
                      <Flag on={t.overtime_approved} />
                    </Td>
                    <Td>
                      <StatusBadge status={t.status} />
                    </Td>
                    <Td className="max-w-xs text-xs">{t.issues.length === 0 ? <span className="text-muted">None</span> : t.issues.map((x, i) => <p key={i}>{x}</p>)}</Td>
                    <Td className="num whitespace-nowrap text-muted">{dateTime(t.created_at)}</Td>
                  </Tr>
                ))}
              </tbody>
            </Table>
          )}
        </Loaded>
      </Card>
      <Card>
        <CardHeader title="Expenses" actions={<RefreshButton onClick={expenses.refresh} loading={expenses.loading} />} />
        <Loaded q={expenses} empty="No expenses have been submitted.">
          {(rows) => (
            <Table>
              <thead>
                <tr>
                  <Th>Period</Th>
                  <Th>Employee</Th>
                  <Th>Description</Th>
                  <Th right>Amount</Th>
                  <Th>Status</Th>
                  <Th>Submitted</Th>
                </tr>
              </thead>
              <tbody>
                {rows.map((x) => (
                  <Tr key={x.id}>
                    <Td className="num">{x.period}</Td>
                    <Td className="font-medium">{names(x.employee_id)}</Td>
                    <Td>{x.description}</Td>
                    <Td right>{money(x.amount, x.currency)}</Td>
                    <Td>
                      <StatusBadge status={x.status} />
                    </Td>
                    <Td className="num whitespace-nowrap text-muted">{dateTime(x.created_at)}</Td>
                  </Tr>
                ))}
              </tbody>
            </Table>
          )}
        </Loaded>
      </Card>
    </div>
  );
}

// ---------------------------------------------------------------- employees and contracts

function Employees({ employees }: { employees: Query<Employee[]> }) {
  const toast = useToast();
  return (
    <div className="grid grid-cols-3 gap-4">
      <div className="col-span-2 space-y-4">
        <Loaded q={employees} empty="No employees on record.">
          {(list) => (
            <>
              {list.map((e) => (
                <Card key={e.id}>
                  <CardHeader
                    title={e.name}
                    description={`${e.title || "No title"} · ${e.email} · ${label(e.employment_type)} · started ${day(e.start_date)}`}
                    actions={
                      <>
                        {e.crm_owner_id ? <Badge tone="grey">CRM {e.crm_owner_id}</Badge> : null}
                        <StatusBadge status={e.status} />
                      </>
                    }
                  />
                  {(e.contracts ?? []).length === 0 ? (
                    <Empty>No contract on file: payroll cannot be calculated for this employee.</Empty>
                  ) : (
                    <Table>
                      <thead>
                        <tr>
                          <Th>Version</Th>
                          <Th>Effective from</Th>
                          <Th right>Base salary</Th>
                          <Th>Cycle</Th>
                          <Th right>Overtime rate</Th>
                          <Th right>Deductions</Th>
                          <Th>Commission rule</Th>
                        </tr>
                      </thead>
                      <tbody>
                        {(e.contracts ?? []).map((c) => (
                          <Tr key={c.id}>
                            <Td className="num">v{c.version}</Td>
                            <Td className="num">{day(c.effective_from)}</Td>
                            <Td right className="font-medium">{money(c.base_salary, c.currency)}</Td>
                            <Td>{label(c.payment_cycle)}</Td>
                            <Td right>{money(c.overtime_rate)}</Td>
                            <Td right>{money(c.deductions)}</Td>
                            <Td className="font-mono text-xs">{c.commission_rule_version ?? "—"}</Td>
                          </Tr>
                        ))}
                      </tbody>
                    </Table>
                  )}
                </Card>
              ))}
            </>
          )}
        </Loaded>
      </div>
      <div className="space-y-4">
        <Card>
          <CardHeader title="Add an employee" actions={<RefreshButton onClick={employees.refresh} loading={employees.loading} />} />
          <CardBody>
            <QuickForm
              columns={1}
              submit="Add employee"
              fields={[
                { name: "name", label: "Name", required: true },
                { name: "email", label: "Email", type: "email", required: true },
                { name: "title", label: "Job title" },
                { name: "crm_owner_id", label: "CRM owner id", hint: "Links closed deals to this person for commission" },
              ]}
              onSubmit={async (v) => {
                const out = await api<Employee>("/api/finance/employees", { body: v });
                toast.ok("Employee added", out.name);
                employees.refresh();
              }}
            />
          </CardBody>
        </Card>
        <Card>
          <CardHeader title="Add a contract version" description="The version in force on a date is the latest starting on or before it" />
          <CardBody>
            <QuickForm
              submit="Add contract"
              fields={[
                { name: "employee_id", label: "Employee", type: "select", required: true, wide: true, options: (employees.data ?? []).map((e) => ({ value: e.id, label: e.name })) },
                { name: "effective_from", label: "Effective from", type: "date", required: true },
                { name: "base_salary", label: "Base salary", type: "decimal", required: true },
                { name: "currency", label: "Currency", placeholder: "USD" },
                { name: "overtime_rate", label: "Overtime rate", type: "decimal" },
                { name: "deductions", label: "Deductions", type: "decimal" },
                { name: "commission_rule_version", label: "Commission rule", placeholder: "v1" },
              ]}
              onSubmit={async (v) => {
                const { employee_id, ...body } = v;
                await api(`/api/finance/employees/${String(employee_id)}/contracts`, { body });
                toast.ok("Contract version added");
                employees.refresh();
              }}
            />
          </CardBody>
        </Card>
      </div>
    </div>
  );
}

// ---------------------------------------------------------------- vendors

function Vendors() {
  const toast = useToast();
  const vendors = useApi<Vendor[]>("/api/finance/vendors");
  return (
    <div className="grid grid-cols-3 gap-4">
      <Card className="col-span-2 self-start">
        <CardHeader title="Vendors" description="An invoice from a vendor that is unknown or not approved is raised as an exception" actions={<RefreshButton onClick={vendors.refresh} loading={vendors.loading} />} />
        <Loaded q={vendors} empty="No vendors on record.">
          {(rows) => (
            <Table>
              <thead>
                <tr>
                  <Th>Vendor</Th>
                  <Th>Email</Th>
                  <Th>Approved</Th>
                  <Th right>Contract amount</Th>
                </tr>
              </thead>
              <tbody>
                {rows.map((v) => (
                  <Tr key={v.id}>
                    <Td className="font-medium">{v.name}</Td>
                    <Td>{v.email ?? "—"}</Td>
                    <Td>
                      <Badge tone={v.approved ? "green" : "red"}>{v.approved ? "Approved" : "Not approved"}</Badge>
                    </Td>
                    <Td right>{money(v.contract_amount, v.contract_amount === null ? null : v.currency)}</Td>
                  </Tr>
                ))}
              </tbody>
            </Table>
          )}
        </Loaded>
      </Card>
      <Card className="self-start">
        <CardHeader title="Add a vendor" />
        <CardBody>
          <QuickForm
            columns={1}
            submit="Add vendor"
            fields={[
              { name: "name", label: "Name", required: true },
              { name: "email", label: "Billing email", type: "email" },
              { name: "currency", label: "Currency", placeholder: "USD" },
              { name: "contract_amount", label: "Agreed monthly amount", type: "decimal", hint: "An invoice far from it is flagged as an anomaly" },
              { name: "approved", label: "Approved vendor", type: "checkbox", initial: true },
            ]}
            onSubmit={async (v) => {
              const out = await api<Vendor>("/api/finance/vendors", { body: v });
              toast.ok("Vendor added", out.name);
              vendors.refresh();
            }}
          />
        </CardBody>
      </Card>
    </div>
  );
}

// ---------------------------------------------------------------- reports

const REPORTS = ["payroll", "invoices", "commissions", "pending_payments", "expenses", "anomalies"];

function RowsTable({ rows }: { rows: Json[] }) {
  const columns = Array.from(new Set(rows.flatMap((r) => Object.keys(r))));
  const numeric = (k: string) => isMoneyKey(k) || /quantity|hours|version/.test(k);
  return (
    <Table>
      <thead>
        <tr>
          {columns.map((k) => (
            <Th key={k} right={numeric(k)}>
              {label(k)}
            </Th>
          ))}
        </tr>
      </thead>
      <tbody>
        {rows.map((r, i) => (
          <Tr key={i}>
            {columns.map((k) => (
              <Td key={k} right={numeric(k)}>
                {/status$|^validation$|^approval$/.test(k) && typeof r[k] === "string" ? <StatusBadge status={r[k] as string} /> : isMoneyKey(k) ? money(r[k]) : <Value value={r[k]} name={k} />}
              </Td>
            ))}
          </Tr>
        ))}
      </tbody>
    </Table>
  );
}

function Reports() {
  const [kind, setKind] = React.useState("payroll");
  const [period, setPeriod] = React.useState("");
  const [refused, setRefused] = React.useState<string | null>(null);
  const action = useAction();
  const validPeriod = new RegExp(`^${PERIOD}$`).test(period) ? period : "";
  // The payroll report is one run's items, so it needs its period.
  const waiting = kind === "payroll" && !validPeriod;
  const report = useApi<Json[]>(waiting ? null : `/api/finance/reports/${kind}${query({ period: validPeriod })}`);

  async function csv() {
    setRefused(null);
    await action.run(
      "csv",
      () => download(`/api/finance/exports/${kind}.csv${query({ period: validPeriod })}`, `${kind}-${validPeriod || "all"}.csv`),
      (e) => setRefused(e.message),
    );
  }

  return (
    <Card>
      <div className="flex flex-wrap items-end gap-3 border-b border-line px-4 py-3">
        <Field label="Report">
          <Select className="w-52" value={kind} onChange={(e) => { setKind(e.target.value); setRefused(null); }}>
            {REPORTS.map((k) => (
              <option key={k} value={k}>
                {label(k)}
              </option>
            ))}
          </Select>
        </Field>
        <Field label={kind === "payroll" ? "Period *" : "Period (optional)"}>
          <Input type="month" pattern={PERIOD} placeholder="YYYY-MM" className="num w-40" value={period} onChange={(e) => { setPeriod(e.target.value); setRefused(null); }} />
        </Field>
        <div className="ml-auto flex items-center gap-2">
          <RefreshButton onClick={report.refresh} loading={report.loading} />
          <Button size="sm" busy={action.busy === "csv"} disabled={waiting} onClick={csv} title="The export holds approved records only">
            <Download /> Download CSV
          </Button>
        </div>
      </div>
      {refused ? (
        <Notice tone="warn" className="m-4">
          Export refused: {refused}
        </Notice>
      ) : null}
      {waiting ? (
        <Empty>Choose a period (YYYY-MM) to see that payroll run.</Empty>
      ) : (
        <Loaded q={report} empty={`No ${label(kind).toLowerCase()} records${validPeriod ? ` for ${validPeriod}` : ""}.`}>
          {(rows) => <RowsTable rows={rows} />}
        </Loaded>
      )}
      <p className="border-t border-line px-4 py-2 text-xs text-muted">The table shows every record; the CSV download holds approved records only.</p>
    </Card>
  );
}

// ---------------------------------------------------------------- page

export default function FinancePage() {
  const [tab, setTab] = React.useState<Tab>("invoices");
  // Names for the employee ids on payroll items, commissions, timesheets and expenses.
  const employees = useApi<Employee[]>("/api/finance/employees");
  const names = React.useCallback<Names>((id) => employees.data?.find((e) => e.id === id)?.name ?? id, [employees.data]);

  return (
    <>
      <PageHeader title="Finance" description="Amounts are calculated by rules, never by a model; every payment-related step waits for a finance manager." />
      <Tabs
        className="mb-4"
        value={tab}
        onChange={setTab}
        tabs={[
          { id: "invoices", label: "Invoices" },
          { id: "payroll", label: "Payroll" },
          { id: "commissions", label: "Commissions" },
          { id: "time", label: "Timesheets & Expenses" },
          { id: "employees", label: "Employees & contracts" },
          { id: "vendors", label: "Vendors" },
          { id: "reports", label: "Reports" },
        ]}
      />
      {tab === "invoices" ? <Invoices /> : null}
      {tab === "payroll" ? <Payroll names={names} /> : null}
      {tab === "commissions" ? <Commissions names={names} /> : null}
      {tab === "time" ? <TimeAndExpenses names={names} /> : null}
      {tab === "employees" ? <Employees employees={employees} /> : null}
      {tab === "vendors" ? <Vendors /> : null}
      {tab === "reports" ? <Reports /> : null}
    </>
  );
}
