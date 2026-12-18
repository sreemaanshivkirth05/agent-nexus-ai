"use client";

import { zodResolver } from "@hookform/resolvers/zod";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import type { ColumnDef } from "@tanstack/react-table";
import { KeyRound, LogOut } from "lucide-react";
import { useRouter } from "next/navigation";
import { useState } from "react";
import { useForm } from "react-hook-form";
import { z } from "zod";
import { useNotice, useSession } from "@/components/providers";
import { PageHeader } from "@/components/shell/page-header";
import { Protected } from "@/components/shell/shell";
import { Button } from "@/components/ui/button";
import { Confirm, Modal } from "@/components/ui/dialog";
import { Badge, Copy, Empty, ErrorNotice, Loading } from "@/components/ui/feedback";
import { Field, Input } from "@/components/ui/fields";
import { DataTable } from "@/components/ui/table";
import { Tabs } from "@/components/ui/tabs";
import { emptySchema, sessionSchema } from "@/lib/api";
import type { PasswordChange, SessionView } from "@/lib/contracts";
import { dateTime, shortId } from "@/lib/utils";
import { passwordInput } from "@/lib/validation";

const queryKey = ["account", "sessions"];

function AccountSecurity() {
  const { session, state } = useSession();
  const client = useQueryClient();
  const notice = useNotice();
  const router = useRouter();
  const [open, setOpen] = useState(false);
  const sessions = useQuery({
    queryKey,
    queryFn: async ({ signal }) =>
      (await session.call("/api/v1/auth/sessions", z.array(sessionSchema), { signal })).data,
  });
  if (state.phase !== "authenticated") return null;
  const account = state.user;
  const columns: ColumnDef<SessionView>[] = [
    {
      header: "Session",
      cell: ({ row }) => (
        <div className="flex flex-wrap items-center gap-2">
          <code className="text-xs" title={row.original.id}>
            {shortId(row.original.id)}
          </code>
          {row.original.current && <Badge tone="accent">Current session</Badge>}
        </div>
      ),
    },
    {
      header: "Created",
      cell: ({ row }) => (
        <time dateTime={row.original.created_at}>{dateTime(row.original.created_at)}</time>
      ),
    },
    {
      header: "Expires",
      cell: ({ row }) => (
        <time dateTime={row.original.expires_at}>{dateTime(row.original.expires_at)}</time>
      ),
    },
    {
      header: "Actions",
      cell: ({ row }) => (
        <Confirm
          trigger={
            <Button
              variant="ghost"
              size="small"
              aria-label={
                row.original.current
                  ? "Revoke current session"
                  : `Revoke session ${shortId(row.original.id)}`
              }
            >
              Revoke
            </Button>
          }
          title={row.original.current ? "Revoke current session" : "Revoke session"}
          description={
            row.original.current
              ? "You will be signed out of this browser."
              : "That session will lose access immediately."
          }
          label="Revoke session"
          action={async () => {
            await session.call(`/api/v1/auth/sessions/${row.original.id}`, emptySchema, {
              method: "DELETE",
            });
            if (row.original.current) {
              session.end();
              router.replace("/login");
            } else {
              await client.invalidateQueries({ queryKey });
              notice("Session revoked.");
            }
          }}
        />
      ),
    },
  ];
  return (
    <>
      <PageHeader
        title="Profile & Security"
        description="Manage the password and active sessions for this account."
      />
      <Tabs
        label="Account security"
        items={[
          {
            label: "Account",
            content: (
              <section className="grid gap-4 rounded-[var(--radius)] border border-line bg-surface p-5">
                <h2 className="font-semibold">Account</h2>
                <dl className="grid gap-4 sm:grid-cols-2">
                  <div>
                    <dt className="text-muted">Username</dt>
                    <dd className="mt-1">{account.username}</dd>
                  </div>
                  <div>
                    <dt className="text-muted">User UUID</dt>
                    <dd className="flex flex-wrap items-center gap-2">
                      <code className="break-all">{account.user_id}</code>
                      <Copy label="Copy user UUID" value={account.user_id} />
                    </dd>
                  </div>
                </dl>
                <div className="flex flex-wrap gap-2">
                  <Modal
                    open={open}
                    onOpenChange={setOpen}
                    title="Change password"
                    description="A successful password change revokes all of your sessions."
                    trigger={
                      <Button variant="secondary">
                        <KeyRound /> Change password
                      </Button>
                    }
                  >
                    {open && <ChangePassword />}
                  </Modal>
                  <Confirm
                    trigger={
                      <Button variant="danger">
                        <LogOut /> Sign out of all sessions
                      </Button>
                    }
                    title="Sign out of all sessions"
                    description="All active sessions, including this browser, will lose access."
                    label="Sign out of all sessions"
                    action={async () => {
                      await session.call("/api/v1/auth/logout-all", emptySchema, {
                        method: "POST",
                        browser: true,
                      });
                      session.end();
                      router.replace("/login");
                    }}
                  />
                </div>
              </section>
            ),
          },
          {
            label: "Sessions",
            content: (
              <section className="grid gap-3">
                <h2 className="text-lg font-semibold">Active sessions</h2>
                {sessions.isPending ? (
                  <Loading label="Loading sessions" />
                ) : sessions.isError ? (
                  <ErrorNotice error={sessions.error} retry={sessions.refetch} />
                ) : sessions.data.length === 0 ? (
                  <Empty
                    title="No active sessions"
                    detail="Session information will appear here when available."
                  />
                ) : (
                  <DataTable
                    data={sessions.data}
                    columns={columns}
                    label="Active sessions"
                    rowId={(item) => item.id}
                  />
                )}
              </section>
            ),
          },
        ]}
      />
    </>
  );
}

function ChangePassword() {
  const { session } = useSession();
  const router = useRouter();
  const notice = useNotice();
  const [error, setError] = useState<unknown>(null);
  const form = useForm<PasswordChange>({
    resolver: zodResolver(passwordInput),
    defaultValues: { current_password: "", new_password: "" },
  });
  const { errors, isSubmitting } = form.formState;
  return (
    <form
      noValidate
      className="grid gap-4"
      onSubmit={form.handleSubmit(async (values) => {
        setError(null);
        try {
          await session.call("/api/v1/auth/change-password", emptySchema, {
            method: "POST",
            browser: true,
            body: values,
          });
          session.end();
          notice("Password changed. Sign in with your new password.");
          router.replace("/login");
        } catch (failure) {
          setError(failure);
        }
      })}
    >
      <Field
        id="current-password"
        label="Current password"
        error={errors.current_password?.message}
      >
        <Input
          id="current-password"
          type="password"
          autoComplete="current-password"
          maxLength={256}
          aria-invalid={!!errors.current_password}
          aria-describedby={errors.current_password ? "current-password-error" : undefined}
          {...form.register("current_password")}
        />
      </Field>
      <Field id="new-password" label="New password" error={errors.new_password?.message}>
        <Input
          id="new-password"
          type="password"
          autoComplete="new-password"
          maxLength={256}
          aria-invalid={!!errors.new_password}
          aria-describedby={errors.new_password ? "new-password-error" : undefined}
          {...form.register("new_password")}
        />
      </Field>
      {error !== null && <ErrorNotice error={error} />}
      <Button variant="danger" type="submit" className="justify-self-end" disabled={isSubmitting}>
        {isSubmitting ? "Changing…" : "Change password and sign out"}
      </Button>
    </form>
  );
}

export function SecurityPage() {
  return (
    <Protected page="Profile & Security">
      <AccountSecurity />
    </Protected>
  );
}
