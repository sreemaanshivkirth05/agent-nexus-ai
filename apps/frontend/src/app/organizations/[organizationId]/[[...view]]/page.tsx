import { notFound } from "next/navigation";
import { z } from "zod";
import { ExecutionScreen } from "@/features/agents/executions";
import { McpScreen, type View } from "@/features/mcp/screens";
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
  if (view[0] === "workspaces" && view[2] === "mcp") {
    const section = z
      .enum(["marketplace", "registry", "playground", "datasets", "documents", "history"])
      .safeParse(view[3] ?? "marketplace");
    if (
      view.length > 4 ||
      !section.success ||
      !z.uuid().safeParse(organizationId).success ||
      !z.uuid().safeParse(view[1]).success
    )
      notFound();
    return (
      <McpScreen
        location={{ org: organizationId, workspace: view[1] }}
        view={section.data as View}
      />
    );
  }
  if (view[0] === "workspaces" && view[2] === "executions") {
    const target = view[3] ?? "task";
    if (
      !z.uuid().safeParse(organizationId).success ||
      !z.uuid().safeParse(view[1]).success ||
      view.length > 4 ||
      (target !== "task" && target !== "history" && !z.uuid().safeParse(target).success)
    )
      notFound();
    return <ExecutionScreen location={{ org: organizationId, workspace: view[1] }} view={target} />;
  }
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
