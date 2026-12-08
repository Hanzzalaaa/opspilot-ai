"use client";

import * as React from "react";
import { Search } from "lucide-react";
import { Empty, ErrorNotice, Loaded, Loading, PageHeader, RefreshButton } from "@/components/data-state";
import { KeyValue } from "@/components/key-value";
import { QuickForm } from "@/components/quick-form";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardBody, CardHeader } from "@/components/ui/card";
import { Input, Select } from "@/components/ui/input";
import { Table, Td, Th, Tr } from "@/components/ui/table";
import { useToast } from "@/components/ui/toast";
import { api, ApiError } from "@/lib/api";
import { dateTime } from "@/lib/format";
import type { Json, KnowledgeBase } from "@/lib/types";
import { useApi } from "@/lib/use-api";

type Hit = Json & { score?: number; text?: string; title?: string };

export default function KnowledgePage() {
  const toast = useToast();
  const bases = useApi<KnowledgeBase[]>("/api/knowledge");
  const [collection, setCollection] = React.useState("");
  const [text, setText] = React.useState("");
  const [search, setSearch] = React.useState<{ loading: boolean; hits?: Hit[]; error?: ApiError; asked?: string }>({ loading: false });

  const chosen = collection || bases.data?.[0]?.collection || "";

  async function run(e: React.FormEvent) {
    e.preventDefault();
    if (!chosen || !text.trim()) return;
    setSearch({ loading: true });
    try {
      const hits = await api<Hit[]>("/api/knowledge/search", { body: { collection: chosen, query: text.trim() } });
      setSearch({ loading: false, hits, asked: text.trim() });
    } catch (err) {
      setSearch({ loading: false, error: err instanceof ApiError ? err : new ApiError(0, String(err)) });
    }
  }

  return (
    <>
      <PageHeader title="Knowledge Base" description="What the agents may quote from: job descriptions and product knowledge.">
        <RefreshButton onClick={bases.refresh} loading={bases.loading} />
      </PageHeader>

      <div className="grid grid-cols-3 gap-4">
        <div className="col-span-2 space-y-4">
          <Card>
            <CardHeader title="Knowledge bases" />
            <Loaded q={bases} empty="No knowledge base exists yet.">
              {(list) => (
                <Table>
                  <thead>
                    <tr>
                      <Th>Name</Th>
                      <Th>Module</Th>
                      <Th>Collection</Th>
                      <Th right>Chunks</Th>
                      <Th>Created</Th>
                    </tr>
                  </thead>
                  <tbody>
                    {list.map((k) => (
                      <Tr key={k.id}>
                        <Td className="font-medium">{k.name}</Td>
                        <Td>
                          <Badge tone="grey">{k.module}</Badge>
                        </Td>
                        <Td className="font-mono text-xs">{k.collection}</Td>
                        <Td right>{k.chunks}</Td>
                        <Td className="num whitespace-nowrap text-muted">{dateTime(k.created_at)}</Td>
                      </Tr>
                    ))}
                  </tbody>
                </Table>
              )}
            </Loaded>
          </Card>

          <Card>
            <CardHeader title="Search" description="The five closest passages in one knowledge base" />
            <CardBody>
              <form onSubmit={run} className="flex gap-2">
                <Select className="w-52" value={chosen} onChange={(e) => setCollection(e.target.value)} aria-label="Knowledge base" disabled={!bases.data?.length}>
                  {(bases.data ?? []).map((k) => (
                    <option key={k.id} value={k.collection}>
                      {k.name}
                    </option>
                  ))}
                </Select>
                <Input value={text} onChange={(e) => setText(e.target.value)} placeholder="Ask something, e.g. pricing for all modules" aria-label="Query" required />
                <Button type="submit" variant="primary" busy={search.loading} disabled={!chosen}>
                  <Search /> Search
                </Button>
              </form>
            </CardBody>
            {search.loading ? <Loading /> : null}
            {search.error ? <ErrorNotice error={search.error} /> : null}
            {search.hits ? (
              search.hits.length === 0 ? (
                <Empty>No passage matched “{search.asked}”.</Empty>
              ) : (
                <ol className="border-t border-line">
                  {search.hits.map((h, i) => {
                    const { score, text: passage, title, ...rest } = h;
                    return (
                      <li key={i} className="border-b border-line px-4 py-3 last:border-b-0">
                        <div className="mb-1 flex items-center gap-2 text-xs text-muted">
                          <span className="num">#{i + 1}</span>
                          {title ? <span className="font-medium text-ink-2">{String(title)}</span> : null}
                          {typeof score === "number" ? <Badge className="num ml-auto">score {score.toFixed(4)}</Badge> : null}
                        </div>
                        {typeof passage === "string" ? <p className="whitespace-pre-wrap text-[14px]">{passage}</p> : null}
                        {Object.keys(rest).length > 0 ? <KeyValue data={rest} hideEmpty className="mt-2 text-xs" /> : null}
                      </li>
                    );
                  })}
                </ol>
              )
            ) : null}
          </Card>
        </div>

        <Card className="self-start">
          <CardHeader title="Add product knowledge" description="Sales managers only" />
          <CardBody>
            <QuickForm
              columns={1}
              submit="Add to product knowledge"
              fields={[
                { name: "title", label: "Title", required: true, placeholder: "Pricing 2027" },
                { name: "text", label: "Text", type: "textarea", required: true, placeholder: "Facts the sales agent may quote, in plain sentences." },
              ]}
              onSubmit={async (v) => {
                const out = await api<{ chunks: number }>("/api/sales/knowledge", { body: v });
                toast.ok("Knowledge added", `${out.chunks} chunk${out.chunks === 1 ? "" : "s"} indexed.`);
                bases.refresh();
              }}
            />
          </CardBody>
        </Card>
      </div>
    </>
  );
}
