"use client";

import { useQuery, useQueryClient } from "@tanstack/react-query";
import type { ColumnDef } from "@tanstack/react-table";
import { ArrowLeft, Box, Pencil, Plus } from "lucide-react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useState } from "react";
import { z } from "zod";
import { useNotice, useSession } from "@/components/providers";
import { PageHeader, TextLink } from "@/components/shell/page-header";
import { Button } from "@/components/ui/button";
import { Modal } from "@/components/ui/dialog";
import { Empty, ErrorNotice, Loading } from "@/components/ui/feedback";
import { DataTable, PAGE_SIZE, pageQuery, Pagination } from "@/components/ui/table";
import { workspaceSchema } from "@/lib/api";
import type { Resource, Role, Workspace } from "@/lib/contracts";
import { permissions, tenantKey } from "@/lib/permissions";
import { dateTime } from "@/lib/utils";
import { ResourceForm } from "./resource-form";

export function Workspaces({ org, role, setup }: { org: string; role: Role; setup: boolean }) {
  const { session } = useSession();
  const router = useRouter();
  const notice = useNotice();
  const client = useQueryClient();
  const [offset, setOffset] = useState(0);
  const [open, setOpen] = useState(false);
  const canWrite = permissions(role).workspaceWrite;
  const path = `/api/v1/organizations/${org}/workspaces`;
  const href = `/organizations/${org}/workspaces`;
  const workspaces = useQuery({
    queryKey: tenantKey(org, "workspaces", offset),
    queryFn: async ({ signal }) =>
      (await session.call(path + pageQuery(offset), z.array(workspaceSchema), { signal })).data,
  });
  const inline = setup && workspaces.data?.length === 0 && canWrite;

  async function create(values: Resource) {
    const workspace = (await session.call(path, workspaceSchema, { method: "POST", body: values }))
      .data;
    setOpen(false);
    await client.invalidateQueries({ queryKey: tenantKey(org, "workspaces") });
    void client.invalidateQueries({ queryKey: tenantKey(org, "audit") });
    void client.invalidateQueries({ queryKey: tenantKey(org, "audit") });
    notice("Workspace created.");
    router.push(inline ? `/organizations/${org}` : `${href}/${workspace.id}`);
  }

  const columns: ColumnDef<Workspace>[] = [
    {
      header: "Workspace",
      accessorKey: "name",
      cell: ({ row }) => (
        <div className="flex items-center gap-2">
          <Box className="size-4 shrink-0 text-accent" />
          <TextLink href={`${href}/${row.original.id}`}>{row.original.name}</TextLink>
        </div>
      ),
    },
    {
      header: "Slug",
      accessorKey: "slug",
      cell: ({ row }) => <code className="text-xs text-muted">{row.original.slug}</code>,
    },
    {
      header: "Created",
      accessorKey: "created_at",
      cell: ({ row }) => (
        <time dateTime={row.original.created_at}>{dateTime(row.original.created_at)}</time>
      ),
    },
  ];
  return (
    <>
      <PageHeader
        title="Workspaces"
        description="View and manage workspaces in this organization."
        action={
          canWrite &&
          !inline && (
            <Modal
              open={open}
              onOpenChange={setOpen}
              title="Create workspace"
              description="This workspace belongs to the current organization."
              trigger={
                <Button>
                  <Plus /> Create workspace
                </Button>
              }
            >
              <ResourceForm
                action={create}
                label="Create workspace"
                cancel={() => setOpen(false)}
              />
            </Modal>
          )
        }
      />
      {workspaces.isPending ? (
        <Loading label="Loading workspaces" />
      ) : workspaces.isError ? (
        <ErrorNotice error={workspaces.error} retry={workspaces.refetch} />
      ) : inline ? (
        <section className="max-w-lg rounded-[var(--radius)] border border-line bg-surface p-6">
          <h2 className="mb-4 text-lg font-semibold">Create your first workspace</h2>
          <ResourceForm action={create} label="Create workspace" />
        </section>
      ) : workspaces.data.length === 0 ? (
        <Empty
          title="No workspaces"
          detail={
            canWrite
              ? "Create a workspace to get started."
              : "Workspaces will appear here when a member creates one."
          }
        />
      ) : (
        <>
          <DataTable
            data={workspaces.data.slice(0, PAGE_SIZE)}
            columns={columns}
            label="Workspaces"
            rowId={(item) => item.id}
          />
          <Pagination
            offset={offset}
            hasNext={workspaces.data.length > PAGE_SIZE}
            change={setOffset}
          />
        </>
      )}
    </>
  );
}

export function WorkspaceDetails({ org, id, role }: { org: string; id: string; role: Role }) {
  const { session } = useSession();
  const client = useQueryClient();
  const notice = useNotice();
  const [open, setOpen] = useState(false);
  const href = `/organizations/${org}/workspaces`;
  const path = `/api/v1${href}/${id}`;
  const workspace = useQuery({
    queryKey: tenantKey(org, "workspace", id),
    queryFn: async ({ signal }) => (await session.call(path, workspaceSchema, { signal })).data,
  });
  if (workspace.isPending) return <Loading label="Loading workspace" />;
  if (workspace.isError) return <ErrorNotice error={workspace.error} retry={workspace.refetch} />;
  const record = workspace.data;
  return (
    <>
      <Button asChild variant="ghost" size="small" className="w-fit">
        <Link href={href}>
          <ArrowLeft /> Back to workspaces
        </Link>
      </Button>
      <PageHeader
        title={record.name}
        description="Workspace details"
        action={
          permissions(role).workspaceWrite && (
            <Modal
              open={open}
              onOpenChange={setOpen}
              title="Edit workspace"
              description="Update this workspace’s name or URL slug."
              trigger={
                <Button variant="secondary">
                  <Pencil /> Edit workspace
                </Button>
              }
            >
              <ResourceForm
                initial={{ name: record.name, slug: record.slug }}
                label="Save workspace"
                cancel={() => setOpen(false)}
                action={async (values) => {
                  const updated = (
                    await session.call(path, workspaceSchema, { method: "PATCH", body: values })
                  ).data;
                  client.setQueryData(tenantKey(org, "workspace", id), updated);
                  await client.invalidateQueries({ queryKey: tenantKey(org, "workspaces") });
                  void client.invalidateQueries({ queryKey: tenantKey(org, "audit") });
                  void client.invalidateQueries({ queryKey: tenantKey(org, "audit") });
                  setOpen(false);
                  notice("Workspace updated.");
                }}
              />
            </Modal>
          )
        }
      />
      <dl className="grid gap-4 rounded-[var(--radius)] border border-line bg-surface p-5 sm:grid-cols-2">
        <div>
          <dt className="text-sm text-muted">Slug</dt>
          <dd className="mt-1 font-mono">{record.slug}</dd>
        </div>
        <div>
          <dt className="text-sm text-muted">Created</dt>
          <dd className="mt-1">{dateTime(record.created_at)}</dd>
        </div>
      </dl>
      <div className="flex flex-wrap gap-2">
        {permissions(role).workspaceWrite && (
          <Button asChild>
            <Link href={`${href}/${id}/executions`}>Task Workspace</Link>
          </Button>
        )}
        <Button asChild variant="secondary">
          <Link href={`${href}/${id}/executions/history`}>Execution history</Link>
        </Button>
        <Button asChild variant="secondary">
          <Link href={`${href}/${id}/mcp`}>MCP Marketplace</Link>
        </Button>
      </div>
    </>
  );
}
