"use client";

import { useQuery, useQueryClient } from "@tanstack/react-query";
import * as Tooltip from "@radix-ui/react-tooltip";
import {
  Activity,
  Box,
  Building2,
  ChevronDown,
  ChevronRight,
  ChevronsUpDown,
  Command,
  Folders,
  History,
  LayoutDashboard,
  LogOut,
  MailPlus,
  Menu as MenuIcon,
  Moon,
  PanelLeftClose,
  PanelLeftOpen,
  Settings2,
  Shield,
  Sun,
  UsersRound,
} from "lucide-react";
import Link from "next/link";
import { usePathname, useRouter } from "next/navigation";
import { type ReactNode, useEffect, useRef, useState } from "react";
import { Brand } from "@/components/brand";
import { useNotice, useSession } from "@/components/providers";
import { Button } from "@/components/ui/button";
import { ErrorNotice, Loading } from "@/components/ui/feedback";
import {
  accessQuery,
  listOrganizations,
  organizationsKey,
  workspacePreview,
} from "@/features/organizations/queries";
import type { Principal, Role } from "@/lib/contracts";
import { permissions } from "@/lib/permissions";
import { cn } from "@/lib/utils";
import { Menu, MenuItem } from "./menu";

const organizationNav = [
  { label: "Command Center", segment: "", icon: LayoutDashboard, capability: null },
  { label: "Workspaces", segment: "/workspaces", icon: Folders, capability: null },
  { label: "Members", segment: "/members", icon: UsersRound, capability: "members" },
  { label: "Invitations", segment: "/invitations", icon: MailPlus, capability: "invitations" },
  { label: "Audit Logs", segment: "/audit", icon: History, capability: "audit" },
  { label: "Settings", segment: "/settings", icon: Settings2, capability: null },
] as const;
const globalNav = [
  { label: "Agent Registry", href: "/agents", icon: Box },
  { label: "Organizations", href: "/organizations", icon: Building2 },
  { label: "System Health", href: "/system-health", icon: Activity },
  { label: "Profile & Security", href: "/security", icon: Shield },
] as const;

function NavLink({
  label,
  href,
  icon: Icon,
  compact,
  active,
  close,
}: {
  label: string;
  href: string;
  icon: typeof Activity;
  compact: boolean;
  active: boolean;
  close: () => void;
}) {
  const link = (
    <Link
      aria-current={active ? "page" : undefined}
      aria-label={label}
      href={href}
      onClick={close}
      className={cn(
        "flex min-h-9 items-center gap-3 rounded-md border border-transparent px-2.5 text-[13px] font-medium text-muted hover:bg-raised hover:text-foreground",
        active &&
          "border-accent/20 bg-accent-surface text-accent hover:bg-accent-surface hover:text-accent",
        compact && "lg:justify-center lg:px-0",
      )}
    >
      <Icon className="size-[17px] shrink-0" />
      <span className={compact ? "md:hidden" : undefined}>{label}</span>
    </Link>
  );
  return compact ? (
    <Tooltip.Root>
      <Tooltip.Trigger asChild>{link}</Tooltip.Trigger>
      <Tooltip.Portal>
        <Tooltip.Content
          side="right"
          sideOffset={8}
          className="z-50 rounded-md border border-line bg-raised px-2.5 py-1 text-xs"
        >
          {label}
        </Tooltip.Content>
      </Tooltip.Portal>
    </Tooltip.Root>
  ) : (
    link
  );
}

function switchTheme() {
  const next = document.documentElement.dataset.theme === "light" ? "dark" : "light";
  document.documentElement.dataset.theme = next;
  try {
    localStorage.setItem("nexus-theme", next);
  } catch {
    /* Theme still applies in this tab. */
  }
  return next;
}

export function retireTenantData(client: ReturnType<typeof useQueryClient>, current?: string) {
  const predicates = {
    predicate: (item: { queryKey: readonly unknown[] }) =>
      item.queryKey[0] === "tenant" && item.queryKey[1] !== current,
  };
  void client.cancelQueries(predicates);
  client.removeQueries(predicates);
}

export function Protected({
  children,
  organizationId,
  page,
}: {
  children: ReactNode;
  organizationId?: string;
  page: string;
}) {
  const { state, session } = useSession();
  const router = useRouter();
  useEffect(() => {
    if (state.phase === "anonymous") router.replace("/login");
  }, [state.phase, router]);
  if (state.phase === "unavailable") {
    return (
      <main className="mx-auto mt-20 grid max-w-lg gap-5 px-5">
        <Brand />
        <h1 className="text-xl font-semibold">Session check unavailable</h1>
        <ErrorNotice error={state.error} retry={() => session.restore()} />
        <Link href="/login" className="w-fit text-accent underline">
          Back to sign in
        </Link>
      </main>
    );
  }
  if (state.phase !== "authenticated") {
    return (
      <main className="mx-auto mt-20 max-w-lg px-5">
        <Loading label="Checking your session" />
      </main>
    );
  }
  return (
    <Shell organizationId={organizationId} user={state.user} page={page}>
      {children}
    </Shell>
  );
}

