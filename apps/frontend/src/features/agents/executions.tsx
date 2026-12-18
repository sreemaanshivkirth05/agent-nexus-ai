"use client";

import { useQuery, useQueryClient } from "@tanstack/react-query";
import { ArrowRight, Clock3 } from "lucide-react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useRef, useState } from "react";
import { z } from "zod";
import { useSession } from "@/components/providers";
import { PageHeader, TextLink } from "@/components/shell/page-header";
import { Protected } from "@/components/shell/shell";
import { Button } from "@/components/ui/button";
import { Confirm } from "@/components/ui/dialog";
import { Badge, Copy, Empty, ErrorNotice, Loading } from "@/components/ui/feedback";
import { Field, Input, Select } from "@/components/ui/fields";
import { Pagination, PAGE_SIZE, pageQuery } from "@/components/ui/table";
import { workspaceSchema } from "@/lib/api";
import { tenantKey } from "@/lib/permissions";
import { dateTime, shortId } from "@/lib/utils";
import { accessQuery } from "@/features/organizations/queries";
import {
  type Execution,
  type Submission,
  cancellationSchema,
  canSubmit,
  duration,
  eventSchema,
  executionSchema,
  modeLabel,
  parseNumbers,
  states,
} from "./contracts";
import { useAgentRuntime } from "./registry";
import { useCatalog } from "@/features/mcp/common";
import { pageBase } from "@/features/mcp/contracts";

type Location = { org: string; workspace: string };
const runningStates = new Set(["queued", "running", "cancellation_requested"]);
const statusLabel = (state: string) =>
  state === "waiting_for_clarification" ? "Awaiting clarification" : state.replaceAll("_", " ");
const links = (location: Location) => {
  const page = `/organizations/${location.org}/workspaces/${location.workspace}/executions`;
  return { page, api: `/api/v1${page}` };
};

export function ExecutionScreen({
  location,
  view,
}: {
  location: Location;
  view: "task" | "history" | string;
}) {
  const title =
    view === "task"
      ? "Task Workspace"
      : view === "history"
        ? "Execution History"
        : "Execution Details";
  return (
    <Protected page={title} organizationId={location.org}>
      <AuthorizedExecution
        key={`${location.org}/${location.workspace}/${view}`}
        location={location}
        view={view}
        title={title}
      />
    </Protected>
  );
}

function AuthorizedExecution({
  location,
  view,
  title,
}: {
  location: Location;
  view: string;
  title: string;
}) {
  const { session } = useSession();
  const access = useQuery(accessQuery(session, location.org));
  const workspaceQuery = useQuery({
    enabled: access.isSuccess,
    queryKey: tenantKey(location.org, "workspace", location.workspace),
    queryFn: async ({ signal }) =>
      (
        await session.call(
          `/api/v1/organizations/${location.org}/workspaces/${location.workspace}`,
          workspaceSchema,
          { signal },
        )
      ).data,
  });
  if (access.isError) return <ErrorNotice error={access.error} retry={access.refetch} />;
  if (workspaceQuery.isError)
    return <ErrorNotice error={workspaceQuery.error} retry={workspaceQuery.refetch} />;
  if (!access.data || !workspaceQuery.data) return <Loading label="Verifying workspace access" />;
  return (
    <>
      <PageHeader
        title={title}
        description={workspaceQuery.data.name}
        action={
          <div className="flex gap-2">
            {view !== "task" && (
              <Button asChild variant="secondary">
                <Link href={links(location).page}>New task</Link>
              </Button>
            )}
            {view !== "history" && (
              <Button asChild variant="secondary">
                <Link href={`${links(location).page}/history`}>Execution history</Link>
              </Button>
            )}
          </div>
        }
      />
      {view === "task" ? (
        <TaskForm location={location} role={access.data.role} />
      ) : view === "history" ? (
        <History location={location} />
      ) : (
        <Details location={location} id={view} role={access.data.role} />
      )}
    </>
  );
}

