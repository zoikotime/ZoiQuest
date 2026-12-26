"use client";

import { ArrowRight, ChevronRight } from "lucide-react";
import Link from "next/link";
import { Badge } from "@/components/ui/badge";
import { formatCount, formatNumber } from "@/lib/format";
import { cn } from "@/lib/utils";
import { GROUP_LABEL, groupText, morePages, pathOf, subjectText, words, type Example, type Pattern, type Recommendation } from "@/lib/website";
import { crawlHref } from "./crawl-frame";
import { SeverityBadge, TextLink } from "./ui";

/** How many pages a recommendation is about, in words: a site-wide rule is about the site. */
export function affectedText(r: Recommendation) {
  if (r.affected === 1 && r.examples.length > 0 && !r.examples[0].url) return "Whole site";
  return `${formatNumber(r.affected)} ${r.affected === 1 ? "page" : "pages"}`;
}

const anchor = (ruleId: string) => `fix-${ruleId.replace(/[^a-z0-9]+/gi, "-")}`;

/** A short list of what to fix first, each linking to its full recommendation. */
export function FixFirstList({ siteId, crawlId, items }: { siteId: string; crawlId: string; items: Recommendation[] }) {
  return (
    <ol className="divide-y divide-line">
      {items.map((r) => (
        <li key={r.ruleId}>
          <Link
            href={`${crawlHref(siteId, crawlId, "/issues")}#${anchor(r.ruleId)}`}
            className="group flex items-start gap-3 px-5 py-3 hover:bg-sunken focus-visible:bg-sunken"
          >
            <span className="mt-0.5 w-16 shrink-0">
              <SeverityBadge severity={r.severity} />
            </span>
            <span className="min-w-0 flex-1">
              <span className="block font-medium text-ink">{r.title}</span>
              <span className="mt-0.5 block text-[0.8125rem] text-ink-soft">{r.how}</span>
            </span>
            <span className="mt-0.5 shrink-0 text-[0.8125rem] font-medium whitespace-nowrap text-ink-soft tabular-nums">{affectedText(r)}</span>
            <ChevronRight className="mt-0.5 size-4 shrink-0 text-ink-muted group-hover:text-ink rtl:rotate-180" aria-hidden />
          </Link>
        </li>
      ))}
    </ol>
  );
}

/** One recommendation in full: what to do, why, where, and how it was checked. */
export function RecommendationCard({ siteId, crawlId, r }: { siteId: string; crawlId: string; r: Recommendation }) {
  const more = r.findings - r.examples.length;
  return (
    <article id={anchor(r.ruleId)} className="scroll-mt-20 px-5 py-4">
      <div className="flex flex-wrap items-start gap-x-3 gap-y-1.5">
        <SeverityBadge severity={r.severity} />
        <h3 className="min-w-0 flex-1 font-semibold text-ink">{r.title}</h3>
        <span className="text-[0.8125rem] font-medium text-ink-soft tabular-nums">
          {affectedText(r)}
          {r.judged > r.affected && r.affected > 1 && <span className="font-normal text-ink-muted"> of {formatNumber(r.judged)}</span>}
        </span>
      </div>
      <p className="mt-1 text-xs text-ink-muted">
        {GROUP_LABEL[r.group] ?? words(r.group)}
        {r.confidence === "likely" && " · Likely issue: check before changing"}
        {r.newFindings > 0 && ` · ${formatNumber(r.newFindings)} not reported last time`}
      </p>
      <dl className="mt-3 grid gap-3 text-[0.8125rem] md:grid-cols-2">
        <div>
          <dt className="font-medium text-ink">What to do</dt>
          <dd className="mt-0.5 text-ink-soft">{r.how}</dd>
        </div>
        <div>
          <dt className="font-medium text-ink">Why it matters</dt>
          <dd className="mt-0.5 text-ink-soft">{r.why}</dd>
        </div>
      </dl>
      {r.causes && r.causes.length > 0 && (
        <p className="mt-3 rounded-md bg-sunken px-3 py-2 text-[0.8125rem] text-ink-soft">
          <span className="font-medium text-ink">One fix may cover many pages: </span>
          {causeSentence(r.causes[0])}
        </p>
      )}
      <div className="mt-3 text-[0.8125rem]">
        <p className="font-medium text-ink">Where</p>
        <ul aria-label={`Pages with: ${r.title}`} className="mt-1 flex flex-wrap gap-x-4 gap-y-1">
          {r.examples.map((e) => (
            <li key={e.findingId} className={cn("min-w-0", groupText(e) && "w-full")}>
              <Where siteId={siteId} crawlId={crawlId} example={e} />
            </li>
          ))}
          {more > 0 && (
            <li>
              <TextLink href={`${crawlHref(siteId, crawlId, "/issues")}?view=findings&rule=${encodeURIComponent(r.ruleId)}`}>
                All {formatNumber(r.findings)} <ArrowRight className="ms-1 inline size-3.5 rtl:rotate-180" aria-hidden />
              </TextLink>
            </li>
          )}
        </ul>
      </div>
      <details className="group mt-3 text-[0.8125rem]">
        <summary className="inline-flex min-h-6 items-center gap-1 text-ink-muted hover:text-ink">
          <ChevronRight className="size-3.5 transition-transform group-open:rotate-90" aria-hidden /> How we checked
        </summary>
        <div className="mt-2 space-y-1.5 rounded-md border border-line px-3 py-2 text-ink-soft">
          <p>{r.detection}</p>
          <p className="text-ink-muted">{r.limits}</p>
          {r.notChecked > 0 && <p className="text-ink-muted">{formatNumber(r.notChecked)} could not be checked on this crawl.</p>}
        </div>
      </details>
    </article>
  );
}

