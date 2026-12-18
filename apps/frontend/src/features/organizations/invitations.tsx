"use client";

import { zodResolver } from "@hookform/resolvers/zod";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import type { ColumnDef } from "@tanstack/react-table";
import { Plus } from "lucide-react";
import Link from "next/link";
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
import { Field, Input, Select } from "@/components/ui/fields";
import { DataTable, PAGE_SIZE, Pagination, pageQuery } from "@/components/ui/table";
import {
  developmentInvitationSchema,
  emptySchema,
  invitationSchema,
  memberSchema,
} from "@/lib/api";
import type { DevelopmentInvitation, Invitation, InviteInput, Role } from "@/lib/contracts";
import { assignable, tenantKey } from "@/lib/permissions";
import { dateTime, shortId } from "@/lib/utils";
import { acceptInput, inviteInput } from "@/lib/validation";
import { organizationsKey } from "./queries";

export function Invitations({ org, role }: { org: string; role: Role }) {
  const { session } = useSession();
  const client = useQueryClient();
  const notice = useNotice();
  const [offset, setOffset] = useState(0);
  const [open, setOpen] = useState(false);
  const path = `/api/v1/organizations/${org}/invitations`;
  const data = useQuery({
    queryKey: tenantKey(org, "invitations", offset),
    queryFn: async ({ signal }) =>
      (await session.call(path + pageQuery(offset), z.array(invitationSchema), { signal })).data,
  });
  const columns: ColumnDef<Invitation>[] = [
    {
      header: "Recipient",
      cell: ({ row }) => (
        <span className="flex flex-wrap items-center gap-2">
          <code title={row.original.intended_user_id}>
            {shortId(row.original.intended_user_id)}
          </code>
          <Copy
            label={`Copy recipient UUID ${shortId(row.original.intended_user_id)}`}
            value={row.original.intended_user_id}
          />
        </span>
      ),
    },
    { header: "Role", accessorKey: "role" },
    {
      header: "Status",
      cell: ({ row }) => (
        <Badge tone={row.original.status === "pending" ? "accent" : "neutral"}>
          {row.original.status}
        </Badge>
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
      cell: ({ row }) =>
        row.original.status === "pending" &&
        assignable(role).some((item) => item === row.original.role) ? (
          <Confirm
            trigger={
              <Button size="small" variant="ghost">
                Revoke invitation
              </Button>
            }
            title="Revoke invitation"
            description="The recipient will no longer be able to use this invitation token."
            label="Revoke invitation"
            action={async () => {
              await session.call(`${path}/${row.original.id}`, emptySchema, { method: "DELETE" });
              await client.invalidateQueries({ queryKey: tenantKey(org) });
              notice("Invitation revoked.");
            }}
          />
        ) : (
          <span className="text-muted">—</span>
        ),
    },
  ];
  return (
    <>
      <PageHeader
        title="Invitations"
        description="Invite an existing account by its user UUID. Local delivery does not send email."
        action={
          <Modal
            open={open}
            onOpenChange={setOpen}
            title="Create invitation"
            description="The recipient can copy their user UUID from Profile & Security."
            trigger={
              <Button>
                <Plus /> Create invitation
              </Button>
            }
          >
            {open && <InvitationForm org={org} role={role} close={() => setOpen(false)} />}
          </Modal>
        }
      />
      {data.isPending ? (
        <Loading label="Loading invitations" />
      ) : data.isError ? (
        <ErrorNotice error={data.error} retry={data.refetch} />
      ) : data.data.length === 0 ? (
        <Empty
          title="No invitations"
          detail="Invitations created for this organization will appear here."
        />
      ) : (
        <>
          <DataTable
            label="Organization invitations"
            data={data.data.slice(0, PAGE_SIZE)}
            columns={columns}
            rowId={(item) => item.id}
          />
          <Pagination offset={offset} hasNext={data.data.length > PAGE_SIZE} change={setOffset} />
        </>
      )}
    </>
  );
}

function InvitationForm({ org, role, close }: { org: string; role: Role; close: () => void }) {
  const { session } = useSession();
  const client = useQueryClient();
  const [created, setCreated] = useState<DevelopmentInvitation>();
  const [error, setError] = useState<unknown>(null);
  const form = useForm<InviteInput>({
    resolver: zodResolver(inviteInput),
    defaultValues: { intended_user_id: "", role: "member" },
  });
  const { errors, isSubmitting } = form.formState;
  if (created)
    return (
      <div className="grid gap-3">
        <Badge tone="warning">Local development delivery</Badge>
        <p className="text-muted">
          Share this single-use token with the intended account. It expires{" "}
          {dateTime(created.expires_at)}.
        </p>
        <code className="select-all break-all rounded-md border border-line bg-background p-3 text-accent">
          {created.development_token}
        </code>
        <div className="flex justify-between gap-2">
          <Copy value={created.development_token} label="Copy invitation token" />
          <Button variant="secondary" onClick={close}>
            Done
          </Button>
        </div>
      </div>
    );
  return (
    <form
      noValidate
      className="grid gap-4"
      onSubmit={form.handleSubmit(async (values) => {
        setError(null);
        try {
          const result = await session.call(
            `/api/v1/organizations/${org}/invitations`,
            developmentInvitationSchema,
            {
              method: "POST",
              body: values,
            },
          );
          setCreated(result.data);
          void client.invalidateQueries({ queryKey: tenantKey(org) });
        } catch (failure) {
          setError(failure);
        }
      })}
    >
      <Field
        id="invitation-recipient"
        label="Recipient user UUID"
        error={errors.intended_user_id?.message}
      >
        <Input
          id="invitation-recipient"
          autoComplete="off"
          spellCheck={false}
          maxLength={36}
          aria-invalid={!!errors.intended_user_id}
          aria-describedby={errors.intended_user_id ? "invitation-recipient-error" : undefined}
          {...form.register("intended_user_id")}
        />
      </Field>
      <Field id="invitation-role" label="Role">
        <Select id="invitation-role" {...form.register("role")}>
          {assignable(role).map((item) => (
            <option key={item}>{item}</option>
          ))}
        </Select>
      </Field>
      {error !== null && <ErrorNotice error={error} />}
      <Button className="justify-self-end" type="submit" disabled={isSubmitting}>
        {isSubmitting ? "Creating…" : "Create invitation"}
      </Button>
    </form>
  );
}

function Accept() {
  const { session } = useSession();
  const client = useQueryClient();
  const router = useRouter();
  const notice = useNotice();
  const [error, setError] = useState<unknown>(null);
  const form = useForm<{ token: string }>({
    resolver: zodResolver(acceptInput),
    defaultValues: { token: "" },
  });
  const { errors, isSubmitting } = form.formState;
  return (
    <>
      <PageHeader
        title="Accept invitation"
        description="Paste the token shared with your account."
      />
      <form
        noValidate
        className="grid max-w-lg gap-4 rounded-[var(--radius)] border border-line bg-surface p-5"
        onSubmit={form.handleSubmit(async (values) => {
          setError(null);
          try {
            await session.call("/api/v1/invitations/accept", memberSchema, {
              method: "POST",
              body: values,
            });
            await client.invalidateQueries({ queryKey: organizationsKey });
            notice("Invitation accepted.");
            router.replace("/organizations");
          } catch (failure) {
            setError(failure);
          }
        })}
      >
        <Field id="accept-token" label="Invitation token" error={errors.token?.message}>
          <Input
            id="accept-token"
            type="password"
            autoComplete="off"
            maxLength={128}
            aria-invalid={!!errors.token}
            aria-describedby={errors.token ? "accept-token-error" : undefined}
            {...form.register("token")}
          />
        </Field>
        {error !== null && (
          <>
            <ErrorNotice error={error} />
            <p className="text-xs text-muted">
              Tokens can expire, be revoked, or be reserved for a different account.
            </p>
          </>
        )}
        <div className="flex flex-wrap justify-end gap-2">
          <Button variant="secondary" asChild>
            <Link href="/organizations">Cancel</Link>
          </Button>
          <Button type="submit" disabled={isSubmitting}>
            {isSubmitting ? "Accepting…" : "Accept invitation"}
          </Button>
        </div>
      </form>
    </>
  );
}

export function AcceptInvitationPage() {
  return (
    <Protected page="Accept invitation">
      <Accept />
    </Protected>
  );
}
