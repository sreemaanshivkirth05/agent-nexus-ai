import { describe, expect, it, vi } from "vitest";
import { normalizeError, request, principalSchema } from "@/lib/api";
import { registrationInput, resourceInput } from "@/lib/validation";
import { assignable, permissions, tenantKey } from "@/lib/permissions";
import { QueryClient } from "@tanstack/react-query";
import { retireTenantData } from "@/components/shell/shell";

const id = "7b4a453b-bc9f-47cb-83b7-ec38ea1490cf";

describe("gateway errors", () => {
  it.each([400, 401, 403, 404, 409, 422, 429, 500, 503])("normalizes HTTP %i", (status) => {
    const failure = normalizeError(status, new Headers({ "X-Request-ID": id }), {
      error: { message: "private detail" },
    });
    expect(failure.status).toBe(status);
    expect(failure.requestId).toBe(id);
    expect(failure.message).not.toContain("private detail");
  });

  it("uses a valid body request ID and normalizes retry delay", () => {
    const failure = normalizeError(429, new Headers({ "Retry-After": "30" }), {
      error: { request_id: id },
    });
    expect(failure.requestId).toBe(id);
    expect(failure.retryAfter).toBe(30);
  });

  it("rejects unexpected successful JSON and preserves request ID", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn().mockResolvedValue(new Response("{}", { headers: { "X-Request-ID": id } })),
    );
    await expect(request("/api/v1/auth/me", principalSchema)).rejects.toMatchObject({
      status: -1,
      requestId: id,
    });
  });

  it("reports network failure without leaking the raw exception", async () => {
    vi.stubGlobal("fetch", vi.fn().mockRejectedValue(new Error("raw network detail")));
    await expect(request("/api/v1/auth/me", principalSchema)).rejects.toMatchObject({
      status: 0,
      message: "Could not reach the gateway.",
    });
  });
});

it("matches registration and organization validation constraints", () => {
  expect(registrationInput.safeParse({ username: "a", password: "short" }).success).toBe(false);
  expect(resourceInput.safeParse({ name: "   ", slug: "Unsafe Slug" }).success).toBe(false);
  expect(resourceInput.parse({ name: " Platform ", slug: "platform-team" }).name).toBe("Platform");
});

it("enforces role affordances through shared permission rules", () => {
  expect(permissions("viewer")).toMatchObject({ workspaceWrite: false, audit: false, leave: true });
  expect(permissions("member").workspaceWrite).toBe(true);
  expect(permissions("admin").transfer).toBe(false);
  expect(assignable("admin")).not.toContain("admin");
  expect(permissions("owner").transfer).toBe(true);
});

it("drops old organization queries on switching and keeps unrelated queries", () => {
  const client = new QueryClient();
  client.setQueryData(tenantKey("old", "workspace", 0), ["old"]);
  client.setQueryData(tenantKey("new", "workspace", 0), ["new"]);
  client.setQueryData(["account", "organizations"], ["old", "new"]);
  retireTenantData(client, "new");
  expect(client.getQueryData(tenantKey("old", "workspace", 0))).toBeUndefined();
  expect(client.getQueryData(tenantKey("new", "workspace", 0))).toEqual(["new"]);
  expect(client.getQueryData(["account", "organizations"])).toEqual(["old", "new"]);
});
