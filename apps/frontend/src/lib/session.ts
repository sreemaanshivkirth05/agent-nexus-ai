import type { z } from "zod";
import {
  type ApiOptions,
  type Result,
  ApiError,
  accessSchema,
  emptySchema,
  principalSchema,
  request,
} from "./api";
import type { AccessResponse, Credentials, Principal, Registration } from "./contracts";

type Snapshot =
  | { phase: "loading" }
  | { phase: "anonymous" }
  | { phase: "unavailable"; error: unknown }
  | { phase: "authenticated"; user: Principal };

const INITIAL: Snapshot = { phase: "loading" };
export const SESSION_EVENT = "nexus-session-state";

async function tagged<T>(callback: () => Promise<T>): Promise<T> {
  if (navigator.locks) return await navigator.locks.request("agent-nexus-auth-cookie", callback);
  return callback();
}

function remember(value: string) {
  try {
    localStorage.setItem(SESSION_EVENT, value);
  } catch {
    // Sessions still work with restricted browser storage.
  }
}

function signedOut() {
  try {
    return localStorage.getItem(SESSION_EVENT) === "signed-out";
  } catch {
    return false;
  }
}

export class Session {
  snapshot: Snapshot = INITIAL;
  private listeners = new Set<() => void>();
  private access?: { value: string; expiresAt: number };
  private refreshing?: Promise<void>;
  private generation = 0;

  constructor(private readonly clearData: () => void) {}

  subscribe = (listener: () => void) => {
    this.listeners.add(listener);
    return () => this.listeners.delete(listener);
  };

  read = () => this.snapshot;
  serverSnapshot = () => INITIAL;

  private publish(snapshot: Snapshot) {
    this.snapshot = snapshot;
    this.listeners.forEach((listener) => listener());
  }

  private reset(snapshot: Snapshot) {
    this.generation += 1;
    this.refreshing = undefined;
    this.access = undefined;
    this.clearData();
    this.publish(snapshot);
  }

  private async adopt(data: AccessResponse, generation: number) {
    const profile = (await request("/api/v1/auth/me", principalSchema, {}, data.access_token)).data;
    if (generation !== this.generation) return;
    if (this.snapshot.phase === "authenticated" && this.snapshot.user.user_id !== profile.user_id) {
      this.generation += 1;
      this.clearData();
    }
    this.access = { value: data.access_token, expiresAt: Date.now() + data.expires_in * 1000 };
    this.publish({ phase: "authenticated", user: profile });
  }

  private refresh() {
    if (this.refreshing) return this.refreshing;
    const generation = this.generation;
    const pending = tagged(async () => {
      if (generation !== this.generation) return;
      if (signedOut()) {
        this.reset({ phase: "anonymous" });
        return;
      }
      try {
        const refreshed = await request("/api/v1/auth/refresh", accessSchema, {
          method: "POST",
          browser: true,
        });
        await this.adopt(refreshed.data, generation);
      } catch (error) {
        if (generation !== this.generation) return;
        if (error instanceof ApiError && error.status === 401) this.reset({ phase: "anonymous" });
        else this.reset({ phase: "unavailable", error });
      }
    });
    this.refreshing = pending;
    void pending
      .finally(() => {
        if (this.refreshing === pending) this.refreshing = undefined;
      })
      .catch(() => undefined);
    return pending;
  }

  restore = () => this.refresh();

  onBrowserSessionChange = (event: StorageEvent) => {
    if (event.key !== SESSION_EVENT) return;
    this.reset(event.newValue === "signed-out" ? { phase: "anonymous" } : INITIAL);
    if (event.newValue && event.newValue !== "signed-out") void this.restore();
  };

  async register(values: Registration) {
    await request("/api/v1/auth/register", emptySchema, {
      method: "POST",
      browser: true,
      body: values,
    });
  }

  async login(values: Credentials) {
    this.reset({ phase: "anonymous" });
    const generation = this.generation;
    await tagged(async () => {
      if (generation !== this.generation) return;
      const result = await request("/api/v1/auth/login", accessSchema, {
        method: "POST",
        browser: true,
        body: values,
      });
      await this.adopt(result.data, generation);
      if (generation === this.generation) remember(crypto.randomUUID());
    });
  }

  end() {
    this.reset({ phase: "anonymous" });
    remember("signed-out");
  }

  async logout() {
    this.end();
    await tagged(() =>
      request("/api/v1/auth/logout", emptySchema, { method: "POST", browser: true }),
    );
  }

  async call<T>(path: string, schema: z.ZodType<T>, options: ApiOptions = {}): Promise<Result<T>> {
    if (options.authenticated === false) return request(path, schema, options);
    if (!this.access || this.access.expiresAt - Date.now() <= 2000) await this.refresh();
    const authorization = this.access?.value;
    if (!authorization) throw this.currentError();
    const generation = this.generation;
    try {
      const result = await request(path, schema, options, authorization);
      if (generation !== this.generation) throw this.currentError();
      return result;
    } catch (error) {
      if (generation !== this.generation || !(error instanceof ApiError) || error.status !== 401) {
        throw error;
      }
      if (options.method && options.method !== "GET") {
        // A valid session can receive 401 for invalid credentials during a password change.
        // Verify the session without repeating the submitted mutation.
        try {
          await request("/api/v1/auth/me", principalSchema, {}, authorization);
        } catch (verification) {
          if (
            verification instanceof ApiError &&
            verification.status === 401 &&
            generation === this.generation
          ) {
            this.reset({ phase: "anonymous" });
          }
        }
        throw error;
      }
      if (authorization === this.access?.value) await this.refresh();
      if (!this.access || generation !== this.generation) throw this.currentError();
      try {
        const result = await request(path, schema, options, this.access.value);
        if (generation !== this.generation) throw this.currentError();
        return result;
      } catch (retryError) {
        if (
          generation === this.generation &&
          retryError instanceof ApiError &&
          retryError.status === 401
        ) {
          this.reset({ phase: "anonymous" });
        }
        throw retryError;
      }
    }
  }

  private currentError() {
    return this.snapshot.phase === "unavailable" ? this.snapshot.error : new ApiError(401);
  }
}
