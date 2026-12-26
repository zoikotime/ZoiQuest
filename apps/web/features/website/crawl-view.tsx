"use client";

import { ArrowRight, RotateCcw } from "lucide-react";
import Link from "next/link";
import type { ReactNode } from "react";
import { BarListCard, type BarRow } from "@/components/charts/bar-list";
import { ChartCard } from "@/components/charts/chart-card";
import { ScoreMeter, SegmentedBar, VIZ, type Segment } from "@/components/charts/segmented-bar";
import { EmptyState, Skeleton } from "@/components/evidence/states";
import { Button } from "@/components/ui/button";
import { Card, CardHeader } from "@/components/ui/card";
import { formatCount, formatDateTime, formatNumber } from "@/lib/format";
import {
  INDEXABILITY,
  SEVERITIES,
  UNAVAILABLE_AREA,
  depthNote,
  isActive,
  issuesByCategory,
  pathOf,
  scoreNotes,
  scoreTitle,
  topTopics,
  words,
  type AnalysisData,
  type Checks,
  type Crawl,
  type Recommendation,
  type Score,
  type Site,
} from "@/lib/website";
import { WithAnalysis, useAnalysis } from "./analysis-view";
import { CHECKS_MISSING, CrawlFrame, coverageNote, crawlHref } from "./crawl-frame";
import { useOrganization, useZq, useZqAction, type ZqResult } from "./hooks";
import { FixFirstList } from "./recommendations";
import { ActionResult, Dash, TextLink, ZqView } from "./ui";

export function CrawlView({ siteId, crawlId }: { siteId: string; crawlId: string }) {
  return (
    <CrawlFrame siteId={siteId} crawlId={crawlId} title="Overview">
      {({ site, crawl }) => <Overview site={site} crawl={crawl} />}
    </CrawlFrame>
  );
}

function Overview({ site, crawl }: { site: Site; crawl: Crawl }) {
  const checks = useZq<Checks>(`/crawls/${crawl.id}/checks`, (data) => data.state === "crawl_not_finished" || data.state === "pending");
  return (
    <ZqView query={checks} label="the report" missing={CHECKS_MISSING}>
      {(data) => (
        <>
          <ChecksState checks={data} crawl={crawl} />
          {data.run ? (
            <Report site={site} crawl={crawl} checks={data} />
          ) : isActive(crawl.status) ? (
            <EmptyState title="Your report will appear here" reason="The first results show up a few seconds after the first pages are read." />
          ) : null}
        </>
      )}
    </ZqView>
  );
}

const CHECKS_STATE: Record<string, string> = {
  pending: "The crawl has ended. Its checks are waiting to run.",
  not_checked: "This crawl's pages were removed before it was checked, so it has no results.",
  failed: "The checks of this crawl failed. An admin can run them again.",
  outdated: "These results come from an older version of the checks. They are updated when the worker is free.",
};

function ChecksState({ checks, crawl }: { checks: Checks; crawl: Crawl }) {
  const { isAdmin } = useOrganization();
  const rerun = useZqAction(`/crawls/${crawl.id}/checks/run`);
  const failed = checks.run?.recheckFailed;
  const message = CHECKS_STATE[checks.state];
  if (!message && !failed) return null;
  const canRun = isAdmin && !isActive(crawl.status) && !crawl.pagesRemovedAt && ["failed", "outdated", "pending"].includes(checks.state);
  return (
    <div role="status" className="flex flex-wrap items-center justify-between gap-3 rounded-card border border-amber/35 bg-amber-wash px-4 py-3 text-[0.8125rem] text-amber-deep">
      <div>
        {message && <p>{message}</p>}
        {failed && <p className={message ? "mt-1" : undefined}>Updating the checks failed {formatDateTime(failed.at)}. The results shown are the last complete ones.</p>}
        <ActionResult error={rerun.error} />
      </div>
      {canRun && (
        <Button size="sm" onClick={() => rerun.mutate(undefined)} disabled={rerun.isPending}>
          <RotateCcw aria-hidden /> {rerun.isPending ? "Checking" : "Run the checks again"}
        </Button>
      )}
    </div>
  );
}

const SEVERITY_COLOR = { critical: VIZ.critical, high: VIZ.serious, medium: VIZ.warning, low: VIZ.neutral } as const;

