import { Waypoints } from "lucide-react";

export function Brand({ compact = false }: { compact?: boolean }) {
  return (
    <span className="inline-flex min-w-0 items-center gap-2.5">
      <span className="grid size-8 shrink-0 place-items-center rounded-md bg-accent-surface text-accent">
        <Waypoints className="size-[19px]" aria-hidden="true" />
      </span>
      {!compact && <span className="truncate text-sm font-bold tracking-tight">Agent Nexus</span>}
    </span>
  );
}
