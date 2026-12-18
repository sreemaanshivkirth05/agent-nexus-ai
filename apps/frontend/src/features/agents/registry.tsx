"use client";

import { useQuery } from "@tanstack/react-query";
import { GitBranch } from "lucide-react";
import { z } from "zod";
import { useSession } from "@/components/providers";
import { PageHeader } from "@/components/shell/page-header";
import { Protected } from "@/components/shell/shell";
import { Badge, ErrorNotice, Loading } from "@/components/ui/feedback";
import { agentSchema, modeLabel, runtimeSchema } from "./contracts";

export function useAgentRuntime() {
  const { session } = useSession();
  return useQuery({
    queryKey: ["system", "agent-runtime"],
    queryFn: async ({ signal }) =>
      (await session.call("/api/v1/agent-runtime", runtimeSchema, { signal })).data,
    refetchInterval: 4000,
  });
}

export function AgentStatus() {
  const runtime = useAgentRuntime();
  return (
    <article className="rounded-[var(--radius)] border border-line bg-surface p-5">
      <h2 className="flex items-center gap-2 font-semibold">
        <GitBranch className="size-4 text-accent" /> LangGraph worker
      </h2>
      {runtime.isPending ? (
        <p className="mt-3 text-muted">Checking worker status…</p>
      ) : runtime.isError ? (
        <div className="mt-3">
          <ErrorNotice error={runtime.error} retry={runtime.refetch} />
        </div>
      ) : (
        <div className="mt-3 grid gap-2">
          <div>
            <Badge tone={runtime.data.availability === "available" ? "success" : "neutral"}>
              {runtime.data.availability.replaceAll("_", " ")}
            </Badge>
          </div>
          <p className="text-sm text-muted">
            {modeLabel(runtime.data.provider)}
            {runtime.data.model_name ? ` · ${runtime.data.model_name}` : ""}
          </p>
          {runtime.data.provider === "ollama" && (
            <p className="text-sm text-muted">
              Local model {runtime.data.model_available ? "reachable" : "unavailable"}.
            </p>
          )}
        </div>
      )}
    </article>
  );
}

function Registry() {
  const { session } = useSession();
  const agents = useQuery({
    queryKey: ["system", "agents"],
    queryFn: async ({ signal }) =>
      (await session.call("/api/v1/agents", z.array(agentSchema), { signal })).data,
    refetchInterval: 4000,
  });
  return (
    <>
      <PageHeader
        title="Agent Registry"
        description="Implemented agents and the currently registered execution provider."
      />
      <AgentStatus />
      {agents.isPending ? (
        <Loading label="Loading agents" />
      ) : agents.isError ? (
        <ErrorNotice error={agents.error} retry={agents.refetch} />
      ) : (
        <div className="grid gap-4 sm:grid-cols-2">
          {agents.data.map((agent) => (
            <article
              key={agent.id}
              className="grid gap-3 rounded-[var(--radius)] border border-line bg-surface p-5"
            >
              <div className="flex flex-wrap items-center justify-between gap-2">
                <h2 className="text-lg font-semibold">{agent.name}</h2>
                <Badge>{agent.availability.replaceAll("_", " ")}</Badge>
              </div>
              <p className="text-muted">{agent.responsibilities}</p>
              <p className="text-xs text-muted">LangGraph · Implemented</p>
              <div className="flex flex-wrap gap-2">
                {agent.capabilities.map((capability) => (
                  <Badge key={capability} tone="accent">
                    {capability.replaceAll("_", " ")}
                  </Badge>
                ))}
              </div>
            </article>
          ))}
        </div>
      )}
      <p className="text-sm text-muted">
        OpenAI Agents SDK, Google ADK and Microsoft Agent Framework runtimes are not implemented.
      </p>
    </>
  );
}

export function AgentRegistry() {
  return (
    <Protected page="Agent Registry">
      <Registry />
    </Protected>
  );
}
