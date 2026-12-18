"use client";

import { useQuery } from "@tanstack/react-query";
import type { ColumnDef } from "@tanstack/react-table";
import { useState } from "react";
import { z } from "zod";
import { useSession } from "@/components/providers";
import { PageHeader } from "@/components/shell/page-header";
import { Badge, Copy, Empty, ErrorNotice, Loading } from "@/components/ui/feedback";
import { DataTable, PAGE_SIZE, Pagination, pageQuery } from "@/components/ui/table";
import { auditSchema } from "@/lib/api";
import type { AuditEvent } from "@/lib/contracts";
import { tenantKey } from "@/lib/permissions";
import { dateTime, shortId } from "@/lib/utils";

export function auditQuery(
  session: ReturnType<typeof useSession>["session"],
  org: string,
  pagination: string,
) {
  return {
    queryKey: tenantKey(org, "audit", pagination),
    queryFn: async ({ signal }: { signal: AbortSignal }) =>
      (
        await session.call(
          `/api/v1/organizations/${org}/audit-events${pagination}`,
          z.array(auditSchema),
          { signal },
        )
      ).data,
  };
}

export function Audit({ org }: { org: string }) {
  const { session } = useSession();
  const [offset, setOffset] = useState(0);
  const data = useQuery(auditQuery(session, org, pageQuery(offset)));
  const columns: ColumnDef<AuditEvent>[] = [
    {
      header: "Event",
      accessorKey: "event_type",
      cell: ({ row }) => <span className="font-medium">{row.original.event_type}</span>,
    },
    {
      header: "Actor",
      cell: ({ row }) => (
        <code className="text-xs" title={row.original.actor_id ?? undefined}>
          {shortId(row.original.actor_id)}
        </code>
      ),
    },
    {
      header: "Outcome",
      cell: ({ row }) => (
        <Badge tone={row.original.outcome === "success" ? "success" : "danger"}>
          {row.original.outcome}
        </Badge>
      ),
    },
    {
      header: "Time",
      cell: ({ row }) => (
        <time dateTime={row.original.occurred_at} className="whitespace-nowrap text-muted">
          {dateTime(row.original.occurred_at)}
        </time>
      ),
    },
    {
      header: "Details",
      cell: ({ row }) => (
        <details>
          <summary className="font-medium text-accent">View event</summary>
          <dl className="mt-2 grid max-w-64 gap-2 text-xs">
            <div>
              <dt className="text-muted">Organization</dt>
              <dd className="break-all font-mono">{row.original.organization_id}</dd>
            </div>
            <div>
              <dt className="text-muted">Actor</dt>
              <dd className="break-all font-mono">{row.original.actor_id ?? "—"}</dd>
            </div>
            <div>
              <dt className="text-muted">Target</dt>
              <dd className="break-all font-mono">{row.original.target_id ?? "—"}</dd>
            </div>
            <div>
              <dt className="text-muted">Request ID</dt>
              <dd className="break-all font-mono">{row.original.request_id}</dd>
              <Copy label="Copy audit request ID" value={row.original.request_id} />
            </div>
            {Object.keys(row.original.metadata).length === 0 && (
              <div>
                <dt className="text-muted">Metadata</dt>
                <dd>None recorded</dd>
              </div>
            )}
          </dl>
        </details>
      ),
    },
  ];
  return (
    <>
      <PageHeader
        title="Audit Logs"
        description="Security events recorded for this organization."
      />
      {data.isPending ? (
        <Loading label="Loading audit events" />
      ) : data.isError ? (
        <ErrorNotice error={data.error} retry={data.refetch} />
      ) : data.data.length === 0 ? (
        <Empty title="No audit events" detail="Recorded organization activity will appear here." />
      ) : (
        <>
          <DataTable
            label="Organization audit events"
            data={data.data.slice(0, PAGE_SIZE)}
            columns={columns}
            rowId={(item) => item.id}
          />
          <Pagination offset={offset} hasNext={data.data.length > PAGE_SIZE} change={setOffset} />
        </>
      )}
    </>
  );
}
