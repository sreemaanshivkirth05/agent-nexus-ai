import type { Role } from "./contracts";

export function permissions(role: Role) {
  const leadership = role === "admin" || role === "owner";
  return {
    settings: leadership,
    members: leadership,
    invitations: leadership,
    audit: leadership,
    workspaceWrite: role !== "viewer",
    transfer: role === "owner",
    leave: role !== "owner",
  };
}

export function assignable(role: Role) {
  if (role === "owner") return ["admin", "member", "viewer"] as const;
  if (role === "admin") return ["member", "viewer"] as const;
  return [] as const;
}

export function tenantKey(organizationId: string, ...parts: (string | number)[]) {
  return ["tenant", organizationId, ...parts] as const;
}
