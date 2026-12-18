"use client";

import { McpHealth } from "@/features/mcp/common";

import { useQuery } from "@tanstack/react-query";
import { Activity, Database, Server } from "lucide-react";
import { useSyncExternalStore } from "react";
import { useSession } from "@/components/providers";
import { PageHeader } from "@/components/shell/page-header";
import { Protected } from "@/components/shell/shell";
import { Button } from "@/components/ui/button";
import { Badge, Copy, ErrorNotice } from "@/components/ui/feedback";
import { ApiError, healthSchema, infoSchema } from "@/lib/api";
import { dateTime } from "@/lib/utils";
import { AgentStatus } from "@/features/agents/registry";

export function useHealth() {
  const { session } = useSession();
  const options = { staleTime: 10_000, refetchInterval: 20_000, networkMode: "always" as const };
  const info = useQuery({
    ...options,
    queryKey: ["system", "info"],
    queryFn: ({ signal }) =>
      session.call("/api/v1/info", infoSchema, { authenticated: false, signal }),
  });
  const live = useQuery({
    ...options,
    queryKey: ["system", "live"],
    queryFn: ({ signal }) =>
      session.call("/health/live", healthSchema, { authenticated: false, signal }),
  });
  const ready = useQuery({
    ...options,
    queryKey: ["system", "ready"],
    queryFn: ({ signal }) =>
      session.call("/health/ready", healthSchema, { authenticated: false, signal }),
  });
  return { info, live, ready };
}

export function HealthBadge({ phase }: { phase: "pending" | "error" | "success" }) {
  return (
    <Badge tone={phase === "success" ? "success" : phase === "error" ? "danger" : "neutral"}>
      <span className="size-1.5 rounded-full bg-current" aria-hidden="true" />
      {phase === "success" ? "Healthy" : phase === "error" ? "Unavailable" : "Checking"}
    </Badge>
  );
}

function Probe({
  kind,
  probe,
  online,
}: {
  kind: "Liveness" | "Readiness";
  probe: ReturnType<typeof useHealth>["live"];
  online: boolean;
}) {
  const id = probe.error instanceof ApiError ? probe.error.requestId : probe.data?.requestId;
  return (
    <article className="rounded-[var(--radius)] border border-line bg-surface p-5">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <h2 className="flex items-center gap-2 font-semibold">
          <Activity className="size-4 text-accent" /> Gateway {kind.toLowerCase()}
        </h2>
        <HealthBadge phase={online ? probe.status : "error"} />
      </div>
      <p className="mt-3 text-sm text-muted">
        Last successful check:{" "}
        {probe.dataUpdatedAt > 0 ? dateTime(new Date(probe.dataUpdatedAt).toISOString()) : "—"}
      </p>
      {id && (
        <div className="mt-2 flex flex-wrap items-center gap-2 text-xs text-muted">
          <code className="break-all">{id}</code>
          <Copy label={`Copy ${kind.toLowerCase()} request ID`} value={id} />
        </div>
      )}
    </article>
  );
}

function Status() {
  const { info, live, ready } = useHealth();
  const online = useSyncExternalStore(
    subscribeNetwork,
    () => navigator.onLine,
    () => true,
  );
  const mode = info.data?.data.database_mode;
  return (
    <>
      <PageHeader
        title="System Health"
        description="Gateway status and its configured database dependency."
        action={
          <Button
            variant="secondary"
            onClick={() => {
              void info.refetch();
              void live.refetch();
              void ready.refetch();
            }}
          >
            Check now
          </Button>
        }
      />
      {!online && (
        <p
          role="status"
          className="rounded-[var(--radius)] border border-warning/35 bg-warning/5 p-4 text-warning"
        >
          Browser offline. The gateway cannot be reached from this browser.
        </p>
      )}
      <div className="grid gap-4 lg:grid-cols-2">
        <AgentStatus />
        <McpHealth />
        <Probe kind="Liveness" probe={live} online={online} />
        <Probe kind="Readiness" probe={ready} online={online} />
        <article className="rounded-[var(--radius)] border border-line bg-surface p-5">
          <h2 className="flex items-center gap-2 font-semibold">
            <Database className="size-4 text-accent" /> Database
          </h2>
          <p className="mt-3 text-muted">
            {mode === "postgresql"
              ? "PostgreSQL mode"
              : mode === "standalone"
                ? "Standalone mode"
                : info.isPending
                  ? "Checking configuration"
                  : "Configuration unavailable"}
          </p>
          <p className="mt-2 text-sm text-muted">
            {mode === "postgresql"
              ? "Connectivity is included in gateway readiness. A failed readiness check does not identify which requirement failed."
              : mode === "standalone"
                ? "Database not configured."
                : "Database connectivity is unknown."}
          </p>
        </article>
        <article className="rounded-[var(--radius)] border border-line bg-surface p-5">
          <h2 className="mb-3 flex items-center gap-2 font-semibold">
            <Server className="size-4 text-accent" /> Application
          </h2>
          {info.isError ? (
            <ErrorNotice error={info.error} retry={info.refetch} />
          ) : (
            <p className="text-muted">
              {info.data
                ? `${info.data.data.name} · v${info.data.data.version}`
                : "Checking application information…"}
            </p>
          )}
        </article>
      </div>
    </>
  );
}

function subscribeNetwork(changed: () => void) {
  window.addEventListener("online", changed);
  window.addEventListener("offline", changed);
  return () => {
    window.removeEventListener("online", changed);
    window.removeEventListener("offline", changed);
  };
}

export function SystemHealthPage() {
  return (
    <Protected page="System Health">
      <Status />
    </Protected>
  );
}
