"use client";

import { ChevronLeft, ChevronRight, Radio } from "lucide-react";
import Link from "next/link";
import { useState, type ReactNode } from "react";
import { EmptyState, ErrorState, StatusSkeleton } from "@/components/evidence/states";
import { PageHeader } from "@/components/shell/page-header";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { formatNumber } from "@/lib/format";
import type { Tone } from "@/lib/status";
import { cn } from "@/lib/utils";
import {
  ApiError,
  COVERAGE_REASON,
  CRAWL_STATUS,
  siteStatusText,
  words,
  type Coverage,
  type Mode,
  type Severity,
} from "@/lib/website";
import { useOrganization, type ZqResult } from "./hooks";

/** The header every Website Intelligence page shares: live data, from the organization's own API. */
export function WebsiteFrame({
  title,
  description,
  parent,
  actions,
  children,
}: {
  title: string;
  description: string;
  parent?: boolean;
  actions?: ReactNode;
  children: ReactNode;
}) {
  const { organization, me } = useOrganization();
  return (
    <>
      <PageHeader
        title={title}
        description={description}
        parent={parent}
        status={
          <>
            <Badge tone="positive">Live data</Badge>
            <Badge tone="info">In development</Badge>
          </>
        }
        actions={actions}
      />
      <div className="flex flex-wrap items-center gap-x-4 gap-y-1 rounded-card border border-line-strong bg-sunken px-4 py-2.5 text-[0.8125rem] text-ink-soft">
        <Radio className="size-4 shrink-0 text-teal-deep" aria-hidden />
        <span>
          Results come from ZoiQuest&apos;s own crawls and checks.{" "}
          {organization ? (
            <>
              Organization: <strong className="font-semibold text-ink">{organization.name}</strong>
              {me.data?.user.testIdentity && " (development test identity)"}.
            </>
          ) : (
            "Connecting to the ZoiQuest API."
          )}{" "}
          Release stage G2, proposed: not released to customers.
        </span>
      </div>
      {children}
    </>
  );
}

/** Loading, failure and missing states for one read; the data otherwise. */
export function ZqView<T>({
  query,
  label,
  children,
  missing,
}: {
  query: ZqResult<T>;
  label: string;
  children: (data: T) => ReactNode;
  /** A 409 the API sends for a known not-yet state, such as checks not run: shown as missing data. */
  missing?: (error: ApiError) => { title: string; reason: string } | null;
}) {
  if (query.error) {
    const error = query.error;
    if (error instanceof ApiError && missing) {
      const shown = missing(error);
      if (shown) return <EmptyState title={shown.title} reason={shown.reason} requestId={error.requestId ?? undefined} />;
    }
    const signIn = error instanceof ApiError && error.code === "sign_in_unavailable";
    return (
      <ErrorState
        title={signIn ? "Website data is not connected" : undefined}
        message={error.message}
        requestId={error instanceof ApiError ? (error.requestId ?? undefined) : undefined}
        onRetry={signIn ? undefined : () => void query.refetch()}
      />
    );
  }
  if (query.isPending || query.data === undefined) return <StatusSkeleton label={`Loading ${label}`} />;
  return <>{children(query.data)}</>;
}

export const SEVERITY_TONE: Record<Severity, Tone> = { critical: "critical", high: "critical", medium: "caution", low: "neutral" };

export function SeverityBadge({ severity }: { severity: Severity }) {
  return <Badge tone={SEVERITY_TONE[severity]}>{words(severity)}</Badge>;
}

export function ModeBadge({ mode }: { mode: Mode }) {
  return mode === "owned" ? <Badge tone="positive">Owned site</Badge> : <Badge tone="modeled">Public analysis, not owned</Badge>;
}

/** A site's status. Pass the mode: a public site is revoked only when its owner opts out. */
export function SiteStatusBadge({ status, mode }: { status: string; mode?: Mode }) {
  const tone: Tone = status === "authorized" ? "positive" : status === "proof_expired" || status === "revoked" ? "critical" : "caution";
  return <Badge tone={tone}>{siteStatusText(status, mode)}</Badge>;
}

export function CrawlStatusBadge({ status }: { status: string }) {
  const tone: Tone = status === "completed" ? "positive" : status === "failed" ? "critical" : status === "cancelled" ? "neutral" : "info";
  return <Badge tone={tone}>{CRAWL_STATUS[status] ?? words(status)}</Badge>;
}

export function CoverageBadge({ coverage }: { coverage: Coverage | null | undefined }) {
  if (!coverage?.state) return <Badge>Coverage not recorded</Badge>;
  const tone: Tone = coverage.state === "complete" ? "positive" : coverage.state === "partial" ? "caution" : "critical";
  const reason = coverage.reason ? (COVERAGE_REASON[coverage.reason] ?? words(coverage.reason).toLowerCase()) : null;
  return (
    <Badge tone={tone}>
      {coverage.state === "complete" ? "Complete coverage" : `${words(coverage.state)} coverage${reason ? `: ${reason}` : ""}`}
    </Badge>
  );
}

/** A figure with its label; a missing value says so instead of showing 0. */
export function Stat({ label, value, hint, tone }: { label: string; value: number | string | null | undefined; hint?: ReactNode; tone?: "critical" }) {
  const missing = value === null || value === undefined;
  return (
    <div className="rounded-card border border-line bg-surface px-4 py-3">
      <p className="text-[0.8125rem] text-ink-soft">{label}</p>
      <p className={cn("mt-1 text-2xl font-semibold tabular-nums", missing && "text-base font-medium text-ink-muted", tone === "critical" && !missing && value !== 0 && "text-rose-deep")}>
        {missing ? "Not available" : typeof value === "number" ? formatNumber(value) : value}
      </p>
      {hint && <p className="mt-1 text-xs text-ink-muted">{hint}</p>}
    </div>
  );
}

