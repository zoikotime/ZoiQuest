"use client";

import { ArrowDown, ArrowUp, ChevronLeft, ChevronRight, CircleQuestionMark, Minus, Search, TriangleAlert, X } from "lucide-react";
import { Tooltip } from "radix-ui";
import { Children, cloneElement, isValidElement, useEffect, useId, useRef, useState, type ReactNode } from "react";
import { EmptyState, ErrorState, Skeleton, StatusSkeleton } from "@/components/evidence/states";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardHeader } from "@/components/ui/card";
import type { ZqResult } from "@/features/website/hooks";
import { Dash, TextLink, inputClass } from "@/features/website/ui";
import { COUNTRIES } from "@/lib/countries";
import { formatDateTime, formatNumber } from "@/lib/format";
import {
  EVIDENCE_CLASS,
  IMPORT_STATUS,
  INTENT_HELP,
  METRIC_HELP,
  OPPORTUNITY_STATUS,
  ORIGIN_HINT,
  ORIGIN_LABEL,
  RUN_STATUS,
  activityText,
  inBackground,
  intentLabel,
  type Activity,
  type MetricTerm,
  type Movement,
} from "@/lib/search";
import type { Tone } from "@/lib/status";
import { cn } from "@/lib/utils";
import { ApiError } from "@/lib/website";

export const LANGUAGES = [
  { value: "en", label: "English" },
  { value: "de", label: "German" },
  { value: "fr", label: "French" },
  { value: "es", label: "Spanish" },
  { value: "it", label: "Italian" },
  { value: "nl", label: "Dutch" },
  { value: "pt", label: "Portuguese" },
  { value: "sv", label: "Swedish" },
  { value: "pl", label: "Polish" },
  { value: "hi", label: "Hindi" },
  { value: "ja", label: "Japanese" },
];
export const languageName = (code: string) => LANGUAGES.find((l) => l.value === code)?.label ?? code;

// Reads --------------------------------------------------------------------------------------------

const NOT_CONNECTED_TITLE = "Search data is not connected";
const NOT_CONNECTED_REASON =
  "Sign-in is not available yet, and no development identity is set, so no search data can be loaded.";

const isSignIn = (error: Error | null) => error instanceof ApiError && error.code === "sign_in_unavailable";

/** A failed read. Without a signed-in identity it says that search data is not connected. */
export function QueryError({ error, onRetry }: { error: Error; onRetry?: () => void }) {
  const signIn = isSignIn(error);
  return (
    <ErrorState
      title={signIn ? NOT_CONNECTED_TITLE : undefined}
      message={signIn ? NOT_CONNECTED_REASON : error.message}
      requestId={error instanceof ApiError ? (error.requestId ?? undefined) : undefined}
      onRetry={signIn ? undefined : onRetry}
    />
  );
}

/** Stands in for what is loading: a title and a few lines, or headline figures and charts where the page opens with them. */
export function Placeholder({ label, figures }: { label: string; figures?: boolean }) {
  if (figures) return <StatusSkeleton label={label} />;
  return (
    <Card role="status">
      <span className="sr-only">{label}</span>
      <div className="space-y-2 px-5 py-4">
        <Skeleton className="h-4 w-44" />
        <Skeleton className="h-3 w-72 max-w-full" />
      </div>
      {[0, 1, 2].map((row) => (
        <div key={row} className="flex items-center justify-between gap-4 border-t border-line px-5 py-4">
          <Skeleton className="h-4 w-2/5" />
          <Skeleton className="h-4 w-24" />
        </div>
      ))}
    </Card>
  );
}

/**
 * Loading, failure and missing states for one read; the data otherwise. A part of a page (`part`) shows
 * its state in its own place, so the rest of the page stays readable when one read fails.
 */
