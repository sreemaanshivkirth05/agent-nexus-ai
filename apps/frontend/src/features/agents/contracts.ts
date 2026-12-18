import { z } from "zod";
import type { components } from "@/lib/api.generated";

type Schemas = components["schemas"];
export type Submission = Schemas["TaskSubmission"];
const text = z.string();
const time = z.iso.datetime({ offset: true });
const uuid = z.uuid();
const provider = z.enum(["deterministic", "ollama", "unavailable"]);
const availability = z.enum(["available", "unavailable", "not_configured", "not_implemented"]);
const capability = z.enum(["numeric_summary", "workspace_context"]);
const schema_version = z.literal(1);
export const states = [
  "queued",
  "running",
  "waiting_for_clarification",
  "cancellation_requested",
  "cancelled",
  "completed",
  "partially_completed",
  "failed",
] as const;

export const runtimeSchema = z.object({
  schema_version,
  availability,
  provider: provider.nullable(),
  model_name: text.nullable(),
  model_available: z.boolean(),
  checked_at: time.nullable(),
}) satisfies z.ZodType<Schemas["RuntimeStatus"]>;

export const agentSchema = z.object({
  schema_version,
  id: z.enum(["supervisor", "planner", "router", "reviewer"]),
  name: text,
  framework: z.literal("langgraph"),
  responsibilities: text,
  capabilities: z.array(capability),
  availability,
  provider: provider.nullable(),
}) satisfies z.ZodType<Schemas["AgentIdentity"]>;

const tool = z.object({
  schema_version,
  step_id: text,
  status: z.enum(["completed", "failed", "blocked", "cancelled"]),
  numeric: z
    .object({
      schema_version,
      count: z.number(),
      total: z.number(),
      mean: z.number(),
      minimum: z.number(),
      maximum: z.number(),
    })
    .nullable(),
  workspace: z.object({ schema_version, id: uuid, name: text, slug: text }).nullable(),
  error: z.object({ schema_version, code: text, message: text }).nullable(),
  mcp_server: z.literal("analytics").nullish(),
  mcp_tool: z.literal("calculate_numeric_summary").nullish(),
  mcp_duration_ms: z.number().int().nullish(),
  mcp_invocation_id: uuid.nullish(),
});
const plan = z.object({
  schema_version,
  objective_summary: text,
  assumptions: z.array(text),
  unavailable: z.array(text),
  complexity: z.enum(["low", "medium", "high"]),
  clarification: text.nullable(),
  steps: z.array(
    z.object({
      schema_version,
      id: text,
      capability,
      expected_output: text,
      dependencies: z.array(z.object({ schema_version, step_id: text })),
    }),
  ),
});
const result = z.object({
  schema_version,
  plan: plan.nullable(),
  tools: z.array(tool),
  limitation: text.nullable(),
  review: z.object({
    schema_version,
    status: z.enum(["pass", "revision_required", "incomplete"]),
    issues: z.array(text),
    limitations: z.array(text),
    revisions: z.array(text),
    evidence: z.array(
      z.object({
        schema_version,
        source: z.enum(["submitted_numbers", "authorized_workspace"]),
        reference: text,
      }),
    ),
  }),
  usage: z.object({
    schema_version,
    provider,
    model_name: text.nullable(),
    calls: z.number(),
    input_tokens: z.number().nullable(),
    output_tokens: z.number().nullable(),
  }),
});
export const executionSchema = z.object({
  schema_version,
  id: uuid,
  organization_id: uuid,
  workspace_id: uuid,
  actor_id: uuid,
  request_id: uuid,
  objective: text,
  state: z.enum(states),
  provider,
  created_at: time,
  updated_at: time,
  started_at: time.nullable(),
  finished_at: time.nullable(),
  result: result.nullable(),
}) satisfies z.ZodType<Schemas["ExecutionView"]>;
export const cancellationSchema = z.object({
  schema_version,
  execution_id: uuid,
  state: z.enum(states),
}) satisfies z.ZodType<Schemas["Cancellation"]>;
export const eventSchema = z.object({
  schema_version,
  id: z.number().int(),
  occurred_at: time,
  kind: z.enum([
    "queued",
    "started",
    "plan_created",
    "plan_validated",
    "step_started",
    "step_completed",
    "step_failed",
    "retry_scheduled",
    "review_started",
    "review_completed",
    "clarification_required",
    "clarification_received",
    "cancellation_requested",
    "finished",
  ]),
  summary: text,
  step_id: text.nullable(),
  mcp_server: z.literal("analytics").nullish(),
  mcp_tool: z.literal("calculate_numeric_summary").nullish(),
  mcp_transport: z.literal("streamable_http").nullish(),
}) satisfies z.ZodType<Schemas["ExecutionEvent"]>;

export type Execution = z.infer<typeof executionSchema>;

export function modeLabel(mode: z.infer<typeof provider> | null) {
  if (mode === "deterministic") return "Deterministic test mode";
  if (mode === "ollama") return "Local Ollama inference";
  return "No provider configured";
}

export const canSubmit = (role: string) => ["owner", "admin", "member"].includes(role);
export const duration = (started: string | null, finished: string | null) =>
  started && finished
    ? `${((Date.parse(finished) - Date.parse(started)) / 1000).toFixed(2)} s`
    : "—";

export function parseNumbers(input: string) {
  if (!input.trim()) return [];
  const values = input.split(",").map((chunk) => {
    const number = chunk.trim();
    if (!/^[+-]?(?:\d+(?:\.\d*)?|\.\d+)(?:e[+-]?\d+)?$/i.test(number)) return NaN;
    return Number(number);
  });
  if (
    values.length > 64 ||
    values.some((value) => !Number.isFinite(value) || Math.abs(value) > 1e9)
  ) {
    throw new Error("Enter up to 64 comma-separated numbers between −1 billion and 1 billion.");
  }
  return values;
}
