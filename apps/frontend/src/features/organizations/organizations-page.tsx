"use client";

import { useQuery, useQueryClient } from "@tanstack/react-query";
import { ArrowRight, Building2, Plus } from "lucide-react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useState } from "react";
import { useNotice, useSession } from "@/components/providers";
import { PageHeader } from "@/components/shell/page-header";
import { Protected, retireTenantData } from "@/components/shell/shell";
import { Button } from "@/components/ui/button";
import { Modal } from "@/components/ui/dialog";
import { ErrorNotice, Loading } from "@/components/ui/feedback";
import { organizationSchema } from "@/lib/api";
import type { Resource } from "@/lib/contracts";
import { listOrganizations, organizationsKey } from "./queries";
import { ResourceForm } from "./resource-form";

export function OrganizationsPage() {
  return (
    <Protected page="Organizations">
      <Organizations />
    </Protected>
  );
}

function Organizations() {
  const { session } = useSession();
  const router = useRouter();
  const client = useQueryClient();
  const notice = useNotice();
  const [open, setOpen] = useState(false);
  const orgs = useQuery({
    queryKey: organizationsKey,
    queryFn: ({ signal }) => listOrganizations(session, signal),
  });

  async function create(values: Resource) {
    const org = (
      await session.call("/api/v1/organizations", organizationSchema, {
        method: "POST",
        body: values,
      })
    ).data;
    setOpen(false);
    await client.invalidateQueries({ queryKey: organizationsKey });
    retireTenantData(client, org.id);
    notice("Organization created.");
    router.push(`/organizations/${org.id}/workspaces?setup=1`);
  }

  return (
    <>
      <PageHeader
        title="Organizations"
        description="Choose an organization to open its Command Center."
        action={
          <div className="flex flex-wrap gap-2">
            <Button asChild variant="secondary">
              <Link href="/accept-invitation">Accept invitation</Link>
            </Button>
            {orgs.data && orgs.data.length > 0 && (
              <Modal
                open={open}
                onOpenChange={setOpen}
                title="Create organization"
                description="Your account will become the organization owner."
                trigger={
                  <Button>
                    <Plus /> Create organization
                  </Button>
                }
              >
                <ResourceForm
                  action={create}
                  label="Create organization"
                  cancel={() => setOpen(false)}
                />
              </Modal>
            )}
          </div>
        }
      />
      {orgs.isPending ? (
        <Loading label="Loading organizations" />
      ) : orgs.isError ? (
        <ErrorNotice error={orgs.error} retry={orgs.refetch} />
      ) : orgs.data.length === 0 ? (
        <section className="max-w-lg rounded-[var(--radius)] border border-line bg-surface p-6">
          <Building2 className="mb-3 size-5 text-accent" />
          <h2 className="text-lg font-semibold">Create your first organization</h2>
          <p className="mb-5 mt-1 text-sm text-muted">
            Set up an organization to create its first workspace.
          </p>
          <ResourceForm action={create} label="Create organization" />
        </section>
      ) : (
        <ul className="grid gap-3 sm:grid-cols-2 xl:grid-cols-3">
          {orgs.data.map((org) => (
            <li key={org.id}>
              <Link
                href={`/organizations/${org.id}`}
                onClick={() => retireTenantData(client, org.id)}
                className="flex items-center gap-3 rounded-[var(--radius)] border border-line bg-surface p-4 hover:bg-raised"
              >
                <span className="grid size-9 shrink-0 place-items-center rounded-md bg-accent-surface text-accent">
                  <Building2 className="size-4" />
                </span>
                <span className="min-w-0 flex-1">
                  <strong className="block truncate">{org.name}</strong>
                  <span className="block truncate text-xs text-muted">{org.slug}</span>
                </span>
                <ArrowRight className="size-4 text-muted" />
              </Link>
            </li>
          ))}
        </ul>
      )}
    </>
  );
}