export function SearchView<T>({
  query,
  label,
  children,
  missing,
  part,
  figures,
}: {
  query: ZqResult<T>;
  label: string;
  children: (data: T) => ReactNode;
  /** A known not-yet state the API answers with an error, shown as missing data instead. */
  missing?: (error: ApiError) => { title: string; reason: string } | null;
  part?: boolean;
  /** The page opens with headline figures, so its placeholder does too. */
  figures?: boolean;
}) {
  if (query.error) {
    if (query.error instanceof ApiError && missing) {
      const shown = missing(query.error);
      if (shown) return <EmptyState title={shown.title} reason={shown.reason} requestId={query.error.requestId ?? undefined} />;
    }
    if (!part) return <QueryError error={query.error} onRetry={() => void query.refetch()} />;
    return (
      <div role="alert" className="flex flex-wrap items-center gap-3 border-t border-line px-5 py-4 text-[0.8125rem] text-ink-soft">
        <TriangleAlert className="size-4 shrink-0 text-amber" aria-hidden />
        <span className="min-w-0 flex-1">
          <span className="font-medium text-ink">Could not load {label}.</span> {query.error.message}
        </span>
        <Button size="sm" onClick={() => void query.refetch()}>Try again</Button>
      </div>
    );
  }
  if (query.isPending || query.data === undefined) {
    if (!part) return <Placeholder label={`Loading ${label}`} figures={figures} />;
    return (
      <div role="status" className="space-y-3 border-t border-line px-5 py-5">
        <span className="sr-only">Loading {label}</span>
        <Skeleton className="h-4 w-2/3" />
        <Skeleton className="h-4 w-full" />
        <Skeleton className="h-4 w-5/6" />
      </div>
    );
  }
  return <>{children(query.data)}</>;
}

// Explanations -------------------------------------------------------------------------------------

/**
 * What a word means, on a small button beside it. It opens on hover, on keyboard focus and on a tap:
 * a tooltip alone would never open on a touch screen.
 */
export function Explain({ label, children, className }: { label: string; children: ReactNode; className?: string }) {
  const [open, setOpen] = useState(false);
  return (
    <Tooltip.Root open={open} onOpenChange={setOpen}>
      <Tooltip.Trigger asChild>
        <button
          type="button"
          aria-label={`About ${label}`}
          // Radix closes a tooltip on a press. This one is there to be pressed.
          onPointerDown={(event) => event.preventDefault()}
          onClick={(event) => {
            event.preventDefault();
            setOpen(true);
          }}
          className={cn("inline-flex size-6 shrink-0 items-center justify-center rounded text-ink-muted hover:text-ink", className)}
        >
          <CircleQuestionMark className="size-3.5" aria-hidden />
        </button>
      </Tooltip.Trigger>
      <Tooltip.Portal>
        <Tooltip.Content
          sideOffset={4}
          collisionPadding={12}
          className="z-60 max-w-72 rounded-md bg-navy px-3 py-2 text-xs leading-5 text-white shadow-float"
        >
          {children}
        </Tooltip.Content>
      </Tooltip.Portal>
    </Tooltip.Root>
  );
}

/** A figure's name with what it means beside it. */
export function MetricName({ term, children }: { term: MetricTerm; children?: ReactNode }) {
  const { label, text } = METRIC_HELP[term];
  return (
    <span className="inline-flex items-center gap-0.5">
      {children ?? label}
      <Explain label={label}>{text}</Explain>
    </span>
  );
}

// Figures ------------------------------------------------------------------------------------------

/** How a figure moved: an arrow, words and colour together, so none of them carries it alone. */
export function Move({ value, className }: { value: Movement | null; className?: string }) {
  if (!value) return null;
  const Icon = value.trend === "same" ? Minus : value.trend === "better" ? ArrowUp : ArrowDown;
  return (
    <span
      className={cn(
        "inline-flex items-center gap-1 font-medium whitespace-nowrap",
        value.trend === "better" ? "text-teal-deep" : value.trend === "worse" ? "text-rose-deep" : "text-ink-muted",
        className,
      )}
    >
      <Icon className="size-3.5 shrink-0" aria-hidden />
      {value.text}
      {value.trend !== "same" && <span className="sr-only">, {value.trend}</span>}
    </span>
  );
}

/** Headline figures side by side: two to a line, the last of an odd number across it, and all on one line where there is room. */
export function KpiGrid({ children }: { children: ReactNode }) {
  const count = Children.toArray(children).length;
  return (
    <div
      className={cn(
        "grid gap-3 min-[22rem]:grid-cols-2 sm:gap-4",
        count % 2 === 1 && "min-[22rem]:*:last:col-span-2",
        count === 3 && "xl:grid-cols-3 xl:*:last:col-span-1",
        count === 4 && "xl:grid-cols-4",
      )}
    >
      {children}
    </div>
  );
}