function Report({ site, crawl, checks }: { site: Site; crawl: Crawl; checks: Checks }) {
  const analysis = useAnalysis(crawl.id);
  const score = useZq<Score>(`/crawls/${crawl.id}/checks/score`);
  const recommendations = useZq<{ total: number; items: Recommendation[] }>(`/crawls/${crawl.id}/recommendations`);
  const data = analysis.data?.data ?? null;
  const findings = checks.run?.summary.findings ?? {};
  const severities: Segment[] = SEVERITIES.map((s) => ({
    label: words(s),
    value: (findings[s]?.errors ?? 0) + (findings[s]?.warnings ?? 0),
    color: SEVERITY_COLOR[s],
  }));
  const issues = severities.reduce((sum, s) => sum + s.value, 0);
  const pagesRead = data?.overview.fetched.pagesRead ?? (typeof crawl.progress.pagesAnalysed === "number" ? crawl.progress.pagesAnalysed : null);
  const indexable = data ? (data.overview.indexability.states.find((s) => s.state === "indexable")?.addresses ?? 0) : null;
  return (
    <>
      <div className="grid gap-4 sm:grid-cols-2 xl:grid-cols-4">
        <HealthCard query={score} titles={new Map(checks.rules.map((r) => [r.ruleId, r.title]))} />
        <Kpi label="Pages read" value={pagesRead} sub={data ? `of ${formatCount(data.overview.addresses, "URLs")} found` : null} note={coverageNote(crawl)} />
        <Kpi label="Issues found" value={issues} sub={issues ? null : "On the pages checked"}>
          {issues > 0 && <SegmentedBar segments={severities} unit="issues" label="Issues by severity" legend="inline" />}
        </Kpi>
        <Kpi
          label="Indexable pages"
          value={indexable}
          query={analysis}
          sub={data ? `of ${formatNumber(data.overview.indexability.known)} with a known state` : null}
        />
      </div>

      <Card>
        <CardHeader title="Fix these first" description="The issues with the most impact, in order.">
          <TextLink href={crawlHref(site.id, crawl.id, "/issues")}>
            All issues <ArrowRight className="ms-1 size-3.5 rtl:rotate-180" aria-hidden />
          </TextLink>
        </CardHeader>
        <div className="border-t border-line">
          <ZqView query={recommendations} label="the recommendations" missing={CHECKS_MISSING}>
            {(list) =>
              list.items.length ? (
                <FixFirstList siteId={site.id} crawlId={crawl.id} items={list.items.slice(0, 5)} />
              ) : (
                <p className="px-5 py-6 text-[0.8125rem] text-ink-soft">No issues were found on the pages checked.</p>
              )
            }
          </ZqView>
        </div>
      </Card>

      <div className="grid gap-5 lg:grid-cols-2">
        <IssuesByCategory checks={checks} />
        {data && <PageStatus data={data} />}
        {data && <Indexability data={data} />}
        {data && <Depth data={data} />}
        {data && data.overview.responseTime.count > 0 && (
          <BarListCard
            title="Response time"
            description={`Median ${ms(data.overview.responseTime.median)} · slowest ${ms(data.overview.responseTime.max)}`}
            rows={buckets(data.overview.responseTime.buckets)}
            unit="pages"
          />
        )}
        {data && data.overview.mainTextWords.count > 0 && (
          <BarListCard
            title="Words of main text per page"
            description={data.overview.mainTextWords.median === null ? undefined : `Median ${formatCount(data.overview.mainTextWords.median, "words")}`}
            rows={buckets(data.overview.mainTextWords.buckets)}
            unit="pages"
          />
        )}
      </div>

      {data ? <Snapshot site={site} crawl={crawl} data={data} /> : <WithAnalysis crawlId={crawl.id}>{() => null}</WithAnalysis>}
      {score.data && score.data.unavailable.length > 0 && (
        <p className="text-xs text-ink-muted">
          Not measured by crawling: {score.data.unavailable.map((u) => UNAVAILABLE_AREA[u.area] ?? words(u.area)).join(", ")}.
        </p>
      )}
    </>
  );
}

const WITHHELD: Record<string, string> = {
  preliminary: "Given when the crawl ends.",
  too_little_judged: "Too little of the site could be checked for a fair score. Analyse more pages.",
  no_coverage: "No page could be read.",
  no_rules_counted: "No check could be judged on these pages.",
};

/** The same explanation as the PDF report's. */
const SCORE_ABOUT =
  "The share of checks passed, weighted by severity (critical 10, high 5, medium 3, low 1). Each check counts once, however many pages it affects, so the score counts checks, not issues: a site can score high and still have issues to fix. It is provisional: how much each check counts may still change. It is not given when too little of the site could be checked.";

/** The place of a figure still being read. The dash is kept for a figure that was read and is unknown. */
function FigureLoading({ what }: { what: string }) {
  return (
    <div role="status" className="mt-2">
      <span className="sr-only">Loading {what}</span>
      <Skeleton className="h-10 w-24" />
    </div>
  );
}

