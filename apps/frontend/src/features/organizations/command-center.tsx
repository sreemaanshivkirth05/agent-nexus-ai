"use client";

import { useQuery } from "@tanstack/react-query";
import {
  Activity,
  ArrowUpRight,
  Box,
  Building2,
  Folders,
  History,
  ShieldCheck,
} from "lucide-react";
import Link from "next/link";
import { useSession } from "@/components/providers";
import { PageHeader, TextLink } from "@/components/shell/page-header";
import { Button } from "@/components/ui/button";
import { Badge, Empty, ErrorNotice, Loading } from "@/components/ui/feedback";
import type { Organization, Role } from "@/lib/contracts";
import { permissions } from "@/lib/permissions";
import { dateTime } from "@/lib/utils";
import { auditQuery } from "./audit";
import { HealthBadge, useHealth } from "./health";
import { workspacePreview } from "./queries";

export function CommandCenter({ organization, role }: { organization: Organization; role: Role }) {
  const { session } = useSession();
  const health = useHealth();
  const org = organization.id;
  const base = `/organizations/${org}`;
  const workspaces = useQuery(workspacePreview(session, org));
  const audit = useQuery({
    ...auditQuery(session, org, "?limit=4"),
    enabled: permissions(role).audit,
  });
  return (
    <>
      <PageHeader
        title="Command Center"
        description="Overview of the current organization and its gateway."
      />
      <section className="grid gap-5 rounded-[var(--radius)] border border-line bg-surface p-5 sm:p-6">
        <div className="flex flex-wrap items-center justify-between gap-4">
          <div className="flex min-w-0 items-center gap-3.5">
            <span className="grid size-11 shrink-0 place-items-center rounded-lg bg-accent-surface text-accent">
              <Building2 className="size-5" />
            </span>
            <div className="min-w-0">
              <p className="text-xs text-dim">Active organization</p>
              <h2 className="break-words text-xl font-semibold tracking-tight">
                {organization.name}
              </h2>
            </div>
          </div>
          <Button asChild variant="secondary">
            <Link href={`${base}/settings`}>
              Organization settings <ArrowUpRight />
            </Link>
          </Button>
        </div>
        <div className="grid gap-3 border-t border-line pt-4 sm:grid-cols-3">
          <div className="flex flex-wrap items-center gap-2 text-sm text-muted">
            <ShieldCheck className="size-4 text-accent" /> Your role{" "}
            <Badge tone="accent">{role}</Badge>
          </div>
          <div className="flex flex-wrap items-center gap-2 text-sm text-muted">
            <Activity className="size-4 text-accent" /> Readiness{" "}
            <HealthBadge phase={health.ready.status} />
          </div>
          <div className="flex flex-wrap items-center gap-2 text-sm text-muted">
            Gateway version
            <span className="font-mono text-xs text-foreground">
              {health.info.data?.data.version ?? "—"}
            </span>
          </div>
        </div>
      </section>
      <div
        className={permissions(role).audit ? "grid gap-5 xl:grid-cols-[1.1fr_1fr]" : "grid gap-5"}
      >
        <section className="min-w-0 rounded-[var(--radius)] border border-line bg-surface">
          <header className="flex items-center justify-between gap-2 border-b border-line p-4">
            <h2 className="flex items-center gap-2 font-semibold">
              <Folders className="size-4 text-accent" /> Workspaces
            </h2>
            <TextLink href={`${base}/workspaces`}>View all</TextLink>
          </header>
          <div className={workspaces.data?.length ? "" : "p-4"}>
            {workspaces.isPending ? (
              <Loading label="Loading workspace preview" />
            ) : workspaces.isError ? (
              <ErrorNotice error={workspaces.error} retry={workspaces.refetch} />
            ) : workspaces.data.length === 0 ? (
              <Empty
                title="No workspaces yet"
                detail="Workspaces created in this organization will appear here."
              >
                {permissions(role).workspaceWrite && (
                  <TextLink href={`${base}/workspaces`}>Open workspaces</TextLink>
                )}
              </Empty>
            ) : (
              <ul className="divide-y divide-line">
                {workspaces.data.map((item) => (
                  <li key={item.id}>
                    <Link
                      href={`${base}/workspaces/${item.id}`}
                      className="flex items-center gap-3 px-4 py-3 hover:bg-raised"
                    >
                      <Box className="size-4 shrink-0 text-accent" />
                      <span className="min-w-0 flex-1">
                        <strong className="block truncate font-medium">{item.name}</strong>
                        <span className="block truncate text-xs text-muted">{item.slug}</span>
                      </span>
                      <ArrowUpRight className="size-4 text-muted" />
                    </Link>
                  </li>
                ))}
              </ul>
            )}
          </div>
        </section>
        {permissions(role).audit && (
          <section className="min-w-0 rounded-[var(--radius)] border border-line bg-surface">
            <header className="flex items-center justify-between gap-2 border-b border-line p-4">
              <h2 className="flex items-center gap-2 font-semibold">
                <History className="size-4 text-accent" /> Recent audit events
              </h2>
              <TextLink href={`${base}/audit`}>View logs</TextLink>
            </header>
            <div className={audit.data?.length ? "" : "p-4"}>
              {audit.isPending ? (
                <Loading label="Loading audit preview" />
              ) : audit.isError ? (
                <ErrorNotice error={audit.error} retry={audit.refetch} />
              ) : audit.data.length === 0 ? (
                <Empty
                  title="No audit events"
                  detail="Organization security activity will appear here."
                />
              ) : (
                <ul className="divide-y divide-line">
                  {audit.data.map((item) => (
                    <li key={item.id} className="flex items-center gap-3 px-4 py-3">
                      <span className="size-2 shrink-0 rounded-full bg-accent" aria-hidden="true" />
                      <span className="min-w-0 flex-1">
                        <strong className="block truncate font-medium">{item.event_type}</strong>
                        <time dateTime={item.occurred_at} className="text-xs text-muted">
                          {dateTime(item.occurred_at)}
                        </time>
                      </span>
                      <Badge tone={item.outcome === "success" ? "success" : "warning"}>
                        {item.outcome}
                      </Badge>
                    </li>
                  ))}
                </ul>
              )}
            </div>
          </section>
        )}
      </div>
    </>
  );
}