/** One headline figure: its name, what it means, how it moved, and where to see what is behind it. */
export function Kpi({
  label,
  help,
  value,
  missing,
  change,
  sub,
  href,
  linkLabel,
  small,
}: {
  label: string;
  help?: ReactNode;
  /** Null when it is not known: shown as a dash with its reason, never as 0. */
  value: ReactNode;
  missing?: string;
  change?: Movement | null;
  sub?: ReactNode;
  href?: string;
  linkLabel?: string;
  /** For words, or for more figures than a page has headlines. */
  small?: boolean;
}) {
  return (
    <Card className="flex flex-col px-4 py-3.5 sm:px-5 sm:py-4">
      <p className="flex min-h-6 items-center gap-0.5 text-[0.8125rem] font-medium text-ink-soft">
        {label}
        {help && <Explain label={label}>{help}</Explain>}
      </p>
      <p className={cn("mt-1 font-semibold tracking-tight wrap-anywhere text-ink", small ? "text-2xl" : "text-2xl/9 sm:text-4xl", value === null && "text-ink-muted")}>
        {value ?? <Dash label={missing ?? "Not available"} />}
      </p>
      {change && <p className="mt-1 text-[0.8125rem]"><Move value={change} /></p>}
      {(sub || (value === null && missing)) && <p className="mt-1 text-xs text-ink-muted">{sub ?? missing}</p>}
      {href && linkLabel && (
        <p className="mt-auto pt-2 text-[0.8125rem]">
          <TextLink href={href}>{linkLabel}</TextLink>
        </p>
      )}
    </Card>
  );
}

/** A number, or why it is missing. Never 0 in place of a missing value. */
export function Figure({ value, missing = "Not available", format }: { value: number | null | undefined; missing?: string; format?: (n: number) => string }) {
  if (value === null || value === undefined) return <Dash label={missing} />;
  return <span className="tabular-nums">{format ? format(value) : formatNumber(value)}</span>;
}

/** How many of something are done, in words with a thin bar that shows the share at a glance. */
export function Coverage({ part, whole }: { part: number; whole: number }) {
  return (
    <span className="inline-block min-w-20 text-end">
      <span className={part === 0 ? "text-ink-muted" : undefined}>{part === 0 ? "None yet" : `${formatNumber(part)} of ${formatNumber(whole)}`}</span>
      <span aria-hidden className="mt-1 block h-1 overflow-hidden rounded-full bg-line">
        <span className="block h-full rounded-full bg-cobalt" style={{ width: `${whole > 0 ? Math.round((part / whole) * 100) : 0}%` }} />
      </span>
    </span>
  );
}

// Badges -------------------------------------------------------------------------------------------

export function OriginBadge({ origin }: { origin: string }) {
  const tone: Tone = origin === "gsc" ? "positive" : origin === "import" ? "info" : origin === "generated" ? "modeled" : "neutral";
  return (
    <span title={ORIGIN_HINT[origin]}>
      <Badge tone={tone}>{ORIGIN_LABEL[origin] ?? origin}</Badge>
    </span>
  );
}

/** What the searcher wants. Before it is classified there is nothing to stress, so it is plain text and not a badge. */
export function IntentBadge({ intent, method }: { intent: string | null; method?: string | null }) {
  if (intent === null) return <span className="whitespace-nowrap text-ink-muted">{intentLabel(null)}</span>;
  return (
    <span className="inline-flex flex-wrap items-center gap-1" title={INTENT_HELP[intent]?.text}>
      <Badge tone={intent === "ambiguous" ? "caution" : intent !== "unknown" ? "info" : "neutral"}>{intentLabel(intent)}</Badge>
      {method === "manual" && <span className="text-xs text-ink-muted">set by hand</span>}
    </span>
  );
}

export function EvidenceBadge({ evidenceClass }: { evidenceClass: string }) {
  const tone: Tone = evidenceClass === "measured" ? "positive" : evidenceClass === "imported" ? "info" : "neutral";
  return <Badge tone={tone}>{EVIDENCE_CLASS[evidenceClass] ?? evidenceClass}</Badge>;
}

export function RunBadge({ status }: { status: string }) {
  const tone: Tone = status === "completed" ? "positive" : status === "failed" ? "critical" : status === "cancelled" ? "neutral" : "info";
  return <Badge tone={tone}>{RUN_STATUS[status] ?? status}</Badge>;
}

