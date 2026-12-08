"use client";

import { Loaded, PageHeader, RefreshButton } from "@/components/data-state";
import { StatusBadge } from "@/components/status-badge";
import { Badge } from "@/components/ui/badge";
import { Card } from "@/components/ui/card";
import type { Integration } from "@/lib/types";
import { useApi } from "@/lib/use-api";

const NAMES: Record<string, string> = { llm: "Language model", qdrant: "Qdrant vector store", google: "Google Workspace", hubspot: "HubSpot CRM", twilio: "Twilio voice" };

export default function IntegrationsPage() {
  const q = useApi<Integration[]>("/api/integrations");
  return (
    <>
      <PageHeader title="Integrations" description="Each outside system, whether it is the real service or a recorded stand-in, and its last check.">
        <RefreshButton onClick={q.refresh} loading={q.loading} label="Check again" />
      </PageHeader>
      <Loaded q={q} empty="No integrations are configured.">
        {(list) => (
          <div className="grid grid-cols-2 gap-3 xl:grid-cols-3">
            {list.map((i) => (
              <Card key={i.name} className="p-4">
                <div className="flex items-start justify-between gap-2">
                  <div className="min-w-0">
                    <h2 className="truncate text-[14px] font-semibold">{NAMES[i.name] ?? i.name}</h2>
                    <p className="font-mono text-xs text-muted">{i.name}</p>
                  </div>
                  <div className="flex shrink-0 items-center gap-1.5">
                    <Badge tone={i.mode === "fake" ? "grey" : "accent"}>{i.mode === "fake" ? "Fake mode" : "Real"}</Badge>
                    <StatusBadge status={i.status} />
                  </div>
                </div>
                <p className="mt-3 break-words text-[14px] text-ink-2">{i.detail || <span className="text-muted">No detail reported.</span>}</p>
              </Card>
            ))}
          </div>
        )}
      </Loaded>
    </>
  );
}