function TaskForm({ location, role }: { location: Location; role: string }) {
  const runtime = useAgentRuntime();
  const catalog = useCatalog(location);
  const analytics = catalog.data?.servers.find((item) => item.id === "analytics");
  const numeric = analytics?.tools.find((item) => item.name === "calculate_numeric_summary");
  const { session } = useSession();
  const client = useQueryClient();
  const router = useRouter();
  const [objective, setObjective] = useState("");
  const [capability, setCapability] = useState<Submission["capability"]>("numeric_summary");
  const [numbers, setNumbers] = useState("");
  const [error, setError] = useState<unknown>(null);
  const [validation, setValidation] = useState("");
  const [busy, setBusy] = useState(false);
  const attempt = useRef<{ payload: string; key: string } | undefined>(undefined);
  if (!canSubmit(role))
    return (
      <Empty
        title="Read-only access"
        detail="Your role can inspect execution history but cannot submit tasks."
      />
    );
  const ready = runtime.data?.availability === "available" && runtime.data.model_available;
  return (
    <>
      {capability === "numeric_summary" && (
        <div className="rounded border border-line bg-surface p-3 text-sm">
          {numeric?.enabled
            ? `Analytics MCP · ${analytics?.status.replaceAll("_", " ")}. Example: calculate the total of 12, 18 and 24.`
            : "Numeric summaries require the approved Analytics MCP tool in this workspace."}{" "}
          <TextLink href={`${pageBase(location)}/registry`}>Tool Registry</TextLink>
        </div>
      )}
      {runtime.isError ? (
        <ErrorNotice error={runtime.error} retry={runtime.refetch} />
      ) : (
        <div className="flex flex-wrap items-center gap-3 rounded-md border border-line bg-surface p-4">
          <Badge tone={ready ? "success" : "neutral"}>
            {runtime.isPending ? "Checking worker" : ready ? "Ready" : "Unavailable"}
          </Badge>
          <p className="text-sm text-muted">
            {modeLabel(runtime.data?.provider ?? null)}
            {runtime.data?.model_name && ` · ${runtime.data.model_name}`}
          </p>
        </div>
      )}
      <form
        className="grid max-w-2xl gap-4 rounded-md border border-line bg-surface p-5"
        onSubmit={async (event) => {
          event.preventDefault();
          if (busy || !ready) return;
          setError(null);
          setValidation("");
          if (objective.trim().length < 3 || objective.trim().length > 2000) {
            setValidation("Enter an objective between 3 and 2,000 characters.");
            return;
          }
          let data: number[];
          try {
            data = capability === "numeric_summary" ? parseNumbers(numbers) : [];
          } catch (failure) {
            setValidation((failure as Error).message);
            return;
          }
          const submission = { objective: objective.trim(), capability, numbers: data };
          const payload = JSON.stringify(submission);
          if (attempt.current?.payload !== payload)
            attempt.current = { payload, key: crypto.randomUUID() };
          setBusy(true);
          try {
            const result = await session.call(links(location).api, executionSchema, {
              method: "POST",
              body: { ...submission, idempotency_key: attempt.current.key },
            });
            void client.invalidateQueries({
              queryKey: tenantKey(location.org, "executions", location.workspace),
            });
            router.push(`${links(location).page}/${result.data.id}`);
          } catch (failure) {
            setError(failure);
          } finally {
            setBusy(false);
          }
        }}
      >
        <Field id="objective" label="Task objective">
          <textarea
            id="objective"
            className="min-h-28 w-full rounded-md border border-line bg-background p-3"
            maxLength={2000}
            value={objective}
            onChange={(event) => setObjective(event.target.value)}
          />
        </Field>
        <Field id="capability" label="Capability">
          <Select
            id="capability"
            value={capability}
            onChange={(event) => setCapability(event.target.value as Submission["capability"])}
          >
            <option value="numeric_summary">Numeric summary</option>
            <option value="workspace_context">Workspace context</option>
          </Select>
        </Field>
        {capability === "numeric_summary" && (
          <Field id="numbers" label="Numbers, comma separated">
            <Input
              id="numbers"
              value={numbers}
              onChange={(event) => setNumbers(event.target.value)}
              maxLength={1800}
              placeholder="12, 18, 24"
            />
          </Field>
        )}
        <p className="text-xs text-muted">
          Tools can access only supplied numbers and this workspace’s authorized metadata.
        </p>
        {validation && (
          <p role="alert" className="text-sm text-danger">
            {validation}
          </p>
        )}
        {error !== null && <ErrorNotice error={error} />}
        <Button type="submit" disabled={busy || !ready} className="w-fit">
          {busy ? "Submitting…" : "Submit execution"}
        </Button>
      </form>
    </>
  );
}