export function HealthCard({ query, titles }: { query: ZqResult<Score>; titles: Map<string, string | null> }) {
  const score = query.data;
  const notes = score ? scoreNotes(score, titles) : null;
  return (
    <Card className="px-5 py-4">
      <p className="text-[0.8125rem] font-medium text-ink-soft">{score ? scoreTitle(score.state) : "Health score"}</p>
      {!score && query.error ? (
        <div role="alert" className="mt-2">
          <p className="text-sm text-ink-soft">The health score could not be loaded.</p>
          <Button size="sm" className="mt-2" onClick={() => void query.refetch()}>
            Try again
          </Button>
        </div>
      ) : !score ? (
        <FigureLoading what="the health score" />
      ) : score.value !== null ? (
        <div className="mt-2">
          <ScoreMeter value={score.value} label={scoreTitle(score.state)} />
          <p className="mt-2 text-xs text-ink-muted">{notes?.counted}</p>
          {notes?.lowered && <p className="mt-1 text-xs text-ink-muted">{notes.lowered}</p>}
          <details className="mt-1 text-xs text-ink-muted">
            <summary className="inline-flex min-h-6 cursor-pointer items-center hover:text-ink">How the score works</summary>
            <p className="mt-1">{SCORE_ABOUT}</p>
          </details>
        </div>
      ) : (
        <>
          <p className="mt-2 text-2xl font-semibold text-ink-muted">Not scored</p>
          <p className="mt-1 text-xs text-ink-muted">{WITHHELD[score.withheldReason ?? ""] ?? "Not enough evidence for a score."}</p>
        </>
      )}
    </Card>
  );
}

/** One figure. Pass the read it comes from, so a figure still loading or not loaded is not shown as unknown. */
export function Kpi({ label, value, query, sub, note, children }: { label: string; value: number | null; query?: ZqResult<unknown>; sub?: string | null; note?: string | null; children?: ReactNode }) {
  const unread = value === null && query !== undefined && query.data === undefined;
  return (
    <Card className="px-5 py-4">
      <p className="text-[0.8125rem] font-medium text-ink-soft">{label}</p>
      {unread && query.error ? (
        <p className="mt-2 text-sm text-ink-soft">Could not be loaded</p>
      ) : unread ? (
        <FigureLoading what={label.toLowerCase()} />
      ) : (
        <p className="mt-2 text-4xl font-semibold tracking-tight text-ink">{value === null ? <Dash /> : formatNumber(value)}</p>
      )}
      {sub && <p className="mt-1 text-xs text-ink-muted">{sub}</p>}
      {note && <p className="mt-1 text-xs text-amber-deep">{note}</p>}
      {children && <div className="mt-3">{children}</div>}
    </Card>
  );
}

const buckets = (rows: { label: string; pages: number }[]): BarRow[] => rows.map((b) => ({ label: b.label, value: b.pages }));
const ms = (v: number | null) => (v === null ? "not known" : v >= 1000 ? `${(v / 1000).toFixed(1)} s` : `${formatNumber(v)} ms`);

function IssuesByCategory({ checks }: { checks: Checks }) {
  const rows = issuesByCategory(checks.rules);
  return (
    <BarListCard
      title="Issues by category"
      description="The issues found, by what the check is about."
      rows={rows}
      unit="issues"
      empty={rows.length ? null : "No issues were found."}
    />
  );
}

const STATUS_CLASS: Record<string, { label: string; color: string }> = {
  "2xx": { label: "OK (2xx)", color: VIZ.good },
  "3xx": { label: "Redirect (3xx)", color: VIZ.neutral },
  "4xx": { label: "Client error (4xx)", color: VIZ.serious },
  "5xx": { label: "Server error (5xx)", color: VIZ.critical },
};

function PageStatus({ data }: { data: AnalysisData }) {
  const s = data.overview.status;
  const segments = s.classes.map((c) => ({ label: STATUS_CLASS[c.class]?.label ?? c.class, value: c.addresses, color: STATUS_CLASS[c.class]?.color ?? VIZ.neutral }));
  return (
    <ChartCard
      title="Page status"
      description={`How the site answered ${formatCount(s.answered, "URLs")}.`}
      table={{ columns: ["Status code", "URLs"], rows: s.codes.map((c) => [String(c.status), formatNumber(c.addresses)]) }}
      footer={s.codes.length ? s.codes.map((c) => `${c.status}: ${formatNumber(c.addresses)}`).join(" · ") : undefined}
    >
      {s.answered ? <SegmentedBar segments={segments} unit="URLs" label="Page status" /> : <p className="py-4 text-[0.8125rem] text-ink-muted">No URL was answered.</p>}
    </ChartCard>
  );
}

