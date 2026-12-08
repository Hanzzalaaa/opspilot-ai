"use client";

import * as React from "react";
import { Loaded, PageHeader, RefreshButton } from "@/components/data-state";
import { InlineJson } from "@/components/key-value";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { Field, Input } from "@/components/ui/input";
import { Table, Td, Th, Tr } from "@/components/ui/table";
import { query } from "@/lib/api";
import { dateTimeSeconds } from "@/lib/format";
import type { AuditRow } from "@/lib/types";
import { useApi } from "@/lib/use-api";

const NONE = { entity_type: "", entity_id: "", action: "" };

export default function AuditPage() {
  const [draft, setDraft] = React.useState(NONE);
  const [applied, setApplied] = React.useState(NONE);
  const q = useApi<AuditRow[]>(`/api/audit${query(applied)}`);
  const filtered = Object.values(applied).some(Boolean);

  function filterBy(patch: Partial<typeof NONE>) {
    const next = { ...NONE, ...patch };
    setDraft(next);
    setApplied(next);
  }

  return (
    <>
      <PageHeader title="Audit Logs" description="Every action by a person, an agent or the system. The latest 300 entries that match.">
        <RefreshButton onClick={q.refresh} loading={q.loading} />
      </PageHeader>

      <Card className="mb-4 p-4">
        <form
          className="flex flex-wrap items-end gap-3"
          onSubmit={(e) => {
            e.preventDefault();
            setApplied({ entity_type: draft.entity_type.trim(), entity_id: draft.entity_id.trim(), action: draft.action.trim() });
          }}
        >
          <Field label="Entity type" className="w-48">
            <Input value={draft.entity_type} onChange={(e) => setDraft({ ...draft, entity_type: e.target.value })} placeholder="invoice, lead, candidate…" />
          </Field>
          <Field label="Entity id" className="w-56">
            <Input value={draft.entity_id} onChange={(e) => setDraft({ ...draft, entity_id: e.target.value })} placeholder="inv_…" className="font-mono" />
          </Field>
          <Field label="Action starts with" className="w-56">
            <Input value={draft.action} onChange={(e) => setDraft({ ...draft, action: e.target.value })} placeholder="approval." className="font-mono" />
          </Field>
          <Button type="submit" variant="primary">
            Apply
          </Button>
          {filtered ? <Button onClick={() => filterBy({})}>Clear</Button> : null}
        </form>
      </Card>

      <Card>
        <Loaded q={q} empty={filtered ? "No audit entry matches these filters." : "The audit log is empty."}>
          {(rows) => (
            <Table>
              <thead>
                <tr>
                  <Th>When</Th>
                  <Th>Actor</Th>
                  <Th>Action</Th>
                  <Th>Entity</Th>
                  <Th>Detail</Th>
                </tr>
              </thead>
              <tbody>
                {rows.map((a) => (
                  <Tr key={a.id}>
                    <Td className="num whitespace-nowrap text-muted">{dateTimeSeconds(a.at)}</Td>
                    <Td className="whitespace-nowrap font-mono text-xs">{a.actor}</Td>
                    <Td className="whitespace-nowrap">
                      <button type="button" className="font-mono text-xs font-medium hover:text-accent hover:underline" onClick={() => filterBy({ action: a.action })} title="Show only this action">
                        {a.action}
                      </button>
                    </Td>
                    <Td className="whitespace-nowrap">
                      <button type="button" className="text-left hover:text-accent hover:underline" onClick={() => filterBy({ entity_type: a.entity_type, entity_id: a.entity_id })} title="Show this entity's history">
                        <span>{a.entity_type}</span> <span className="font-mono text-xs text-muted">{a.entity_id}</span>
                      </button>
                    </Td>
                    <Td className="max-w-xl">
                      <InlineJson data={a.detail} />
                    </Td>
                  </Tr>
                ))}
              </tbody>
            </Table>
          )}
        </Loaded>
      </Card>
    </>
  );
}
