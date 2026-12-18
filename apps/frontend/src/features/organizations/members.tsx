"use client";

import { useQuery, useQueryClient } from "@tanstack/react-query";
import type { ColumnDef } from "@tanstack/react-table";
import { MoreHorizontal } from "lucide-react";
import { useState } from "react";
import { useNotice, useSession } from "@/components/providers";
import { Menu, MenuItem } from "@/components/shell/menu";
import { PageHeader } from "@/components/shell/page-header";
import { Button } from "@/components/ui/button";
import { Confirm, Modal } from "@/components/ui/dialog";
import { Badge, Copy, Empty, ErrorNotice, Loading } from "@/components/ui/feedback";
import { Field, Select } from "@/components/ui/fields";
import { DataTable, PAGE_SIZE, Pagination, pageQuery } from "@/components/ui/table";
import { emptySchema, memberSchema } from "@/lib/api";
import type { Member, Role } from "@/lib/contracts";
import { assignable, permissions, tenantKey } from "@/lib/permissions";
import { dateTime, shortId } from "@/lib/utils";
import { memberList } from "./queries";

export function Members({ org, role }: { org: string; role: Role }) {
  const { session, state } = useSession();
  const [offset, setOffset] = useState(0);
  const data = useQuery(memberList(session, org, pageQuery(offset)));
  if (state.phase !== "authenticated") return null;
  const userId = state.user.user_id;
  const columns: ColumnDef<Member>[] = [
    {
      header: "Account",
      cell: ({ row }) => (
        <div className="flex flex-wrap items-center gap-2">
          <code className="text-xs" title={row.original.user_id}>
            {shortId(row.original.user_id)}
          </code>
          {row.original.user_id === userId && <Badge>You</Badge>}
          <Copy
            value={row.original.user_id}
            label={`Copy member UUID ${shortId(row.original.user_id)}`}
          />
        </div>
      ),
    },
    {
      header: "Role",
      cell: ({ row }) => (
        <Badge tone={row.original.role === "owner" ? "accent" : "neutral"}>
          {row.original.role}
        </Badge>
      ),
    },
    {
      header: "Membership",
      cell: ({ row }) => (
        <Badge tone={row.original.active ? "success" : "warning"}>
          {row.original.active ? "Active" : "Inactive"}
        </Badge>
      ),
    },
    {
      header: "Joined",
      cell: ({ row }) => (
        <time dateTime={row.original.created_at} className="whitespace-nowrap text-muted">
          {dateTime(row.original.created_at)}
        </time>
      ),
    },
    {
      header: "Actions",
      cell: ({ row }) =>
        row.original.user_id !== userId ? (
          <MemberActions org={org} role={role} member={row.original} />
        ) : (
          <span className="text-muted">—</span>
        ),
    },
  ];
  return (
    <>
      <PageHeader title="Members" description="Manage organization membership and access roles." />
      {data.isPending ? (
        <Loading label="Loading members" />
      ) : data.isError ? (
        <ErrorNotice error={data.error} retry={data.refetch} />
      ) : data.data.length === 0 ? (
        <Empty title="No members on this page" detail="Change the page to browse other members." />
      ) : (
        <>
          <DataTable
            label="Organization members"
            data={data.data.slice(0, PAGE_SIZE)}
            columns={columns}
            rowId={(member) => member.user_id}
          />
          <Pagination offset={offset} hasNext={data.data.length > PAGE_SIZE} change={setOffset} />
        </>
      )}
    </>
  );
}

function MemberActions({ org, role, member }: { org: string; role: Role; member: Member }) {
  const { session } = useSession();
  const client = useQueryClient();
  const notice = useNotice();
  const [action, setAction] = useState<"role" | "remove" | "transfer" | null>(null);
  const [selected, setSelected] = useState<string>(member.role);
  const [pending, setPending] = useState(false);
  const [error, setError] = useState<unknown>(null);
  const roles = assignable(role);
  const manage = roles.some((allowed) => allowed === member.role);
  const transfer = permissions(role).transfer && member.active && member.role !== "owner";
  if (!manage && !transfer) return <span className="text-muted">—</span>;
  const path = `/api/v1/organizations/${org}`;
  async function submit() {
    setPending(true);
    setError(null);
    try {
      if (action === "role")
        await session.call(`${path}/members/${member.user_id}`, memberSchema, {
          method: "PATCH",
          body: { role: selected },
        });
      else if (action === "remove")
        await session.call(`${path}/members/${member.user_id}`, emptySchema, { method: "DELETE" });
      else
        await session.call(`${path}/transfer-ownership`, emptySchema, {
          method: "POST",
          body: { user_id: member.user_id },
        });
      setAction(null);
      await client.invalidateQueries({ queryKey: tenantKey(org) });
      notice("Membership updated.");
    } catch (failure) {
      setError(failure);
    } finally {
      setPending(false);
    }
  }
  const titles = {
    role: "Change member role",
    remove: "Remove member",
    transfer: "Transfer ownership",
  };
  const details = {
    role: "The selected role replaces this account’s current permissions immediately.",
    remove: "This account will lose access to the organization and its workspaces.",
    transfer: "This member becomes the sole owner. Your account becomes an administrator.",
  };
  return (
    <>
      <Menu
        align="end"
        trigger={
          <Button
            variant="ghost"
            size="icon"
            aria-label={`Actions for member ${shortId(member.user_id)}`}
          >
            <MoreHorizontal />
          </Button>
        }
      >
        {manage && (
          <MenuItem
            onSelect={() => {
              setSelected(member.role);
              setError(null);
              setAction("role");
            }}
          >
            Change role
          </MenuItem>
        )}
        {manage && (
          <MenuItem
            danger
            onSelect={() => {
              setError(null);
              setAction("remove");
            }}
          >
            Remove member
          </MenuItem>
        )}
        {transfer && (
          <MenuItem
            onSelect={() => {
              setError(null);
              setAction("transfer");
            }}
          >
            Transfer ownership
          </MenuItem>
        )}
      </Menu>
      <Modal
        open={action !== null}
        onOpenChange={(open) => {
          if (!open && !pending) setAction(null);
        }}
        title={action ? titles[action] : "Member action"}
        description={action ? details[action] : "Manage this membership."}
      >
        {action === "role" && (
          <Field id={`role-${member.user_id}`} label="New role">
            <Select
              id={`role-${member.user_id}`}
              value={selected}
              onChange={(event) => setSelected(event.target.value)}
            >
              {roles.map((item) => (
                <option key={item} value={item}>
                  {item}
                </option>
              ))}
            </Select>
          </Field>
        )}
        {error !== null && (
          <div className="mt-4">
            <ErrorNotice error={error} />
          </div>
        )}
        <div className="mt-5 flex justify-end gap-2">
          <Button variant="secondary" disabled={pending} onClick={() => setAction(null)}>
            Cancel
          </Button>
          <Button
            variant={action === "role" ? "primary" : "danger"}
            disabled={pending || (action === "role" && selected === member.role)}
            onClick={submit}
          >
            {pending ? "Working…" : action ? titles[action] : "Confirm"}
          </Button>
        </div>
      </Modal>
    </>
  );
}

export function LeaveAction({ action }: { action: () => Promise<void> }) {
  return (
    <Confirm
      trigger={<Button variant="danger">Leave organization</Button>}
      title="Leave organization"
      description="You will lose access to this organization and its workspaces."
      label="Leave organization"
      action={action}
    />
  );
}
