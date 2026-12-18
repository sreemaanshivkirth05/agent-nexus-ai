"use client";

import { CircleAlert, CircleCheck, Clipboard, Inbox } from "lucide-react";
import { type ReactNode, useState } from "react";
import { ApiError } from "@/lib/api";
import { cn } from "@/lib/utils";
import { Button } from "./button";

export function Badge({
  children,
  tone = "neutral",
}: {
  children: ReactNode;
  tone?: "neutral" | "accent" | "success" | "warning" | "danger";
}) {
  const tones = {
    neutral: "border-line bg-raised text-muted",
    accent: "border-accent/30 bg-accent-surface text-accent",
    success: "border-success/25 bg-success/10 text-success",
    warning: "border-warning/25 bg-warning/10 text-warning",
    danger: "border-danger/25 bg-danger/10 text-danger",
  };
  return (
    <span
      className={cn(
        "inline-flex items-center gap-1.5 rounded-md border px-2 py-0.5 text-xs font-medium",
        tones[tone],
      )}
    >
      {children}
    </span>
  );
}

export function Copy({ value, label }: { value: string; label: string }) {
  const [copy, setCopy] = useState("ready");
  return (
    <Button
      variant="ghost"
      size="small"
      aria-label={label}
      onClick={async () => {
        try {
          await navigator.clipboard.writeText(value);
          setCopy("copied");
        } catch {
          setCopy("failed");
        }
      }}
    >
      {copy === "copied" ? <CircleCheck /> : <Clipboard />}
      <span aria-live="polite">
        {copy === "copied" ? "Copied" : copy === "failed" ? "Copy unavailable" : "Copy"}
      </span>
    </Button>
  );
}

export function ErrorNotice({ error, retry }: { error: unknown; retry?: () => unknown }) {
  const problem = error instanceof ApiError ? error : undefined;
  return (
    <div role="alert" className="rounded-[var(--radius)] border border-danger/30 bg-danger/5 p-4">
      <p className="flex items-start gap-2 text-danger">
        <CircleAlert className="mt-0.5 size-4 shrink-0" />
        {problem?.message ?? "Something went wrong. Try again."}
      </p>
      {problem?.retryAfter && (
        <p className="mt-1 text-xs text-muted">Retry after {problem.retryAfter} seconds.</p>
      )}
      {problem?.requestId && (
        <div className="mt-2 flex flex-wrap items-center gap-2 text-xs text-muted">
          <code className="break-all">{problem.requestId}</code>
          <Copy value={problem.requestId} label="Copy request ID" />
        </div>
      )}
      {retry && (
        <Button variant="secondary" size="small" className="mt-2" onClick={() => retry()}>
          Try again
        </Button>
      )}
    </div>
  );
}

export function Empty({
  title,
  detail,
  children,
}: {
  title: string;
  detail: string;
  children?: ReactNode;
}) {
  return (
    <div className="grid min-h-40 place-content-center justify-items-center gap-2 rounded-[var(--radius)] border border-dashed border-line p-6 text-center">
      <Inbox aria-hidden="true" className="size-5 text-accent" />
      <p className="font-semibold">{title}</p>
      <p className="max-w-sm text-sm text-muted">{detail}</p>
      {children}
    </div>
  );
}

export function Loading({ label = "Loading", rows = 3 }: { label?: string; rows?: number }) {
  return (
    <div
      role="status"
      aria-label={label}
      className="grid gap-3 rounded-[var(--radius)] border border-line p-5"
    >
      {Array.from({ length: rows }, (_, index) => (
        <div aria-hidden="true" key={index} className="h-7 animate-pulse rounded bg-raised" />
      ))}
    </div>
  );
}
