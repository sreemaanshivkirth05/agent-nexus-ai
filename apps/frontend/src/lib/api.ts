import { z } from "zod";
import type {
  AccessResponse,
  AuditEvent,
  DevelopmentInvitation,
  Health,
  Info,
  Invitation,
  Member,
  Membership,
  Organization,
  Principal,
  SessionView,
  Workspace,
} from "./contracts";

const fallback = "http://127.0.0.1:8000";
const endpoint = new URL(process.env.NEXT_PUBLIC_API_BASE_URL ?? fallback);
if (!["http:", "https:"].includes(endpoint.protocol) || endpoint.username || endpoint.password) {
  throw new Error("Configure a public HTTP(S) gateway URL.");
}

const messages: Record<number, string> = {
  400: "The gateway could not process this request.",
  401: "Your credentials or session could not be verified.",
  403: "You do not have permission to do this.",
  404: "This resource is unavailable or you do not have access.",
  409: "This change conflicts with existing data or the current state.",
  413: "This request is too large.",
  415: "This upload format is unsupported.",
  422: "Check the submitted fields and try again.",
  429: "Too many attempts. Wait before trying again.",
  500: "The gateway could not complete this request.",
  503: "The gateway or a required service is unavailable.",
};

const errorBody = z.object({ error: z.object({ request_id: z.uuid() }) });

export class ApiError extends Error {
  constructor(
    public readonly status: number,
    public readonly requestId?: string,
    public readonly retryAfter?: number,
    detail?: string,
  ) {
    super(detail ?? messages[status] ?? "The gateway returned an unexpected response.");
    this.name = "ApiError";
  }
}

export function normalizeError(status: number, headers: Headers, value?: unknown) {
  const fromHeader = z.uuid().safeParse(headers.get("X-Request-ID"));
  const fromBody = errorBody.safeParse(value);
  const delay = Number(headers.get("Retry-After"));
  return new ApiError(
    status,
    fromHeader.success ? fromHeader.data : fromBody.data?.error.request_id,
    Number.isInteger(delay) && delay > 0 ? delay : undefined,
  );
}

export type ApiOptions = {
  method?: "GET" | "POST" | "PATCH" | "DELETE";
  body?: unknown;
  rawBody?: Blob;
  signal?: AbortSignal;
  browser?: boolean;
  authenticated?: boolean;
};

export type Result<T> = { data: T; requestId?: string };

export async function request<T>(
  path: string,
  schema: z.ZodType<T>,
  options: ApiOptions = {},
  token?: string,
): Promise<Result<T>> {
  if (!path.startsWith("/") || path.startsWith("//")) throw new Error("Invalid gateway path.");
  const url = new URL(path, endpoint);
  if (url.origin !== endpoint.origin) throw new Error("Invalid gateway origin.");
  const headers = new Headers({ Accept: "application/json" });
  if (options.rawBody) headers.set("Content-Type", "application/octet-stream");
  else if (options.body !== undefined) headers.set("Content-Type", "application/json");
  if (options.browser) headers.set("X-Nexus-CSRF", "1");
  if (token) headers.set("Authorization", `Bearer ${token}`);
  const timeout = AbortSignal.timeout(options.rawBody ? 16000 : 12000);
  const signal = options.signal ? AbortSignal.any([timeout, options.signal]) : timeout;
  let response: Response;
  try {
    response = await fetch(url, {
      method: options.method ?? "GET",
      headers,
      signal,
      credentials: options.browser ? "include" : "omit",
      cache: "no-store",
      redirect: "error",
      body:
        options.rawBody ?? (options.body === undefined ? undefined : JSON.stringify(options.body)),
    });
  } catch (error) {
    if (options.signal?.aborted) throw error;
    throw new ApiError(
      0,
      undefined,
      undefined,
      timeout.aborted ? "The gateway took too long to respond." : "Could not reach the gateway.",
    );
  }
  const value: unknown =
    response.status === 204 ? undefined : await response.json().catch(() => undefined);
  if (!response.ok) throw normalizeError(response.status, response.headers, value);
  const id = z.uuid().safeParse(response.headers.get("X-Request-ID"));
  const result = schema.safeParse(value);
  if (!result.success) throw new ApiError(-1, id.data);
  return { data: result.data, requestId: id.data };
}

const stamp = z.iso.datetime({ offset: true });
const ids = z.uuid();
const role = z.enum(["owner", "admin", "member", "viewer"]);
const assigned = z.enum(["admin", "member", "viewer"]);

export const accessSchema = z.object({
  access_token: z.string().min(1),
  token_type: z.literal("bearer"),
  expires_in: z.number().int(),
}) satisfies z.ZodType<AccessResponse>;
export const principalSchema = z.object({
  user_id: ids,
  session_id: ids,
  username: z.string(),
}) satisfies z.ZodType<Principal>;
export const organizationSchema = z.object({
  id: ids,
  slug: z.string(),
  name: z.string(),
  created_at: stamp,
}) satisfies z.ZodType<Organization>;
export const membershipSchema = z.object({ role }) satisfies z.ZodType<Membership>;
export const workspaceSchema = organizationSchema.extend({
  organization_id: ids,
}) satisfies z.ZodType<Workspace>;
export const memberSchema = z.object({
  user_id: ids,
  role,
  active: z.boolean(),
  created_at: stamp,
}) satisfies z.ZodType<Member>;
const invitationFields = {
  id: ids,
  intended_user_id: ids,
  role: assigned,
  expires_at: stamp,
};
export const invitationSchema = z.object({
  ...invitationFields,
  status: z.enum(["pending", "expired", "accepted", "revoked"]),
}) satisfies z.ZodType<Invitation>;
export const developmentInvitationSchema = z.object({
  ...invitationFields,
  development_token: z.string().min(1),
}) satisfies z.ZodType<DevelopmentInvitation>;
export const auditSchema = z.object({
  id: ids,
  event_type: z.string(),
  occurred_at: stamp,
  actor_id: ids.nullable(),
  organization_id: ids,
  target_id: ids.nullable(),
  outcome: z.enum(["success", "denied"]),
  request_id: ids,
  metadata: z.record(z.string(), z.unknown()),
}) satisfies z.ZodType<AuditEvent>;
export const sessionSchema = z.object({
  id: ids,
  created_at: stamp,
  expires_at: stamp,
  current: z.boolean(),
}) satisfies z.ZodType<SessionView>;
export const infoSchema = z.object({
  name: z.string(),
  version: z.string(),
  api_version: z.literal("v1"),
  service: z.literal("gateway"),
  database_mode: z.enum(["standalone", "postgresql"]),
}) satisfies z.ZodType<Info>;
export const healthSchema = z.object({
  service: z.literal("gateway"),
  status: z.enum(["alive", "ready"]),
}) satisfies z.ZodType<Health>;
export const emptySchema = z.undefined();
