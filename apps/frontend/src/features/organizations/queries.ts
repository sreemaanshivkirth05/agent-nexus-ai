import { z } from "zod";
import { memberSchema, membershipSchema, organizationSchema, workspaceSchema } from "@/lib/api";
import type { Session } from "@/lib/session";
import { tenantKey } from "@/lib/permissions";

export const organizationsKey = ["account", "organizations"] as const;

export async function listOrganizations(session: Session, signal?: AbortSignal) {
  const result = [];
  for (let offset = 0; offset <= 10_000; offset += 100) {
    const page = (
      await session.call(
        `/api/v1/organizations?limit=100&offset=${offset}`,
        z.array(organizationSchema),
        { signal },
      )
    ).data;
    result.push(...page);
    if (page.length < 100) break;
  }
  return result;
}

export function accessQuery(session: Session, org: string) {
  return {
    queryKey: tenantKey(org, "access"),
    queryFn: async ({ signal }: { signal: AbortSignal }) =>
      (await session.call(`/api/v1/organizations/${org}/access`, membershipSchema, { signal }))
        .data,
    refetchInterval: 20_000,
  };
}

export function organizationQuery(session: Session, org: string) {
  return {
    queryKey: tenantKey(org, "organization"),
    queryFn: async ({ signal }: { signal: AbortSignal }) =>
      (await session.call(`/api/v1/organizations/${org}`, organizationSchema, { signal })).data,
  };
}

export function workspacePreview(session: Session, org: string) {
  return {
    queryKey: tenantKey(org, "workspaces", "preview"),
    queryFn: async ({ signal }: { signal: AbortSignal }) =>
      (
        await session.call(
          `/api/v1/organizations/${org}/workspaces?limit=5`,
          z.array(workspaceSchema),
          { signal },
        )
      ).data,
  };
}

export function memberList(session: Session, org: string, page: string) {
  return {
    queryKey: tenantKey(org, "members", page),
    queryFn: async ({ signal }: { signal: AbortSignal }) =>
      (
        await session.call(`/api/v1/organizations/${org}/members${page}`, z.array(memberSchema), {
          signal,
        })
      ).data,
  };
}
