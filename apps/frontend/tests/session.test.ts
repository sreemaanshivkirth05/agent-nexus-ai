import { expect, it, vi } from "vitest";
import { emptySchema, principalSchema } from "@/lib/api";
import { Session } from "@/lib/session";

const principal = {
  user_id: "550e8400-e29b-41d4-a716-446655440000",
  session_id: "7b4a453b-bc9f-47cb-83b7-ec38ea1490cf",
  username: "local-user",
};

const tokenResponse = () =>
  Response.json({ access_token: "synthetic", expires_in: 300, token_type: "bearer" });
const path = (url: URL) => url.pathname;

it("restores concurrent requests through one refresh with browser protections", async () => {
  const fetch = vi.fn(async (url: URL) =>
    path(url).endsWith("/refresh") ? tokenResponse() : Response.json(principal),
  );
  vi.stubGlobal("fetch", fetch);
  const session = new Session(vi.fn());
  await Promise.all([session.restore(), session.restore(), session.restore()]);
  expect(session.read()).toEqual({ phase: "authenticated", user: principal });
  const refresh = fetch.mock.calls.filter(([url]) => path(url).endsWith("/refresh"));
  expect(refresh).toHaveLength(1);
  const [, options] = vi.mocked(globalThis.fetch).mock.calls[0];
  expect(options?.credentials).toBe("include");
  expect(new Headers(options?.headers).get("X-Nexus-CSRF")).toBe("1");
});

it("revalidates an expired bearer once on a read", async () => {
  let reads = 0;
  const fetch = vi.fn(async (url: URL) => {
    if (path(url).endsWith("/refresh")) return tokenResponse();
    if (++reads === 2) return new Response(null, { status: 401 });
    return Response.json(principal);
  });
  vi.stubGlobal("fetch", fetch);
  const session = new Session(vi.fn());
  await session.restore();
  await expect(session.call("/api/v1/auth/me", principalSchema)).resolves.toMatchObject({
    data: principal,
  });
  expect(fetch.mock.calls.filter(([url]) => path(url).endsWith("/refresh"))).toHaveLength(2);
});

it("clears expired state and never automatically resubmits a mutation", async () => {
  let loggedIn = true;
  const fetch = vi.fn(async (url: URL, options: RequestInit) => {
    if (path(url).endsWith("/refresh")) return tokenResponse();
    if (options.method !== "GET") loggedIn = false;
    return loggedIn ? Response.json(principal) : new Response(null, { status: 401 });
  });
  vi.stubGlobal("fetch", fetch);
  const clear = vi.fn();
  const session = new Session(clear);
  await session.restore();
  await expect(
    session.call("/api/v1/auth/logout-all", emptySchema, { method: "POST" }),
  ).rejects.toMatchObject({ status: 401 });
  expect(session.read()).toEqual({ phase: "anonymous" });
  expect(clear).toHaveBeenCalledOnce();
  expect(fetch.mock.calls.filter(([url]) => path(url).endsWith("/logout-all"))).toHaveLength(1);
  expect(localStorage).toHaveLength(0);
});
