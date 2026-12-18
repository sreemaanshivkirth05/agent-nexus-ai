"use client";

import { useQuery } from "@tanstack/react-query";
import Link from "next/link";
import { useState } from "react";
import { z } from "zod";
import { useSession } from "@/components/providers";
import { PageHeader } from "@/components/shell/page-header";
import { Protected } from "@/components/shell/shell";
import { Button } from "@/components/ui/button";
import { Badge, Empty, ErrorNotice, Loading } from "@/components/ui/feedback";
import { Pagination } from "@/components/ui/table";
import { workspaceSchema } from "@/lib/api";
import { tenantKey } from "@/lib/permissions";
import { dateTime, shortId } from "@/lib/utils";
import { Marketplace, Playground, Registry } from "./catalog";
import { LIMIT, useCatalog } from "./common";
import { type Location, apiBase, label, pageBase, usageSchema, workspacePath } from "./contracts";
import { Datasets, Documents } from "./data";

const titles = {
  marketplace: "MCP Marketplace",
  registry: "Tool Registry",
  playground: "Tool Playground",
  datasets: "Business Data Explorer",
  documents: "Document Library",
  history: "Tool Execution History",
} as const;
export type View = keyof typeof titles;

export function McpScreen({ location, view }: { location: Location; view: View }) {
  return (
    <Protected page={titles[view]} organizationId={location.org}>
      <WorkspaceMcp
        key={`${location.org}/${location.workspace}/${view}`}
        location={location}
        view={view}
      />
    </Protected>
  );
}

function WorkspaceMcp({ location, view }: { location: Location; view: View }) {
  const { session } = useSession();
  const catalog = useCatalog(location);
  const space = useQuery({
    queryKey: tenantKey(location.org, "workspace", location.workspace),
    queryFn: async ({ signal }) =>
      (await session.call(`/api/v1${workspacePath(location)}`, workspaceSchema, { signal })).data,
  });
  if (catalog.isError) return <ErrorNotice error={catalog.error} retry={catalog.refetch} />;
  if (space.isError) return <ErrorNotice error={space.error} retry={space.refetch} />;
  if (!catalog.data || !space.data) return <Loading label="Loading workspace tools" />;
  const data = catalog.data;
  return (
    <>
      <PageHeader title={titles[view]} description={space.data.name} />
      <nav aria-label="Workspace tools" className="flex flex-wrap gap-2">
        {Object.entries(titles).map(([key, title]) => (
          <Button asChild variant={key === view ? "primary" : "secondary"} size="small" key={key}>
            <Link
              href={`${pageBase(location)}/${key}`}
              aria-current={key === view ? "page" : undefined}
            >
              {title}
            </Link>
          </Button>
        ))}
      </nav>
      {view === "marketplace" && <Marketplace location={location} data={data} />}
      {view === "registry" && <Registry location={location} data={data} />}
      {view === "playground" && <Playground location={location} data={data} />}
      {view === "datasets" && <Datasets location={location} data={data} />}
      {view === "documents" && <Documents location={location} data={data} />}
      {view === "history" && <History location={location} />}
    </>
  );
}

function History({ location }: { location: Location }) {
  const { session } = useSession();
  const [offset, setOffset] = useState(0);
  const result = useQuery({
    queryKey: tenantKey(location.org, "tool-history", location.workspace, offset),
    queryFn: async ({ signal }) =>
      (
        await session.call(
          `${apiBase(location)}/history?limit=${LIMIT + 1}&offset=${offset}`,
          z.array(usageSchema),
          { signal },
        )
      ).data,
  });
  if (result.isPending) return <Loading label="Loading invocation history" />;
  if (result.isError) return <ErrorNotice error={result.error} retry={result.refetch} />;
  if (!result.data.length && !offset)
    return (
      <Empty
        title="No tool invocations"
        detail="Manual and LangGraph MCP activity will appear here after a real call."
      />
    );
  return (
    <>
      <div className="overflow-auto rounded border border-line bg-surface">
        <table className="w-full text-left text-sm">
          <caption className="sr-only">Tool invocations</caption>
          <thead>
            <tr>
              {[
                "Tool",
                "Server",
                "Status",
                "Actor",
                "Execution",
                "Time",
                "Duration",
                "Request ID",
              ].map((column) => (
                <th scope="col" className="p-3" key={column}>
                  {column}
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            {result.data.slice(0, LIMIT).map((item) => (
              <tr key={item.id} className="border-t border-line">
                <td className="p-3">{item.tool}</td>
                <td className="p-3">{item.server}</td>
                <td className="p-3">
                  <Badge>{item.category ? label(item.category) : "Completed"}</Badge>
                </td>
                <td className="p-3" title={item.actor_id}>
                  {shortId(item.actor_id)}
                </td>
                <td className="p-3">
                  {item.execution_id ? (
                    <Link
                      className="text-accent"
                      href={`${workspacePath(location)}/executions/${item.execution_id}`}
                    >
                      Execution
                    </Link>
                  ) : (
                    "Manual"
                  )}
                </td>
                <td className="p-3">{dateTime(item.occurred_at)}</td>
                <td className="p-3">{item.duration_ms} ms</td>
                <td className="p-3 font-mono" title={item.request_id}>
                  {shortId(item.request_id)}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      <Pagination
        pageSize={LIMIT}
        maxOffset={2000}
        offset={offset}
        hasNext={result.data.length > LIMIT}
        change={setOffset}
      />
    </>
  );
}