export function ImportBadge({ status }: { status: string }) {
  const tone: Tone = status === "committed" ? "positive" : status === "failed" ? "critical" : status === "staged" || inBackground({ status }) ? "info" : "neutral";
  return <Badge tone={tone}>{IMPORT_STATUS[status] ?? status}</Badge>;
}

export function StatusBadge({ status }: { status: string }) {
  const tone: Tone = status === "open" ? "info" : status === "accepted" ? "positive" : "neutral";
  return <Badge tone={tone}>{OPPORTUNITY_STATUS[status] ?? status}</Badge>;
}

/** A manually entered address: ZoiQuest has not visited it, so it is never shown as verified. */
export function NotCheckedBadge() {
  return (
    <span title="Entered by a person. ZoiQuest has not visited this address, so whether it exists, is indexable or is canonical is not known.">
      <Badge>Address not checked</Badge>
    </span>
  );
}

// Choices ------------------------------------------------------------------------------------------

/** Switches between the views of one page or card. */
export function ViewTabs<V extends string>({
  label,
  value,
  options,
  onChange,
}: {
  label: string;
  value: V;
  options: { value: V; label: string; count?: number | null }[];
  onChange: (value: V) => void;
}) {
  return (
    <div role="tablist" aria-label={label} className="inline-flex w-fit max-w-full flex-wrap gap-1 rounded-lg bg-sunken p-1">
      {options.map((option) => (
        <button
          key={option.value}
          type="button"
          role="tab"
          aria-selected={option.value === value}
          onClick={() => onChange(option.value)}
          className={cn(
            "inline-flex min-h-8 items-center gap-1.5 rounded-md px-3 py-1 text-[0.8125rem] font-medium",
            option.value === value ? "bg-surface text-ink shadow-card" : "text-ink-soft hover:text-ink",
          )}
        >
          {option.label}
          {option.count !== undefined && option.count !== null && <span className="text-xs text-ink-muted tabular-nums">{formatNumber(option.count)}</span>}
        </button>
      ))}
    </div>
  );
}

/** Narrows a list to one kind, with how many there are of each. */
export function Chips<V extends string>({
  label,
  value,
  options,
  onChange,
}: {
  label: string;
  value: V;
  options: { value: V; label: string; count?: number }[];
  onChange: (value: V) => void;
}) {
  return (
    <div role="radiogroup" aria-label={label} className="flex flex-wrap gap-1.5">
      {options.map((option) => {
        const on = option.value === value;
        return (
          <button
            key={option.value}
            type="button"
            role="radio"
            aria-checked={on}
            onClick={() => onChange(option.value)}
            className={cn(
              "inline-flex min-h-8 items-center gap-1.5 rounded-full border px-3 text-[0.8125rem] font-medium",
              on ? "border-cobalt bg-cobalt-wash text-cobalt-deep" : "border-line-strong bg-surface text-ink-soft hover:bg-sunken",
            )}
          >
            {option.label}
            {option.count !== undefined && <span className="rounded bg-sunken px-1.5 text-xs text-ink-soft tabular-nums">{formatNumber(option.count)}</span>}
          </button>
        );
      })}
    </div>
  );
}

/** Finds rows by their words, a moment after the person stops typing, or at once with Enter. */
export function SearchBox({ label, value, onSearch, placeholder = label, className }: { label: string; value: string; onSearch: (text: string) => void; placeholder?: string; className?: string }) {
  const [typed, setTyped] = useState(value);
  const [seen, setSeen] = useState(value);
  const [sent, setSent] = useState(value);
  const timer = useRef<ReturnType<typeof setTimeout>>(undefined);
  useEffect(() => () => clearTimeout(timer.current), []);
  // Changed from outside, such as by clearing the filters: the box follows. Its own searches come back
  // as `sent` and must not overwrite what was typed since.
  if (value !== seen) {
    setSeen(value);
    if (value !== sent) setTyped(value);
  }
  const search = (text: string) => {
    clearTimeout(timer.current);
    setSent(text.trim());
    onSearch(text.trim());
  };
  return (
    <label className={cn("relative block", className)}>
      <span className="sr-only">{label}</span>
      <Search className="pointer-events-none absolute start-2.5 top-2 size-4 text-ink-muted" aria-hidden />
      <input
        type="search"
        value={typed}
        maxLength={300}
        placeholder={placeholder}
        onChange={(event) => {
          const text = event.target.value;
          setTyped(text);
          clearTimeout(timer.current);
          timer.current = setTimeout(() => search(text), 300);
        }}
        onKeyDown={(event) => {
          if (event.key !== "Enter") return;
          event.preventDefault();
          search(typed);
        }}
        className="h-8 w-full rounded-md border border-line-strong bg-surface ps-8 pe-2 text-[0.8125rem] placeholder:text-ink-muted"
      />
    </label>
  );
}

