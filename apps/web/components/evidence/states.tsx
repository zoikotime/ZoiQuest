"use client";

import { Ban, Check, Copy, Inbox, TriangleAlert } from "lucide-react";
import { useState, type ReactNode } from "react";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import type { UiStatus } from "@/lib/status";
import { cn } from "@/lib/utils";
import { StatusBadge } from "./badges";

export function Skeleton({ className }: { className?: string }) {
  return <div aria-hidden className={cn("animate-pulse rounded bg-line/70", className)} />;
}

/** StatusSkeleton: keeps the page frame and never shows zeros. `narrow` stands in for one area of a page. */
export function StatusSkeleton({ label, narrow }: { label: string; narrow?: boolean }) {
  return (
    <div role="status" className="space-y-5">
      <span className="sr-only">{label}</span>
      <div className={cn("grid gap-4 sm:grid-cols-2", !narrow && "xl:grid-cols-4")}>
        {[0, 1, 2, 3].map((i) => (
          <Card key={i} className="space-y-4 p-5">
            <Skeleton className="h-3 w-28" />
            <Skeleton className="h-8 w-24" />
            <Skeleton className="h-3 w-full" />
          </Card>
        ))}
      </div>
      <div className={cn("grid gap-5", !narrow && "xl:grid-cols-3")}>
        {!narrow && (
          <Card className="space-y-6 p-5 xl:col-span-2">
            <Skeleton className="h-4 w-56" />
            {[0, 1, 2, 3].map((i) => (
              <div key={i} className="space-y-2.5">
                <Skeleton className="h-3 w-32" />
                <Skeleton className="h-7 w-full" />
              </div>
            ))}
          </Card>
        )}
        <Card className="space-y-5 p-5">
          <Skeleton className="h-4 w-36" />
          {[0, 1, 2, 3].map((i) => (
            <Skeleton key={i} className="h-11 w-full" />
          ))}
        </Card>
      </div>
    </div>
  );
}

export function CopyId({ id }: { id: string }) {
  const [copied, setCopied] = useState(false);
  return (
    <button
      type="button"
      onClick={async () => {
        try {
          await navigator.clipboard.writeText(id);
          setCopied(true);
        } catch {
          setCopied(false);
        }
      }}
      className="inline-flex min-h-6 max-w-full items-center gap-1.5 rounded border border-line bg-sunken px-2 font-mono text-xs text-ink-soft hover:bg-line/60"
    >
      <span className="truncate">{id}</span>
      {copied ? <Check className="size-3 shrink-0" aria-hidden /> : <Copy className="size-3 shrink-0" aria-hidden />}
      <span className="sr-only" aria-live="polite">
        {copied ? "Copied" : "Copy reference ID"}
      </span>
    </button>
  );
}

function StateCard({
  icon,
  title,
  children,
  requestId,
  actions,
  role,
}: {
  icon: ReactNode;
  title: string;
  children: ReactNode;
  requestId?: string;
  actions?: ReactNode;
  role?: "alert";
}) {
  return (
    <Card role={role} className="px-6 py-14">
      <div className="mx-auto flex max-w-lg flex-col items-center text-center">
        <span className="mb-4 flex size-11 items-center justify-center rounded-full bg-sunken text-ink-soft [&_svg]:size-5">
          {icon}
        </span>
        <h2 className="text-lg font-semibold text-balance">{title}</h2>
        <div className="mt-2 text-pretty text-ink-soft">{children}</div>
        {actions && <div className="mt-5 flex flex-wrap justify-center gap-2">{actions}</div>}
        {requestId && (
          <div className="mt-6 flex max-w-full flex-wrap items-center justify-center gap-2 text-xs text-ink-muted">
            Reference <CopyId id={requestId} />
          </div>
        )}
      </div>
    </Card>
  );
}

export function EmptyState({ title, reason, requestId, actions }: { title: string; reason: string; requestId?: string; actions?: ReactNode }) {
  return (
    <StateCard icon={<Inbox aria-hidden />} title={title} requestId={requestId} actions={actions}>
      <p>{reason}</p>
    </StateCard>
  );
}

/** RightsGuard's blocked view: says what is blocked and why, never a blank. */
export function UnavailableState({ status, title, reason, requestId, actions }: { status: UiStatus; title: string; reason: string; requestId?: string; actions?: ReactNode }) {
  return (
    <StateCard icon={<Ban aria-hidden />} title={title} requestId={requestId} actions={actions}>
      <div className="mb-3">
        <StatusBadge status={status} />
      </div>
      <p>{reason}</p>
    </StateCard>
  );
}

export function ErrorState({ title = "This page could not be loaded", message, requestId, onRetry }: { title?: string; message: string; requestId?: string; onRetry?: () => void }) {
  return (
    <StateCard
      role="alert"
      icon={<TriangleAlert aria-hidden />}
      title={title}
      requestId={requestId}
      actions={onRetry && <Button variant="primary" onClick={onRetry}>Try again</Button>}
    >
      <p>{message} No results are shown, because missing data is not a zero result.</p>
    </StateCard>
  );
}