function Indexability({ data }: { data: AnalysisData }) {
  const i = data.overview.indexability;
  const rows = i.states.filter((s) => s.addresses > 0).sort((a, b) => b.addresses - a.addresses).map((s) => ({ label: INDEXABILITY[s.state] ?? words(s.state), value: s.addresses }));
  return (
    <BarListCard
      title="Indexability"
      description="Whether search engines may index each URL the crawl read."
      rows={rows}
      unit="URLs"
      total={i.known}
      empty={rows.length ? null : "No URL has a known state."}
    />
  );
}

function Depth({ data }: { data: AnalysisData }) {
  const d = data.overview.depth;
  const rows: BarRow[] = d.buckets.map((b) => ({ label: b.depth === 0 ? "Home page" : `${b.depth} click${b.depth === 1 ? "" : "s"}`, value: b.pages }));
  if (d.notLinked) rows.push({ label: "Not linked from other pages", value: d.notLinked });
  return (
    <BarListCard
      title="Click depth"
      description="Clicks from the home page to each page. Pages 4 or more clicks deep are harder to find."
      rows={rows}
      unit="pages"
      footer={depthNote(data.certain, d.exactUpTo, d.buckets.length ? Math.max(...d.buckets.map((b) => b.depth)) : null) ?? undefined}
      empty={rows.length ? null : "No depth could be worked out."}
    />
  );
}

/** The most linked pages and the content's main topics: a preview of the Internal links and Content tabs. */
function Snapshot({ site, crawl, data }: { site: Site; crawl: Crawl; data: AnalysisData }) {
  const important = data.links.important.slice(0, 5);
  const topics = data.content.evaluated ? topTopics(data.content.topics, 10) : [];
  return (
    <div className="grid gap-5 lg:grid-cols-2">
      <Card>
        <CardHeader title="Most linked pages" description="Pages the site links to most, so the ones it presents as most important.">
          <TextLink href={crawlHref(site.id, crawl.id, "/structure")}>
            Internal links <ArrowRight className="ms-1 size-3.5 rtl:rotate-180" aria-hidden />
          </TextLink>
        </CardHeader>
        {important.length ? (
          <ol className="divide-y divide-line border-t border-line text-[0.8125rem]">
            {important.map((p) => (
              <li key={p.url ?? p.pageId} className="flex items-center gap-3 px-5 py-2">
                <span className="min-w-0 flex-1 truncate">
                  {p.pageId !== null ? (
                    <Link href={crawlHref(site.id, crawl.id, `/pages/${p.pageId}`)} className="text-cobalt-deep hover:underline">
                      {p.title || pathOf(p.url)}
                    </Link>
                  ) : (
                    pathOf(p.url)
                  )}
                </span>
                <span className="shrink-0 text-ink-soft tabular-nums">
                  {formatNumber(p.inbound)} {p.inbound === 1 ? "link" : "links"} in
                </span>
              </li>
            ))}
          </ol>
        ) : (
          <p className="border-t border-line px-5 py-5 text-[0.8125rem] text-ink-muted">No links between the pages read.</p>
        )}
        {data.links.weak.total > 0 && (
          <p className="border-t border-line px-5 py-3 text-[0.8125rem] text-ink-soft">
            {formatNumber(data.links.weak.total)} indexable {data.links.weak.total === 1 ? "page has" : "pages have"} one internal link or none pointing to
            {data.links.weak.total === 1 ? " it" : " them"}.
          </p>
        )}
      </Card>
      <Card>
        <CardHeader title="Main topics" description="The terms the site's text is most about, and how many pages use them.">
          <TextLink href={crawlHref(site.id, crawl.id, "/content")}>
            Content <ArrowRight className="ms-1 size-3.5 rtl:rotate-180" aria-hidden />
          </TextLink>
        </CardHeader>
        {topics.length ? (
          <ul className="flex flex-wrap gap-2 border-t border-line px-5 py-4">
            {topics.map((t) => (
              <li key={t.term} className="rounded-full border border-line-strong bg-sunken px-3 py-1 text-[0.8125rem] text-ink">
                {t.term} <span className="text-ink-muted tabular-nums">· {formatNumber(t.pages)}</span>
              </li>
            ))}
          </ul>
        ) : (
          <p className="border-t border-line px-5 py-5 text-[0.8125rem] text-ink-muted">
            {data.content.evaluated ? "No recurring topic was found." : "Topics are found in English text only."}
          </p>
        )}
      </Card>
    </div>
  );
}