/** The filters above a list. On a phone they fill its lines, each as wide as its longest option, and the search box takes a line of its own. */
export const FILTER_ROW = "flex flex-wrap items-center gap-2 px-5 py-4";
export const FILTER_SEARCH = "max-sm:basis-full sm:min-w-44 sm:flex-1";
export const FILTER = "h-8 w-auto max-w-full text-[0.8125rem] max-sm:grow max-sm:ps-2 max-sm:pe-1";

/** The filters in use, each with a way to remove it, so a short list is never mistaken for a full one. */
export function ActiveFilters({ filters, onClear, className }: { filters: { key: string; text: string; onRemove: () => void }[]; onClear: () => void; className?: string }) {
  if (filters.length === 0) return null;
  return (
    <div className={cn("flex flex-wrap items-center gap-2 px-5 pb-3 text-[0.8125rem]", className)} role="group" aria-label="Filters in use">
      <span className="text-ink-muted">Showing only:</span>
      {filters.map((filter) => (
        <button
          key={filter.key}
          type="button"
          onClick={filter.onRemove}
          aria-label={`Remove filter: ${filter.text}`}
          className="inline-flex min-h-7 items-center gap-1.5 rounded-full border border-cobalt-mid bg-cobalt-wash ps-3 pe-2 font-medium text-cobalt-deep hover:border-cobalt"
        >
          {filter.text}
          <X className="size-3.5" aria-hidden />
        </button>
      ))}
      <button type="button" onClick={onClear} className="min-h-7 px-1 font-medium text-cobalt-deep underline underline-offset-4">
        Clear all
      </button>
    </div>
  );
}

// Layout -------------------------------------------------------------------------------------------

/** Detail that most people do not need, one click away. */
export function Details({ summary, children, className, open }: { summary: ReactNode; children: ReactNode; className?: string; open?: boolean }) {
  return (
    <details className={cn("group text-[0.8125rem]", className)} open={open}>
      <summary className="inline-flex min-h-6 list-none items-center gap-1 rounded font-medium text-ink-soft hover:text-ink [&::-webkit-details-marker]:hidden">
        <ChevronRight className="size-4 shrink-0 transition-transform group-open:rotate-90 rtl:rotate-180" aria-hidden />
        {summary}
      </summary>
      <div className="mt-2">{children}</div>
    </details>
  );
}

/** A part of a page that most visits do not need: named and explained, and read only once it is opened. */
export function Folded({ title, description, children, what = "it" }: { title: string; description: ReactNode; children: ReactNode; what?: "it" | "them" }) {
  const [open, setOpen] = useState(false);
  return (
    <Card>
      <CardHeader title={title} description={description}>
        <Button size="sm" aria-expanded={open} aria-label={`${open ? "Hide" : "Show"} ${what}: ${title}`} onClick={() => setOpen(!open)}>
          {open ? `Hide ${what}` : `Show ${what}`}
        </Button>
      </CardHeader>
      {open && children}
    </Card>
  );
}

/** Names with their values, one below the other. */
export function Facts({ children, className }: { children: ReactNode; className?: string }) {
  return <dl className={cn("grid gap-x-5 gap-y-2.5 text-[0.8125rem] sm:grid-cols-[minmax(6rem,max-content)_1fr]", className)}>{children}</dl>;
}
export function Fact({ label, children }: { label: ReactNode; children: ReactNode }) {
  return (
    <div className="sm:contents">
      <dt className="text-ink-soft">{label}</dt>
      <dd className="min-w-0 wrap-anywhere text-ink">{children}</dd>
    </div>
  );
}

