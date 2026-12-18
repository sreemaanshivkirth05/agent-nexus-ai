"use client";

import { useQuery, useQueryClient } from "@tanstack/react-query";
import { Pencil } from "lucide-react";
import { useRouter } from "next/navigation";
import { useState } from "react";
import { useNotice, useSession } from "@/components/providers";
import { PageHeader, TextLink } from "@/components/shell/page-header";
import { Protected, retireTenantData } from "@/components/shell/shell";
import { Button } from "@/components/ui/button";
import { Modal } from "@/components/ui/dialog";
import { Badge, Copy, Empty, ErrorNotice, Loading } from "@/components/ui/feedback";
import { emptySchema, organizationSchema } from "@/lib/api";
import type { Organization, Role } from "@/lib/contracts";
import { permissions, tenantKey } from "@/lib/permissions";
import { dateTime } from "@/lib/utils";
import { Audit } from "./audit";
import { CommandCenter } from "./command-center";
import { Invitations } from "./invitations";
import { LeaveAction, Members } from "./members";
import { accessQuery, organizationQuery, organizationsKey } from "./queries";
import { ResourceForm } from "./resource-form";
import { WorkspaceDetails, Workspaces } from "./workspaces";

const labels = {
  home: "Command Center",
  workspaces: "Workspaces",
  members: "Members",
  invitations: "Invitations",
  audit: "Audit Logs",
  settings: "Settings",
} as const;
export type Section = keyof typeof labels;

export function OrganizationScreen({
  org,
  section,
  workspace,
  setup,
}: {
  org: string;
  section: Section;
  workspace?: string;
  setup: boolean;
}) {
  return (
    <Protected page={labels[section]} organizationId={org}>
      <OrganizationContent
        key={org}
        org={org}
        section={section}
        workspace={workspace}
        setup={setup}
      />
    </Protected>
  );
}

function OrganizationContent({
  org,
  section,
  workspace,
  setup,
}: {
  org: string;
  section: Section;
  workspace?: string;
  setup: boolean;
}) {
  const { session } = useSession();
  const access = useQuery(accessQuery(session, org));
  const organization = useQuery({ ...organizationQuery(session, org), enabled: access.isSuccess });
  if (access.isError)
    return (
      <>
        <PageHeader title="Organization unavailable" />
        <ErrorNotice error={access.error} retry={access.refetch} />
        <TextLink href="/organizations">Back to organizations</TextLink>
      </>
    );
  if (access.isPending) return <Loading label="Checking organization access" />;
  const role = access.data.role;
  const actions = permissions(role);
  if (
    (section === "members" && !actions.members) ||
    (section === "invitations" && !actions.invitations) ||
    (section === "audit" && !actions.audit)
  ) {
    return (
      <Empty
        title="Access restricted"
        detail="Your current organization role does not grant access to this page."
      >
        <TextLink href={`/organizations/${org}`}>Back to Command Center</TextLink>
      </Empty>
    );
  }
  if (section === "workspaces")
    return workspace ? (
      <WorkspaceDetails key={workspace} org={org} id={workspace} role={role} />
    ) : (
      <Workspaces org={org} role={role} setup={setup} />
    );
  if (section === "members") return <Members org={org} role={role} />;
  if (section === "invitations") return <Invitations org={org} role={role} />;
  if (section === "audit") return <Audit org={org} />;
  if (organization.isError)
    return <ErrorNotice error={organization.error} retry={organization.refetch} />;
  if (!organization.data) return <Loading label="Loading organization" />;
  return section === "settings" ? (
    <OrganizationSettings organization={organization.data} role={role} />
  ) : (
    <CommandCenter organization={organization.data} role={role} />
  );
}

function OrganizationSettings({ organization, role }: { organization: Organization; role: Role }) {
  const { session } = useSession();
  const router = useRouter();
  const client = useQueryClient();
  const notice = useNotice();
  const [open, setOpen] = useState(false);
  const org = organization.id;
  const actions = permissions(role);
  const api = `/api/v1/organizations/${org}`;
  return (
    <>
      <PageHeader
        title="Organization settings"
        description="Details and membership for the current organization."
        action={
          actions.settings && (
            <Modal
              open={open}
              onOpenChange={setOpen}
              title="Edit organization"
              description="Update the organization’s name or slug."
              trigger={
                <Button variant="secondary">
                  <Pencil /> Edit organization
                </Button>
              }
            >
              <ResourceForm
                initial={{ name: organization.name, slug: organization.slug }}
                label="Save organization"
                cancel={() => setOpen(false)}
                action={async (values) => {
                  const updated = (
                    await session.call(api, organizationSchema, { method: "PATCH", body: values })
                  ).data;
                  client.setQueryData(tenantKey(org, "organization"), updated);
                  await client.invalidateQueries({ queryKey: organizationsKey });
                  await client.invalidateQueries({ queryKey: tenantKey(org, "audit") });
                  setOpen(false);
                  notice("Organization updated.");
                }}
              />
            </Modal>
          )
        }
      />
      <dl className="grid gap-4 rounded-[var(--radius)] border border-line bg-surface p-5 sm:grid-cols-2">
        <div>
          <dt className="text-muted">Name</dt>
          <dd className="mt-1">{organization.name}</dd>
        </div>
        <div>
          <dt className="text-muted">Slug</dt>
          <dd className="mt-1 font-mono">{organization.slug}</dd>
        </div>
        <div>
          <dt className="text-muted">Created</dt>
          <dd className="mt-1">{dateTime(organization.created_at)}</dd>
        </div>
        <div>
          <dt className="mb-1 text-muted">Your role</dt>
          <dd>
            <Badge tone="accent">{role}</Badge>
          </dd>
        </div>
        <div className="sm:col-span-2">
          <dt className="text-muted">Organization UUID</dt>
          <dd className="flex flex-wrap items-center gap-2">
            <code className="break-all">{org}</code>
            <Copy value={org} label="Copy organization UUID" />
          </dd>
        </div>
      </dl>
      <section className="flex flex-wrap items-center justify-between gap-3 rounded-[var(--radius)] border border-line bg-surface p-5">
        <div>
          <h2 className="font-semibold">Membership</h2>
          <p className="mt-1 text-sm text-muted">
            {actions.leave
              ? "Leaving removes your access to this organization."
              : "Transfer ownership before leaving this organization."}
          </p>
        </div>
        {actions.leave ? (
          <LeaveAction
            action={async () => {
              await session.call(`${api}/leave`, emptySchema, { method: "POST" });
              retireTenantData(client);
              await client.invalidateQueries({ queryKey: organizationsKey });
              notice("You left the organization.");
              router.replace("/organizations");
            }}
          />
        ) : (
          <TextLink href={`/organizations/${org}/members`}>Manage ownership</TextLink>
        )}
      </section>
    </>
  );
}