function Shell({
  organizationId,
  user,
  page,
  children,
}: {
  organizationId?: string;
  user: Principal;
  page: string;
  children: ReactNode;
}) {
  const { session } = useSession();
  const router = useRouter();
  const pathname = usePathname();
  const client = useQueryClient();
  const notice = useNotice();
  const [compact, setCompact] = useState(false);
  const [mobile, setMobile] = useState(false);
  const sidebar = useRef<HTMLElement>(null);
  const navigationButton = useRef<HTMLButtonElement>(null);
  const organizations = useQuery({
    queryKey: organizationsKey,
    queryFn: ({ signal }) => listOrganizations(session, signal),
  });
  const access = useQuery({
    ...accessQuery(session, organizationId ?? ""),
    enabled: !!organizationId,
  });
  const preview = useQuery({
    ...workspacePreview(session, organizationId ?? ""),
    enabled: !!organizationId && access.isSuccess,
  });
  const org = access.isError
    ? undefined
    : organizations.data?.find((candidate) => candidate.id === organizationId);
  const base = organizationId ? `/organizations/${organizationId}` : "/organizations";

  useEffect(() => {
    retireTenantData(client, organizationId);
  }, [client, organizationId]);

  useEffect(() => {
    if (mobile)
      sidebar.current
        ?.querySelector<HTMLButtonElement>("button[aria-label='Switch organization']")
        ?.focus();
  }, [mobile]);

  const changeOrganization = (id: string) => {
    if (!organizations.data?.some((candidate) => candidate.id === id)) return;
    if (id !== organizationId) retireTenantData(client, id);
    setMobile(false);
    router.push(`/organizations/${id}`);
  };

  return (
    <Tooltip.Provider delayDuration={300}>
      <div
        className={cn(
          "min-h-dvh md:grid",
          compact ? "md:grid-cols-[4rem_minmax(0,1fr)]" : "md:grid-cols-[15rem_minmax(0,1fr)]",
        )}
      >
        <a
          href="#main-content"
          className="sr-only z-50 bg-primary p-3 text-primary-ink focus:not-sr-only focus:fixed focus:inset-s-3 focus:inset-bs-3"
        >
          Skip to content
        </a>
        <aside
          id="primary-sidebar"
          ref={sidebar}
          onKeyDown={(event) => {
            if (event.key === "Escape" && mobile) {
              setMobile(false);
              navigationButton.current?.focus();
            }
          }}
          className={cn(
            "fixed inset-x-0 top-14 z-20 max-h-[calc(100dvh-3.5rem)] overflow-y-auto border-b border-line bg-sidebar px-3 pb-3 md:sticky md:inset-auto md:top-0 md:flex md:h-dvh md:max-h-none md:flex-col md:border-r md:border-b-0",
            mobile ? "block" : "hidden",
          )}
        >
          <div
            className={cn(
              "hidden h-14 shrink-0 items-center px-1.5 md:flex",
              compact && "justify-center px-0",
            )}
          >
            <Link href="/organizations" aria-label="Agent Nexus organizations">
              <Brand compact={compact} />
            </Link>
          </div>
          <div className="my-3">
            <Menu
              trigger={
                <Button
                  variant="secondary"
                  className={cn(
                    "w-full justify-start px-2 text-left",
                    compact && "md:justify-center md:px-0",
                  )}
                  aria-label="Switch organization"
                >
                  <span className="grid size-6 shrink-0 place-items-center rounded bg-accent-surface text-xs text-accent">
                    {org ? org.name.charAt(0).toUpperCase() : <Building2 className="size-4" />}
                  </span>
                  <span className={cn("min-w-0 flex-1 truncate", compact && "md:hidden")}>
                    {org?.name ?? "Choose an organization"}
                  </span>
                  <ChevronsUpDown className={cn("text-dim", compact && "md:hidden")} />
                </Button>
              }
            >
              <DropdownOrganizations
                items={organizations.data ?? []}
                current={organizationId}
                change={changeOrganization}
              />
              <MenuItem
                onSelect={() => {
                  setMobile(false);
                  router.push("/organizations");
                }}
              >
                <Building2 className="size-4" /> Manage organizations
              </MenuItem>
            </Menu>
          </div>
          <nav className="grid gap-1" aria-label="Primary">
            {access.isSuccess &&
              !access.isError &&
              organizationNav
                .filter(
                  ({ capability }) => !capability || permissions(access.data.role)[capability],
                )
                .map(({ label, segment, icon }) => (
                  <NavLink
                    key={segment}
                    label={label}
                    href={base + segment}
                    icon={icon}
                    compact={compact}
                    active={segment ? pathname.startsWith(base + segment) : pathname === base}
                    close={() => setMobile(false)}
                  />
                ))}
            <div className="my-2 border-t border-line" />
            {globalNav.map(({ label, href, icon }) => (
              <NavLink
                key={href}
                label={label}
                href={href}
                icon={icon}
                compact={compact}
                active={pathname === href}
                close={() => setMobile(false)}
              />
            ))}
          </nav>
          <div className={cn("mt-auto hidden pt-4 md:block", compact && "text-center")}>
            <Button
              variant="ghost"
              size={compact ? "icon" : "default"}
              className={cn("justify-start", !compact && "w-full")}
              aria-label={compact ? "Expand sidebar" : "Collapse sidebar"}
              onClick={() => setCompact(!compact)}
            >
              {compact ? (
                <PanelLeftOpen />
              ) : (
                <>
                  <PanelLeftClose /> Collapse sidebar
                </>
              )}
            </Button>
          </div>
        </aside>
        <div className="min-w-0">
          <header className="sticky top-0 z-10 flex h-14 items-center gap-3 border-b border-line bg-background px-3 md:px-6">
            <Button
              variant="ghost"
              size="icon"
              className="md:hidden"
              aria-label={mobile ? "Close navigation" : "Open navigation"}
              aria-controls="primary-sidebar"
              ref={navigationButton}
              aria-expanded={mobile}
              onClick={() => setMobile(!mobile)}
            >
              <MenuIcon />
            </Button>
            <nav
              className="flex min-w-0 flex-1 items-center gap-2 text-xs text-muted"
              aria-label="Breadcrumb"
            >
              <Link
                href="/organizations"
                className="hidden items-center gap-1 hover:text-foreground sm:inline-flex"
              >
                <Command className="size-3.5" /> Nexus
              </Link>
              <ChevronRight aria-hidden="true" className="hidden size-3 sm:block" />
              {org && (
                <>
                  <Link href={base} className="truncate hover:text-foreground">
                    {org.name}
                  </Link>
                  <ChevronRight aria-hidden="true" className="size-3 shrink-0" />
                </>
              )}
              <span className="truncate font-semibold text-foreground" aria-current="page">
                {page}
              </span>
            </nav>
            {access.isSuccess && preview.data && preview.data.length > 0 && (
              <span className="hidden sm:block">
                <Menu
                  align="end"
                  trigger={
                    <Button variant="ghost" size="small" aria-label="Select workspace">
                      <Folders /> Workspaces <ChevronDown />
                    </Button>
                  }
                >
                  {preview.data.map((workspace) => (
                    <MenuItem
                      key={workspace.id}
                      onSelect={() => router.push(`${base}/workspaces/${workspace.id}`)}
                    >
                      {workspace.name}
                    </MenuItem>
                  ))}
                  <MenuItem onSelect={() => router.push(`${base}/workspaces`)}>
                    View all workspaces
                  </MenuItem>
                </Menu>
              </span>
            )}
            <Button variant="ghost" size="icon" aria-label="Toggle theme" onClick={switchTheme}>
              <Sun className="[[data-theme=light]_&]:hidden" />
              <Moon className="hidden [[data-theme=light]_&]:block" />
            </Button>
            <Menu
              align="end"
              trigger={
                <Button
                  variant="secondary"
                  size="icon"
                  aria-label="Account menu"
                  className="size-8 min-h-8 bg-accent-surface text-accent"
                >
                  {user.username.slice(0, 2).toUpperCase()}
                </Button>
              }
            >
              <p className="max-w-48 truncate px-2.5 pt-2 pb-1 text-xs font-semibold text-muted">
                {user.username}
              </p>
              <MenuItem onSelect={() => router.push("/security")}>
                <Shield className="size-4" /> Profile & Security
              </MenuItem>
              <MenuItem
                danger
                onSelect={() => {
                  void session
                    .logout()
                    .catch(() =>
                      notice(
                        "Signed out here. Gateway revocation could not be confirmed.",
                        "alert",
                      ),
                    );
                  router.replace("/login");
                }}
              >
                <LogOut className="size-4" /> Sign out
              </MenuItem>
            </Menu>
          </header>
          <main
            id="main-content"
            className="mx-auto grid w-full max-w-[90rem] gap-6 px-4 py-7 md:px-8 xl:px-10"
          >
            {children}
          </main>
        </div>
      </div>
    </Tooltip.Provider>
  );
}

function DropdownOrganizations({
  items,
  current,
  change,
}: {
  items: { id: string; name: string }[];
  current?: string;
  change: (id: string) => void;
}) {
  return (
    <div className="max-h-64 overflow-y-auto">
      {items.map((item) => (
        <MenuItem key={item.id} active={item.id === current} onSelect={() => change(item.id)}>
          {item.name}
        </MenuItem>
      ))}
    </div>
  );
}

export type { Role };