/** What was done to a record, newest first, by whom and when. */
export function ChangeLog({ items, words = activityText }: { items: Activity[]; words?: (item: Activity) => ReactNode }) {
  if (items.length === 0) return <p className="text-ink-soft">Nothing has changed since it was made.</p>;
  return (
    <ul className="divide-y divide-line">
      {items.map((item, index) => (
        <li key={`${item.at}-${index}`} className="flex flex-wrap justify-between gap-x-4 gap-y-0.5 py-2 first:pt-0 last:pb-0">
          <span className="text-ink">{words(item)}</span>
          <span className="text-ink-muted">
            {item.by ?? "ZoiQuest"}, {formatDateTime(item.at)}
          </span>
        </li>
      ))}
    </ul>
  );
}

/** Nothing to list yet, or nothing left after filtering: what that means and what to do. */
export function EmptyNote({ title, children, actions, line = true }: { title: string; children?: ReactNode; actions?: ReactNode; line?: boolean }) {
  return (
    <div className={cn("px-6 py-10 text-center", line && "border-t border-line")}>
      <p className="font-medium text-ink">{title}</p>
      {children && <div className="mx-auto mt-1 max-w-xl text-[0.8125rem] text-ink-soft">{children}</div>}
      {actions && <div className="mt-4 flex flex-wrap justify-center gap-2">{actions}</div>}
    </div>
  );
}

/** Before a part of the console has any data: what it is for, how to start, and what it will show. Never sample figures. */
export function Welcome({ title, text, actions, parts }: { title: string; text: string; actions?: ReactNode; parts: { title: string; text: string }[] }) {
  return (
    <Card>
      <div className="px-6 py-8 text-center">
        <h2 className="text-lg font-semibold text-balance text-ink">{title}</h2>
        <p className="mx-auto mt-1 max-w-xl text-pretty text-ink-soft">{text}</p>
        {actions && <div className="mt-4 flex flex-wrap justify-center gap-2">{actions}</div>}
      </div>
      <ul className="grid gap-3 border-t border-line p-5 sm:grid-cols-2 xl:grid-cols-4">
        {parts.map((part) => (
          <li key={part.title} className="rounded-md border border-dashed border-line-strong px-4 py-3">
            <p className="font-medium text-ink">{part.title}</p>
            <p className="mt-1 text-[0.8125rem] text-ink-soft">{part.text}</p>
          </li>
        ))}
      </ul>
    </Card>
  );
}

export function Notice({ children, tone = "neutral", className }: { children: ReactNode; tone?: "neutral" | "caution"; className?: string }) {
  return (
    <div className={cn("rounded-md px-3 py-2 text-[0.8125rem]", tone === "caution" ? "bg-amber-wash text-amber-deep" : "bg-sunken text-ink-soft", className)}>
      {children}
    </div>
  );
}

/** Back to the list a record was opened from. */
export function BackLink({ href, children }: { href: string; children: ReactNode }) {
  return (
    <p className="mb-4 text-[0.8125rem]">
      <TextLink href={href}>
        <ChevronLeft className="-ms-1 size-4 rtl:rotate-180" aria-hidden />
        {children}
      </TextLink>
    </p>
  );
}

/** An item of a menu that opens from a button. */
export const MENU_ITEM =
  "flex min-h-9 cursor-pointer items-center gap-2 rounded px-2 py-1.5 text-[0.8125rem] text-ink outline-none data-highlighted:bg-cobalt-wash [&_svg]:size-4 [&_svg]:shrink-0";

/** The cells of the tables the pages write themselves, in the console's table style. */
export const TABLE = {
  region: "relative overflow-x-auto border-t border-line",
  table: "w-full text-[0.8125rem]",
  head: "bg-sunken text-ink-soft",
  th: "h-9 px-2.5 text-start font-medium first:ps-5 last:pe-5 sm:whitespace-nowrap",
  row: "border-t border-line align-middle hover:bg-sunken/60",
  td: "px-2.5 py-2.5 text-start first:ps-5 last:pe-5",
  number: "text-end tabular-nums",
  /** The cell that names its row: with less room than this its words would break in two. */
  name: "min-w-28 sm:min-w-40",
} as const;

/** A button that deletes, or takes access or figures away. */
export const DANGER = "border-rose/40 text-rose-deep hover:bg-rose-wash";

