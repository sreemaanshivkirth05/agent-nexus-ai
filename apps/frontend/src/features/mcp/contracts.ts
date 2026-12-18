import { z } from "zod";
import type { components } from "@/lib/api.generated";

type Schemas = components["schemas"];
const version = z.literal(1);
const time = z.iso.datetime({ offset: true });
const id = z.uuid();
const object = z.record(z.string(), z.json());
const serverId = z.enum(["analytics", "database", "document", "filesystem"]);
const failure = z.enum([
  "denied",
  "invalid_input",
  "unavailable",
  "timeout",
  "protocol",
  "tool",
  "schema_changed",
  "too_large",
  "cancelled",
  "budget",
]);
export const toolSchema = z.object({
  schema_version: version,
  name: z.string(),
  description: z.string(),
  input_schema: object,
  output_schema: object,
  fingerprint: z.string(),
  risk: z.enum(["read_only", "sensitive_read", "write", "destructive", "external_side_effect"]),
  enabled: z.boolean(),
}) satisfies z.ZodType<Schemas["ToolDefinition"]>;
export const serverSchema = z.object({
  schema_version: version,
  id: serverId,
  name: z.string(),
  description: z.string(),
  transport: z.enum(["streamable_http", "stdio"]),
  protocol: z.literal("2026-07-28"),
  status: z.enum([
    "available",
    "unavailable",
    "stale",
    "disabled",
    "not_configured",
    "not_observed",
    "not_implemented",
  ]),
  enabled: z.boolean(),
  observed_at: time.nullable(),
  discovered_at: time.nullable(),
  tools: z.array(toolSchema),
}) satisfies z.ZodType<Schemas["ServerDefinition"]>;
export const catalogSchema = z.object({
  schema_version: version,
  servers: z.array(serverSchema),
  planned: z.array(z.string()),
  can_manage: z.boolean(),
  can_invoke: z.boolean(),
}) satisfies z.ZodType<Schemas["Catalog"]>;
export const usageSchema = z.object({
  schema_version: version,
  id,
  server: serverId,
  tool: z.string(),
  fingerprint: z.string().nullable(),
  actor_id: id,
  execution_id: id.nullable(),
  request_id: id,
  occurred_at: time,
  duration_ms: z.number().int().nonnegative(),
  category: failure.nullable(),
}) satisfies z.ZodType<Schemas["Usage"]>;
export const invocationSchema = z.object({
  schema_version: version,
  usage: usageSchema,
  output: z
    .object({
      schema_version: version,
      data: object,
      evidence: z.array(
        z.object({ schema_version: version, source: z.string(), reference: z.string() }),
      ),
      warnings: z.array(z.string()),
    })
    .nullable(),
  error: z.object({ schema_version: version, category: failure, message: z.string() }).nullable(),
}) satisfies z.ZodType<Schemas["Invocation"]>;
export const datasetSchema = z.object({
  schema_version: version,
  id,
  name: z.string(),
  seed: z.number(),
  created_at: time,
}) satisfies z.ZodType<Schemas["Dataset"]>;
export const documentSchema = z.object({
  schema_version: version,
  id,
  filename: z.string(),
  size_bytes: z.number().int(),
  format: z.enum(["pdf", "docx", "txt", "csv", "xlsx"]),
  sha256: z.string(),
  created_at: time,
}) satisfies z.ZodType<Schemas["Document"]>;

export type Server = z.infer<typeof serverSchema>;
export type Tool = z.infer<typeof toolSchema>;
export type Invocation = z.infer<typeof invocationSchema>;
export type Catalog = z.infer<typeof catalogSchema>;
export type Location = { org: string; workspace: string };
export const label = (value: string) => value.replaceAll("_", " ");
export const workspacePath = ({ org, workspace }: Location) =>
  `/organizations/${org}/workspaces/${workspace}`;
export const pageBase = (location: Location) => `${workspacePath(location)}/mcp`;
export const apiBase = (location: Location) => `/api/v1${pageBase(location)}`;

const fields = z.record(z.string(), object);
export function schemaFields(schema: Tool["input_schema"]) {
  const properties = fields.safeParse(schema.properties);
  if (!properties.success) return null;
  const inputs = Object.entries(properties.data);
  return inputs.every(
    ([, field]) =>
      ["string", "integer", "number", "boolean"].includes(String(field.type)) ||
      (field.type === "array" &&
        z.object({ type: z.literal("number") }).safeParse(field.items).success),
  )
    ? inputs
    : null;
}

export function formArguments(data: FormData, schema: Tool["input_schema"]) {
  if (data.has("_json")) return object.parse(JSON.parse(String(data.get("_json"))));
  const args: Record<string, string | number | boolean | number[]> = {};
  for (const [key, field] of schemaFields(schema) ?? []) {
    const input = String(data.get(key) ?? "").trim();
    if (!input) continue;
    if (field.type === "array") {
      args[key] = input.split(",").map((item) => {
        if (!item.trim() || !Number.isFinite(Number(item)))
          throw new Error("Enter finite numbers.");
        return Number(item);
      });
    } else if (field.type === "number" || field.type === "integer") {
      const value = Number(input);
      if (!Number.isFinite(value) || (field.type === "integer" && !Number.isInteger(value))) {
        throw new Error("Enter a valid number.");
      }
      args[key] = value;
    } else args[key] = field.type === "boolean" ? input === "true" : input;
  }
  return args;
}