function isSample(value: unknown): value is { items: unknown[]; total: number | null } {
  return Boolean(value && typeof value === "object" && "items" in value && Array.isArray((value as { items: unknown }).items));
}

function Value({ value }: { value: unknown }): ReactNode {
  if (value === null || value === undefined) return <span className="text-ink-muted">Not recorded</span>;
  if (typeof value === "boolean") return value ? "Yes" : "No";
  if (typeof value === "number") return formatNumber(value);
  if (typeof value === "string") return <span className="break-all">{value}</span>;
  if (isSample(value)) {
    const { items, total } = value;
    return (
      <div>
        {items.length === 0 ? (
          <span className="text-ink-muted">None</span>
        ) : (
          <ul className="list-disc space-y-0.5 ps-5">
            {items.map((item, index) => (
              <li key={index}>
                <Value value={item} />
              </li>
            ))}
          </ul>
        )}
        {total !== null && total !== undefined && total > items.length && (
          <p className="mt-1 text-xs text-ink-muted">
            {formatNumber(items.length)} of {formatNumber(total)} shown
          </p>
        )}
        {total === null && <p className="mt-1 text-xs text-ink-muted">The total is not known.</p>}
      </div>
    );
  }
  if (Array.isArray(value)) {
    if (value.length === 0) return <span className="text-ink-muted">None</span>;
    return (
      <ol className="list-decimal space-y-0.5 ps-5">
        {value.map((item, index) => (
          <li key={index}>
            <Value value={item} />
          </li>
        ))}
      </ol>
    );
  }
  return <EvidenceList evidence={value as Record<string, unknown>} nested />;
}

/** A finding's stored evidence, as labelled values. Nothing is left out or summarised. */
export function EvidenceList({ evidence, nested }: { evidence: Record<string, unknown>; nested?: boolean }) {
  const entries = Object.entries(evidence);
  if (entries.length === 0) return <p className="text-ink-muted">No evidence values were stored.</p>;
  return (
    <dl className={cn("grid gap-x-6 gap-y-2 sm:grid-cols-[minmax(9rem,max-content)_1fr]", nested && "rounded-md bg-sunken p-3")}>
      {entries.map(([key, value]) => (
        <div key={key} className="contents">
          <dt className="font-medium text-ink-soft">{words(key.replace(/([a-z])([A-Z])/g, "$1_$2").toLowerCase())}</dt>
          <dd className="min-w-0">
            <Value value={value} />
          </dd>
        </div>
      ))}
    </dl>
  );
}

/** Next and previous pages of a list the API pages by cursor. */
export function useCursor() {
  const [stack, setStack] = useState<string[]>([]);
  const cursor = stack.at(-1) ?? null;
  return {
    cursor,
    page: stack.length + 1,
    next: (value: string) => setStack((s) => [...s, value]),
    previous: () => setStack((s) => s.slice(0, -1)),
    reset: () => setStack([]),
  };
}

export function CursorPager({
  label,
  page,
  nextCursor,
  onNext,
  onPrevious,
  total,
  shown,
}: {
  label: string;
  page: number;
  nextCursor: string | null;
  onNext: (cursor: string) => void;
  onPrevious: () => void;
  total: number | null;
  shown: number;
}) {
  return (
    <nav aria-label={`${label} pages`} className="flex flex-wrap items-center justify-between gap-3 border-t border-line px-5 py-3 text-[0.8125rem] text-ink-soft">
      <span>
        Page {page}
        {total !== null && ` · ${formatNumber(shown)} shown of ${formatNumber(total)}`}
      </span>
      <span className="flex gap-2">
        <Button size="sm" onClick={onPrevious} disabled={page === 1}>
          <ChevronLeft aria-hidden /> Previous
        </Button>
        <Button size="sm" onClick={() => nextCursor && onNext(nextCursor)} disabled={!nextCursor}>
          Next <ChevronRight aria-hidden />
        </Button>
      </span>
    </nav>
  );
}

/**
 * A link within the analysis. Always underlined, so colour is never the only sign of a link. On its
 * own it is at least 24 px high, a target large enough to hit; inside a sentence (`inline`) it keeps
 * the line's height, which WCAG 2.5.8 allows.
 */
export function TextLink({ href, children, inline = false }: { href: string; children: ReactNode; inline?: boolean }) {
  return (
    <Link
      href={href}
      className={cn(
        "text-cobalt-deep underline decoration-cobalt-deep/40 underline-offset-4 wrap-anywhere hover:decoration-current",
        !inline && "inline-flex min-h-6 items-center",
      )}
    >
      {children}
    </Link>
  );
}

/** A message after an action: what happened, or why it was refused, with the reference. */
export function ActionResult({ error, success }: { error: Error | null; success?: string | null }) {
  if (error) {
    return (
      <p role="alert" className="rounded-md bg-rose-wash px-3 py-2 text-[0.8125rem] text-rose-deep">
        {error.message}
        {error instanceof ApiError && error.requestId && <span className="ms-2 text-xs">Reference {error.requestId}</span>}
      </p>
    );
  }
  if (success) {
    return (
      <p role="status" className="rounded-md bg-teal-wash px-3 py-2 text-[0.8125rem] text-teal-deep">
        {success}
      </p>
    );
  }
  return null;
}

export const inputClass =
  "h-9 w-full rounded-md border border-line-strong bg-surface px-3 text-sm text-ink placeholder:text-ink-muted focus-visible:outline-2 focus-visible:outline-cobalt";
