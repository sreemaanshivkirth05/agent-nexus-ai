"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { z } from "zod";
import { useSession } from "@/components/providers";
import { Badge, ErrorNotice, Loading } from "@/components/ui/feedback";
import { tenantKey } from "@/lib/permissions";
import {
  type Invocation,
  type Location,
  type Server,
  type Tool,
  apiBase,
  catalogSchema,
  invocationSchema,
  label,
  serverSchema,
} from "./contracts";

export const panel = "grid gap-3 rounded-md border border-line bg-surface p-4";
export const LIMIT = 10;

export function useCatalog(location: Location) {
  const { session } = useSession();
  return useQuery({
    queryKey: tenantKey(location.org, "mcp", location.workspace, "servers"),
    queryFn: async ({ signal }) =>
      (await session.call(`${apiBase(location)}/servers`, catalogSchema, { signal })).data,
    staleTime: 3000,
  });
}

export function useInvoke(location: Location) {
  const { session } = useSession();
  const client = useQueryClient();
  return useMutation({
    mutationFn: async ({ server, tool, args }: { server: Server; tool: Tool; args: unknown }) =>
      (
        await session.call(
          `${apiBase(location)}/servers/${server.id}/tools/${tool.name}/invoke`,
          invocationSchema,
          { method: "POST", body: { arguments: args, fingerprint: tool.fingerprint } },
        )
      ).data,
    onSettled: async (value) => {
      await client.invalidateQueries({
        queryKey: tenantKey(location.org, "tool-history", location.workspace),
      });
      if (value?.error)
        await client.invalidateQueries({
          queryKey: tenantKey(location.org, "mcp", location.workspace, "servers"),
        });
    },
  });
}

export function McpHealth() {
  const { session } = useSession();
  const query = useQuery({
    queryKey: ["system", "mcp-health"],
    refetchInterval: 8000,
    queryFn: async ({ signal }) =>
      (await session.call("/api/v1/mcp-health", z.array(serverSchema), { signal })).data,
  });
  return (
    <article className={panel}>
      <h2 className="font-semibold">MCP services</h2>
      {query.isPending ? (
        <Loading label="Checking MCP services" />
      ) : query.isError ? (
        <ErrorNotice error={query.error} retry={query.refetch} />
      ) : (
        <ul className="grid gap-2">
          {query.data.map((server) => (
            <li key={server.id} className="flex flex-wrap justify-between gap-2">
              <span>{server.name}</span>
              <Badge>{label(server.status)}</Badge>
            </li>
          ))}
        </ul>
      )}
    </article>
  );
}

export function Json({ value }: { value: unknown }) {
  return (
    <pre className="max-h-96 overflow-auto whitespace-pre-wrap break-words rounded bg-background p-3 text-xs">
      {JSON.stringify(value, null, 2)}
    </pre>
  );
}

export function Output({ value, args }: { value: Invocation; args?: unknown }) {
  return (
    <section className={panel} aria-label="Tool result">
      <div className="flex flex-wrap items-center gap-3">
        <h2 className="font-semibold">Tool result</h2>
        <Badge>{value.error ? label(value.error.category) : "Completed"}</Badge>
      </div>
      <p className="break-words text-sm text-muted">
        {value.usage.duration_ms} ms · Request {value.usage.request_id}
      </p>
      {args !== undefined && (
        <details>
          <summary className="cursor-pointer text-sm">Submitted arguments</summary>
          <Json value={args} />
        </details>
      )}
      {value.error && (
        <p role="alert" className="text-danger">
          {value.error.message}
        </p>
      )}
      {value.output && (
        <>
          <Json value={value.output.data} />
          {value.output.warnings.map((warning) => (
            <p key={warning} className="text-sm text-warning">
              {warning}
            </p>
          ))}
          {value.output.evidence.map(({ source, reference }) => (
            <p key={`${source}/${reference}`} className="break-words text-xs text-muted">
              {source} · {reference}
            </p>
          ))}
        </>
      )}
    </section>
  );
}