function History({ location }: { location: Location }) {
  const { session } = useSession();
  const [offset, setOffset] = useState(0);
  const [state, setState] = useState("");
  const data = useQuery({
    queryKey: tenantKey(location.org, "executions", location.workspace, offset, state),
    queryFn: async ({ signal }) =>
      (
        await session.call(
          links(location).api +
            pageQuery(offset) +
            (state ? `&state=${encodeURIComponent(state)}` : ""),
          z.array(executionSchema),
          { signal },
        )
      ).data,
  });
  return (
    <>
      <div className="max-w-xs">
        <Field id="execution-filter" label="Execution status">
          <Select
            id="execution-filter"
            value={state}
            onChange={(event) => {
              setState(event.target.value);
              setOffset(0);
            }}
          >
            <option value="">All statuses</option>
            {states.map((value) => (
              <option value={value} key={value}>
                {statusLabel(value)}
              </option>
            ))}
          </Select>
        </Field>
      </div>
      {data.isPending ? (
        <Loading label="Loading execution history" />
      ) : data.isError ? (
        <ErrorNotice error={data.error} retry={data.refetch} />
      ) : (
        <>
          {!data.data.length ? (
            <Empty title="No matching executions" detail="Newly submitted tasks appear here." />
          ) : (
            <div className="overflow-x-auto rounded-md border border-line bg-surface">
              <table className="w-full text-left">
                <caption className="sr-only">Workspace executions</caption>
                <thead className="bg-raised text-muted">
                  <tr>
                    {["Task", "Status", "Mode", "Requested by", "Created", "Duration"].map(
                      (label) => (
                        <th className="p-3" key={label} scope="col">
                          {label}
                        </th>
                      ),
                    )}
                  </tr>
                </thead>
                <tbody className="divide-y divide-line">
                  {data.data.slice(0, PAGE_SIZE).map((run) => (
                    <tr key={run.id}>
                      <td className="min-w-44 p-3">
                        <TextLink href={`${links(location).page}/${run.id}`}>
                          {run.objective}
                        </TextLink>
                      </td>
                      <td className="p-3">
                        <Badge>{statusLabel(run.state)}</Badge>
                      </td>
                      <td className="p-3 text-muted">{modeLabel(run.provider)}</td>
                      <td className="p-3 font-mono text-xs" title={run.actor_id}>
                        {shortId(run.actor_id)}
                      </td>
                      <td className="p-3 text-muted">{dateTime(run.created_at)}</td>
                      <td className="p-3 text-muted">
                        {duration(run.started_at, run.finished_at)}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
          <Pagination offset={offset} hasNext={data.data.length > PAGE_SIZE} change={setOffset} />
        </>
      )}
    </>
  );
}

function Details({ location, id, role }: { location: Location; id: string; role: string }) {
  const { session, state } = useSession();
  const client = useQueryClient();
  const path = `${links(location).api}/${id}`;
  const key = tenantKey(location.org, "execution", location.workspace, id);
  const run = useQuery({
    queryKey: key,
    queryFn: async ({ signal }) => (await session.call(path, executionSchema, { signal })).data,
    refetchInterval: (query) =>
      query.state.data && !runningStates.has(query.state.data.state) ? false : 1200,
  });
  const events = useQuery({
    queryKey: [...key, "events"],
    enabled: run.isSuccess,
    queryFn: async ({ signal }) => {
      const result: z.infer<typeof eventSchema>[] = [];
      let after = 0;
      for (let page = 0; page < 4; page++) {
        const slice = (
          await session.call(`${path}/events?after=${after}&limit=100`, z.array(eventSchema), {
            signal,
          })
        ).data;
        result.push(...slice);
        if (slice.length < 100) break;
        after = slice[slice.length - 1].id;
      }
      return result;
    },
    refetchInterval: (query) =>
      query.state.data?.some((item) => item.kind === "finished") ||
      run.data?.state === "waiting_for_clarification"
        ? false
        : 1200,
  });
  if (run.isPending) return <Loading label="Loading execution" />;
  if (run.isError) return <ErrorNotice error={run.error} retry={run.refetch} />;
  const owner = state.phase === "authenticated" && state.user.user_id === run.data.actor_id;
  const cancel =
    canSubmit(role) &&
    (owner || role === "owner" || role === "admin") &&
    ["queued", "running", "waiting_for_clarification"].includes(run.data.state);
  const refresh = async () => {
    await client.invalidateQueries({ queryKey: key });
    await client.invalidateQueries({
      queryKey: tenantKey(location.org, "executions", location.workspace),
    });
  };
  return (
    <>
      <section className="grid gap-4 rounded-md border border-line bg-surface p-5">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <h2 className="text-lg font-semibold">{run.data.objective}</h2>
          <Badge tone={run.data.state === "completed" ? "success" : "accent"}>
            {statusLabel(run.data.state)}
          </Badge>
        </div>
        <p className="text-sm text-muted">{modeLabel(run.data.provider)}</p>
        <dl className="grid gap-2 text-sm sm:grid-cols-2">
          <div>
            <dt className="text-muted">Execution ID</dt>
            <dd className="flex items-center gap-1">
              <code className="break-all">{id}</code>
              <Copy value={id} label="Copy execution ID" />
            </dd>
          </div>
          <div>
            <dt className="text-muted">Request ID</dt>
            <dd className="flex items-center gap-1">
              <code className="break-all">{run.data.request_id}</code>
              <Copy value={run.data.request_id} label="Copy request ID" />
            </dd>
          </div>
          <div>
            <dt className="text-muted">Started</dt>
            <dd>{run.data.started_at ? dateTime(run.data.started_at) : "—"}</dd>
          </div>
          <div>
            <dt className="text-muted">Finished</dt>
            <dd>
              {run.data.finished_at ? dateTime(run.data.finished_at) : "—"} ·{" "}
              {duration(run.data.started_at, run.data.finished_at)}
            </dd>
          </div>
        </dl>
        {cancel && (
          <div>
            <Confirm
              trigger={<Button variant="danger">Cancel execution</Button>}
              title="Cancel execution"
              description="Stops further work. Completed items may be retained."
              label="Confirm cancellation"
              action={async () => {
                await session.call(`${path}/cancel`, cancellationSchema, { method: "POST" });
                await refresh();
              }}
            />
          </div>
        )}
      </section>
      {owner && run.data.state === "waiting_for_clarification" && (
        <ClarificationForm path={path} refresh={refresh} />
      )}
      <PlanResult run={run.data} />
      <section className="grid gap-3">
        <h2 className="flex items-center gap-2 text-lg font-semibold">
          <Clock3 className="size-4 text-accent" /> Execution events
        </h2>
        <p className="text-sm text-muted">
          Ordered updates refresh automatically while this run is active.
        </p>
        {events.isPending ? (
          <Loading label="Loading execution events" />
        ) : events.isError ? (
          <ErrorNotice error={events.error} retry={events.refetch} />
        ) : (
          <ol
            aria-label="Execution events"
            className="divide-y divide-line rounded-md border border-line bg-surface"
          >
            {events.data.map((item) => (
              <li key={item.id} className="grid gap-1 p-3 sm:grid-cols-[10rem_1fr_auto]">
                <strong className="text-sm capitalize">{item.kind.replaceAll("_", " ")}</strong>
                <span className="text-sm text-muted">
                  {item.summary}
                  {item.mcp_tool &&
                    ` · MCP ${item.mcp_server} / ${item.mcp_tool} · Streamable HTTP`}
                  {item.step_id && ` · ${item.step_id}`}
                </span>
                <time className="text-xs text-muted" dateTime={item.occurred_at}>
                  {dateTime(item.occurred_at)}
                </time>
              </li>
            ))}
          </ol>
        )}
      </section>
    </>
  );
}

function ClarificationForm({ path, refresh }: { path: string; refresh: () => Promise<void> }) {
  const { session } = useSession();
  const [response, setResponse] = useState("");
  const [numbers, setNumbers] = useState("");
  const [error, setError] = useState<unknown>(null);
  const [validation, setValidation] = useState("");
  const [pending, setPending] = useState(false);
  return (
    <form
      className="grid gap-3 rounded-md border border-line bg-surface p-4"
      onSubmit={async (event) => {
        event.preventDefault();
        if (!response.trim() || pending) return;
        setError(null);
        setValidation("");
        setPending(true);
        try {
          let parsed: number[];
          try {
            parsed = parseNumbers(numbers);
          } catch (failure) {
            setValidation((failure as Error).message);
            return;
          }
          await session.call(`${path}/clarification`, executionSchema, {
            method: "POST",
            body: { response: response.trim(), numbers: parsed },
          });
          await refresh();
        } catch (failure) {
          setError(failure);
        } finally {
          setPending(false);
        }
      }}
    >
      <Field id="clarification" label="Clarification">
        <Input
          id="clarification"
          value={response}
          required
          maxLength={240}
          onChange={(event) => setResponse(event.target.value)}
        />
      </Field>
      <Field id="clarification-numbers" label="Additional numbers">
        <Input
          id="clarification-numbers"
          value={numbers}
          maxLength={1800}
          onChange={(event) => setNumbers(event.target.value)}
        />
      </Field>
      {validation && (
        <p role="alert" className="text-danger">
          {validation}
        </p>
      )}
      {error !== null && <ErrorNotice error={error} />}
      <Button type="submit" disabled={pending} className="w-fit">
        Resume execution
      </Button>
    </form>
  );
}

function PlanResult({ run }: { run: Execution }) {
  if (!run.result)
    return (
      <Empty
        title="Results are not available yet"
        detail="Execution events record progress as work runs."
      />
    );
  const { plan, tools, usage, review, limitation } = run.result;
  return (
    <section className="grid gap-5 rounded-md border border-line bg-surface p-5">
      <h2 className="text-lg font-semibold">Validated plan and results</h2>
      {plan && (
        <>
          <p className="text-muted">{plan.objective_summary}</p>
          {plan.assumptions.length > 0 && (
            <p className="text-sm text-muted">Assumptions: {plan.assumptions.join("; ")}</p>
          )}
          <div aria-label="Plan dependency diagram" className="grid gap-2 sm:grid-cols-2">
            {plan.steps.map((step) => (
              <div key={step.id} className="rounded border border-line bg-background p-3 text-sm">
                <p className="flex flex-wrap items-center gap-2 text-muted">
                  {step.dependencies.length
                    ? step.dependencies.map((dependency) => dependency.step_id).join(", ")
                    : "Start"}
                  <ArrowRight aria-hidden="true" className="size-3" />
                  <strong className="text-accent">{step.id}</strong>
                </p>
                <p className="mt-1">{step.expected_output}</p>
              </div>
            ))}
          </div>
          <ul aria-label="Plan step list" className="grid gap-2">
            {plan.steps.map((step) => {
              const output = tools.find((item) => item.step_id === step.id);
              return (
                <li key={step.id} className="rounded border border-line p-3">
                  <div className="mb-1 flex flex-wrap items-center gap-2">
                    <strong>{step.id}</strong>
                    <Badge>{output?.status ?? "pending"}</Badge>
                    <span className="text-xs text-muted">Task Router</span>
                  </div>
                  {output?.numeric && (
                    <p className="text-sm">
                      Count {output.numeric.count} · Total {output.numeric.total} · Mean{" "}
                      {output.numeric.mean}
                      {" · "}Min {output.numeric.minimum} · Max {output.numeric.maximum}
                    </p>
                  )}
                  {output?.workspace && (
                    <p className="text-sm">
                      {output.workspace.name} · {output.workspace.slug}
                    </p>
                  )}
                  {output?.mcp_tool && (
                    <p className="text-sm text-muted">
                      MCP {output.mcp_server} · {output.mcp_tool} · {output.mcp_duration_ms} ms
                      {output.error ? ` · ${output.error.code.replaceAll("_", " ")}` : ""}
                    </p>
                  )}
                  {output?.error && <p className="text-sm text-danger">{output.error.message}</p>}
                </li>
              );
            })}
          </ul>
          {plan.unavailable.map((item, index) => (
            <p key={index} className="text-warning">
              {item}
            </p>
          ))}
        </>
      )}
      <div className="grid gap-2 border-t border-line pt-3">
        <h3 className="font-semibold">Quality Reviewer · {statusLabel(review.status)}</h3>
        {[...review.issues, ...review.limitations, ...(limitation ? [limitation] : [])].map(
          (issue, index) => (
            <p key={index} className="text-sm text-muted">
              {issue}
            </p>
          ),
        )}
        {review.evidence.length > 0 && (
          <p className="text-sm text-muted">
            Evidence:{" "}
            {review.evidence
              .map((item) => `${item.reference} (${item.source.replaceAll("_", " ")})`)
              .join(", ")}
          </p>
        )}
        <p className="text-sm text-muted">
          {modeLabel(usage.provider)} · Model calls {usage.calls}
          {usage.model_name && ` · ${usage.model_name}`}
          {usage.input_tokens === null || usage.output_tokens === null
            ? " · Token usage not reported"
            : ` · Input tokens ${usage.input_tokens} · Output tokens ${usage.output_tokens}`}
        </p>
      </div>
    </section>
  );
}