/** Where an issue is: the page, or for a group (such as pages sharing one title) every page it names. */
function Where({ siteId, crawlId, example }: { siteId: string; crawlId: string; example: Example }) {
  const href = crawlHref(siteId, crawlId, `/issues/${example.findingId}`);
  const group = groupText(example);
  if (!group) return <TextLink href={href}>{example.url ? pathOf(example.url) : subjectText(example.subject)}</TextLink>;
  const more = morePages(example);
  return (
    <>
      <TextLink href={href}>{group}</TextLink>
      <ul className="mt-0.5 flex flex-wrap items-center gap-x-4 gap-y-0.5 ps-3">
        {(example.pages ?? []).map((url) => (
          <li key={url} className="min-w-0">
            <TextLink href={`${crawlHref(siteId, crawlId, "/pages")}?url=${encodeURIComponent(url)}`}>{pathOf(url)}</TextLink>
          </li>
        ))}
        {more > 0 && <li className="text-ink-muted">and {formatCount(more, "more pages")}</li>}
      </ul>
    </>
  );
}

/** A recurring cause in one sentence, from the counts behind it. */
export function causeSentence(p: Pattern) {
  const share = `${formatNumber(p.pages)} of ${formatNumber(p.outOf)} pages`;
  if (p.kind === "site_wide") return `this appears on ${share}, so it most likely comes from a shared template or setting.`;
  if (p.kind === "section" && p.value) return `${share} with this issue are under ${p.value}, so start with that section's template.`;
  if (p.kind === "shared_value" && p.value) return `the same item (${p.value}) causes it on ${share}.`;
  return p.explanation;
}

/** Severity filter chips with counts. */
export function SeverityFilter({
  value,
  counts,
  onChange,
}: {
  value: string;
  counts: Record<string, number>;
  onChange: (value: string) => void;
}) {
  const options = [
    { value: "all", label: "All" },
    { value: "critical", label: "Critical" },
    { value: "high", label: "High" },
    { value: "medium", label: "Medium" },
    { value: "low", label: "Low" },
  ];
  return (
    <div role="radiogroup" aria-label="Severity" className="flex flex-wrap gap-1.5">
      {options.map((o) => {
        const n = counts[o.value] ?? 0;
        if (o.value !== "all" && n === 0) return null;
        return (
          <button
            key={o.value}
            type="button"
            role="radio"
            aria-checked={value === o.value}
            onClick={() => onChange(o.value)}
            className={cn(
              "inline-flex h-8 items-center gap-1.5 rounded-full border px-3 text-[0.8125rem] font-medium",
              value === o.value ? "border-cobalt bg-cobalt-wash text-cobalt-deep" : "border-line-strong bg-surface text-ink-soft hover:bg-sunken",
            )}
          >
            {o.label}
            <Badge className="px-1.5">{formatNumber(n)}</Badge>
          </button>
        );
      })}
    </div>
  );
}
