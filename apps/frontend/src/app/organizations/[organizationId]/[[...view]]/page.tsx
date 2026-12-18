import { notFound } from "next/navigation";
import { z } from "zod";
import { OrganizationScreen, type Section } from "@/features/organizations/organization-screen";

const sections = new Set<Section>([
  "home",
  "workspaces",
  "members",
  "invitations",
  "audit",
  "settings",
]);
export default async function Page({
  params,
  searchParams,
}: {
  params: Promise<{ organizationId: string; view?: string[] }>;
  searchParams: Promise<{ setup?: string }>;
}) {
  const { organizationId, view = [] } = await params;
  const requested = (view[0] ?? "home") as Section;
  if (
    !z.uuid().safeParse(organizationId).success ||
    !sections.has(requested) ||
    view.length > 2 ||
    (view.length === 2 && (requested !== "workspaces" || !z.uuid().safeParse(view[1]).success))
  ) {
    notFound();
  }
  return (
    <OrganizationScreen
      org={organizationId}
      section={requested}
      workspace={view[1]}
      setup={(await searchParams).setup === "1"}
    />
  );
}
