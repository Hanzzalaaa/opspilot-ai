"use client";

import * as React from "react";
import { LogOut } from "lucide-react";
import { signOut } from "@/components/app-shell";
import { AUTONOMY_LEVELS, AutonomySelect } from "@/components/domain";
import { Loaded, PageHeader, RefreshButton } from "@/components/data-state";
import { InlineJson, KeyValue } from "@/components/key-value";
import { Flag, StatusBadge } from "@/components/status-badge";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardBody, CardHeader } from "@/components/ui/card";
import { Table, Td, Th, Tr } from "@/components/ui/table";
import { API_URL, getUser, type SessionUser } from "@/lib/api";
import { dateTime, label } from "@/lib/format";
import type { ScheduledAction, Workflow } from "@/lib/types";
import { useApi } from "@/lib/use-api";
import { cn } from "@/lib/utils";

export default function SettingsPage() {
  const me = useApi<SessionUser>("/api/me");
  const workflows = useApi<Workflow[]>("/api/workflows");
  const settings = useApi<{ autonomy_level: number }>("/api/sales/settings");
  const scheduled = useApi<ScheduledAction[]>("/api/scheduled-actions");
  const [stored, setStored] = React.useState<SessionUser | null>(null);
  React.useEffect(() => setStored(getUser()), []);
  const all = [me, workflows, settings, scheduled];
  const level = settings.data?.autonomy_level;

  return (
    <>
      <PageHeader title="Settings" description="Your session, the registered workflows and what is scheduled.">
        <RefreshButton onClick={() => all.forEach((q) => q.refresh())} loading={all.some((q) => q.loading)} />
      </PageHeader>

      <div className="grid grid-cols-3 gap-4">
        <Card>
          <CardHeader
            title="Signed in"
            actions={
              <Button size="sm" variant="danger" onClick={signOut}>
                <LogOut /> Sign out
              </Button>
            }
          />
          <Loaded q={me}>
            {(u) => (
              <CardBody>
                <KeyValue data={{ name: u.name, email: stored?.email ?? null, role: label(u.role), user_id: u.id, api: API_URL }} hideEmpty />
                <p className="mt-3 text-xs text-muted">Your role decides which panels load and which approvals you may decide. An admin passes every check.</p>
              </CardBody>
            )}
          </Loaded>
        </Card>

        <Card className="col-span-2">
          <CardHeader title="Sales autonomy level" description="How much outreach the sales agent may send without a person" actions={<AutonomySelect level={level} onChanged={() => { settings.refresh(); workflows.refresh(); }} />} />
          <Loaded q={settings}>
            {() => (
              <CardBody className="grid grid-cols-4 gap-2">
                {AUTONOMY_LEVELS.map((a) => (
                  <div key={a.level} className={cn("rounded-md border px-3 py-2", a.level === level ? "border-accent-line bg-accent-soft" : "border-line")}>
                    <p className={cn("text-[14px] font-medium", a.level === level && "text-accent")}>
                      <span className="num">{a.level}</span> · {a.name}
                    </p>
                    <p className="mt-0.5 text-xs text-muted">{a.description}</p>
                  </div>
                ))}
              </CardBody>
            )}
          </Loaded>
        </Card>

        <Card className="col-span-3">
          <CardHeader title="Workflows" />
          <Loaded q={workflows} empty="No workflow is registered.">
            {(list) => (
              <Table>
                <thead>
                  <tr>
                    <Th>Workflow</Th>
                    <Th>Key</Th>
                    <Th>Module</Th>
                    <Th>Enabled</Th>
                    <Th>Configuration</Th>
                  </tr>
                </thead>
                <tbody>
                  {list.map((w) => (
                    <Tr key={w.key}>
                      <Td className="font-medium">{w.name}</Td>
                      <Td className="font-mono text-xs">{w.key}</Td>
                      <Td>
                        <Badge tone="grey">{w.module}</Badge>
                      </Td>
                      <Td>
                        <Flag on={w.enabled} yes="Enabled" no="Disabled" />
                      </Td>
                      <Td>
                        <InlineJson data={w.config} />
                      </Td>
                    </Tr>
                  ))}
                </tbody>
              </Table>
            )}
          </Loaded>
        </Card>

        <Card className="col-span-3">
          <CardHeader title="Scheduled actions" description="Follow-ups and reminders waiting for their time" />
          <Loaded q={scheduled} empty="Nothing is scheduled.">
            {(list) => (
              <Table>
                <thead>
                  <tr>
                    <Th>Due</Th>
                    <Th>Kind</Th>
                    <Th>Module</Th>
                    <Th>Entity</Th>
                    <Th>Status</Th>
                    <Th>Payload</Th>
                  </tr>
                </thead>
                <tbody>
                  {list.map((a) => (
                    <Tr key={a.id}>
                      <Td className="num whitespace-nowrap">{dateTime(a.due_at)}</Td>
                      <Td>{label(a.kind)}</Td>
                      <Td>
                        <Badge tone="grey">{a.module}</Badge>
                      </Td>
                      <Td className="whitespace-nowrap">
                        {a.entity_type} <span className="font-mono text-xs text-muted">{a.entity_id}</span>
                      </Td>
                      <Td>
                        <StatusBadge status={a.status} />
                      </Td>
                      <Td>
                        <InlineJson data={a.payload} />
                      </Td>
                    </Tr>
                  ))}
                </tbody>
              </Table>
            )}
          </Loaded>
        </Card>
      </div>
    </>
  );
}