export const ADMIN_ONLY = "Only an admin of your organization can do this.";

// Form controls ------------------------------------------------------------------------------------

/** A labelled control. The hint describes the control (aria-describedby) and is not part of its name. */
export function Field({ label, hint, children, className }: { label: string; hint?: string; children: ReactNode; className?: string }) {
  const hintId = useId();
  const control =
    hint && isValidElement<{ "aria-describedby"?: string }>(children) ? cloneElement(children, { "aria-describedby": hintId }) : children;
  return (
    <div className={cn("space-y-1 text-[0.8125rem]", className)}>
      <label className="block space-y-1">
        <span className="font-medium text-ink">{label}</span>
        {control}
      </label>
      {hint && (
        <span id={hintId} className="block text-xs text-ink-muted">
          {hint}
        </span>
      )}
    </div>
  );
}

export function TextInput({
  value,
  onChange,
  className,
  ...props
}: Omit<React.ComponentProps<"input">, "value" | "onChange"> & { value: string; onChange: (value: string) => void }) {
  return <input {...props} value={value} onChange={(event) => onChange(event.target.value)} className={cn(inputClass, className)} />;
}

export function TextArea({
  value,
  onChange,
  className,
  ...props
}: Omit<React.ComponentProps<"textarea">, "value" | "onChange"> & { value: string; onChange: (value: string) => void }) {
  return (
    <textarea
      {...props}
      value={value}
      onChange={(event) => onChange(event.target.value)}
      className={cn(
        "w-full rounded-md border border-line-strong bg-surface px-3 py-2 text-sm text-ink placeholder:text-ink-muted focus-visible:outline-2 focus-visible:outline-cobalt",
        className,
      )}
    />
  );
}

/** One of many options, by the browser's own list, where typing the first letters finds one. */
export function Choice({
  value,
  onChange,
  options,
  empty,
  className,
  ...props
}: Omit<React.ComponentProps<"select">, "value" | "onChange"> & {
  value: string;
  onChange: (value: string) => void;
  options: { value: string; label: string }[];
  /** The first option, for no choice. */
  empty?: string;
}) {
  return (
    <select {...props} value={value} onChange={(event) => onChange(event.target.value)} className={cn(inputClass, "pe-8", className)}>
      {empty !== undefined && <option value="">{empty}</option>}
      {options.map((option) => (
        <option key={option.value} value={option.value}>{option.label}</option>
      ))}
    </select>
  );
}

export function CountryChoice({ value, onChange, id }: { value: string; onChange: (value: string) => void; id?: string }) {
  // A code saved before the list existed stays selectable, so opening a form never changes it.
  const known = !value || COUNTRIES.some((country) => country.value === value);
  return <Choice id={id} value={value} onChange={onChange} empty="No particular country" options={known ? COUNTRIES : [{ value, label: value }, ...COUNTRIES]} />;
}

export function Check({ label, checked, onChange, disabled }: { label: ReactNode; checked: boolean; onChange: (checked: boolean) => void; disabled?: boolean }) {
  return (
    <label className={cn("inline-flex min-h-6 items-center gap-2 text-[0.8125rem]", disabled ? "text-ink-muted" : "text-ink")}>
      <input type="checkbox" className="size-4 shrink-0 accent-cobalt" checked={checked} disabled={disabled} onChange={(event) => onChange(event.target.checked)} />
      <span>{label}</span>
    </label>
  );
}

/** Asks for a name to be typed again before something that cannot be undone. */
export function ConfirmByName({
  name,
  action,
  onConfirm,
  pending,
  disabledReason,
}: {
  name: string;
  action: string;
  onConfirm: (typed: string) => void;
  pending?: boolean;
  disabledReason?: string | null;
}) {
  const [typed, setTyped] = useState("");
  return (
    <div className="space-y-2">
      <Field label={`Type “${name}” to confirm`}>
        <TextInput value={typed} onChange={setTyped} disabled={Boolean(disabledReason)} />
      </Field>
      {disabledReason && <p className="text-xs text-ink-muted">{disabledReason}</p>}
      <Button
        onClick={() => onConfirm(typed)}
        disabled={Boolean(disabledReason) || typed.trim() !== name || pending}
        className={DANGER}
      >
        {pending ? "Working…" : action}
      </Button>
    </div>
  );
}
