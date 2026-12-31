"use client";

import { useQueryClient } from "@tanstack/react-query";
import { Check, FileDown, LoaderCircle, Play, Square } from "lucide-react";
import Link from "next/link";
import { usePathname } from "next/navigation";
import { useEffect, useRef, type ReactNode } from "react";
import { EmptyState } from "@/components/evidence/states";
import { Button } from "@/components/ui/button";
import { formatDateTime, formatNumber } from "@/lib/format";
import { cn } from "@/lib/utils";
import { waitingText } from "@/lib/waiting";
import { COVERAGE_REASON, isActive, stageBar, type Crawl, type Live, type Site } from "@/lib/website";
import { useOrganization, useZq, useZqAction } from "./hooks";
import { ActionResult, CrawlStatusBadge, ModeBadge, WebsiteFrame, ZqView } from "./ui";

export const siteHref = (siteId: string) => `/website/sites/${siteId}`;
export const crawlHref = (siteId: string, crawlId: string, page = "") => `/website/sites/${siteId}/crawls/${crawlId}${page}`;

/**
 * The site and crawl every analysis page needs. A running crawl is re-read every few seconds, and
 * so is an ended one until its final results replace the preliminary ones.
 */
export function useCrawl(crawlId: string) {
  return useZq<Crawl>(`/crawls/${crawlId}`, (crawl) => isActive(crawl.status) || Boolean(crawl.live));
}

/** One finding or gone finding: kept as read while preliminary results update, re-read when they are final. */
const DETAIL = /\/checks\/(findings|resolutions)\/[^/]+$/;

/**
 * Re-reads everything shown about the crawl (its checks, findings, analysis, recommendations) when
 * its preliminary results are updated, when the final results replace them, and when it ends. Each
 * update replaces the preliminary findings, so an open finding is kept as read until the final results.
 */
export function useLiveRefresh(crawl: Crawl | undefined) {
  const { organization } = useOrganization();
  const client = useQueryClient();
  const signature = crawl ? `${crawl.status}|${crawl.live?.sequence ?? "final"}` : null;
  const previous = useRef(signature);
  useEffect(() => {
    if (!crawl || !organization || signature === previous.current) return;
    const first = previous.current === null;
    previous.current = signature;
    if (first) return;
    const prefix = `/crawls/${crawl.id}/`;
    const final = !crawl.live;
    void client.invalidateQueries({
      predicate: (q) => {
        const path = String(q.queryKey[2]);
        return q.queryKey[0] === "zq" && q.queryKey[1] === organization.id && path.startsWith(prefix) && (final || !DETAIL.test(path));
      },
    });
  }, [client, crawl, organization, signature]);
}

const count = (n: number, one: string, many: string) => `${formatNumber(n)} ${n === 1 ? one : many}`;

/** Says that the results shown are preliminary, and from how many pages. */
export function LiveNotice({ live, active }: { live: Live; active: boolean }) {
  return (
    <p className="rounded-md bg-cobalt-wash px-3 py-2 text-[0.8125rem] text-cobalt-deep">
      <span className="font-semibold">Preliminary results</span> from {count(live.pagesIncluded, "page", "pages")}
      {active ? " read so far. They update as the crawl continues." : ". The final results replace them in a moment."}
    </p>
  );
}

const TABS = [
  { label: "Overview", page: "" },
  { label: "Issues", page: "/issues" },
  { label: "Pages", page: "/pages" },
  { label: "Content", page: "/content" },
  { label: "Internal links", page: "/structure" },
  { label: "All checks", page: "/audit" },
  { label: "History", page: "/history" },
];

/** Why a crawl did not read every page, in a few words; null when it did. */
export function coverageNote(crawl: Crawl) {
  const { state, reason } = crawl.coverage ?? { state: null, reason: null };
  if (!state || state === "complete" || reason === "in_progress") return null;
  if (reason === "page_limit") return `Stopped at the ${formatNumber(crawl.limits.maxPages)}-page limit`;
  return reason ? `Partial: ${COVERAGE_REASON[reason] ?? reason.replace(/_/g, " ")}` : "Partial crawl";
}

/** The address of the crawl's PDF report. */
export const reportPdfHref = (organizationId: string, crawlId: string) => `/api/zq/v1/orgs/${organizationId}/crawls/${crawlId}/report.pdf`;

/** One crawl's pages: its site, a one-line summary, progress while it runs, and the report's tabs. */
export function CrawlFrame({
  siteId,
  crawlId,
  title,
  detail = false,
  children,
}: {
  siteId: string;
  crawlId: string;
  /** The tab's or the detail page's name: a heading for screen readers on a tab, shown on a detail page. */
  title: string;
  /** A page below a tab, such as one page or one finding. */
  detail?: boolean;
  children: (context: { site: Site; crawl: Crawl }) => ReactNode;
}) {
  const site = useZq<Site>(`/sites/${siteId}`);
  const crawl = useCrawl(crawlId);
  useLiveRefresh(crawl.data);
  const pathname = usePathname();
  const { organization } = useOrganization();
  const host = site.data?.host ?? "Website report";
  const finished = crawl.data ? !isActive(crawl.data.status) && !crawl.data.live : false;
  return (
    <WebsiteFrame
      title={host}
      parent
      status={site.data && crawl.data && <HeaderBadges site={site.data} crawl={crawl.data} />}
      actions={
        organization && crawl.data && finished && crawl.data.status === "completed" ? (
          <a
            href={reportPdfHref(organization.id, crawlId)}
            download
            className="inline-flex h-9 items-center gap-2 rounded-md bg-cobalt px-3.5 text-sm font-medium text-white hover:bg-cobalt-deep"
          >
            <FileDown className="size-4" aria-hidden /> Download PDF report
          </a>
        ) : undefined
      }
    >
      <ZqView query={site} label="the website">
        {(siteData) => (
          <ZqView query={crawl} label="the crawl">
            {(crawlData) =>
              crawlData.siteId !== siteData.id ? (
                <EmptyState title="This crawl is not of this website" reason="Open the crawl from its own website's page." />
              ) : (
                <>
                  <p className="-mt-3 text-[0.8125rem] text-ink-soft">{summaryLine(siteData, crawlData)}</p>
                  {(isActive(crawlData.status) || crawlData.live) && <CrawlStages crawl={crawlData} />}
                  {crawlData.live && <LiveNotice live={crawlData.live} active={isActive(crawlData.status)} />}
                  <nav aria-label="Report sections" className="flex gap-6 overflow-x-auto border-b border-line">
                    {TABS.map((tab) => {
                      const href = crawlHref(siteId, crawlId, tab.page);
                      const active = tab.page === "" ? pathname === href : pathname.startsWith(href);
                      return (
                        <Link
                          key={tab.page}
                          href={href}
                          aria-current={active ? "page" : undefined}
                          className={cn(
                            "-mb-px border-b-2 py-2.5 text-sm font-medium whitespace-nowrap",
                            active ? "border-cobalt text-cobalt-deep" : "border-transparent text-ink-soft hover:text-ink",
                          )}
                        >
                          {tab.label}
                        </Link>
                      );
                    })}
                  </nav>
                  <h2 className={detail ? "text-lg font-semibold text-ink" : "sr-only"}>{title}</h2>
                  {children({ site: siteData, crawl: crawlData })}
                </>
              )
            }
          </ZqView>
        )}
      </ZqView>
    </WebsiteFrame>
  );
}

function HeaderBadges({ site, crawl }: { site: Site; crawl: Crawl }) {
  return (
    <>
      <ModeBadge mode={site.mode} />
      {crawl.status !== "completed" && <CrawlStatusBadge status={crawl.status} />}
    </>
  );
}

function summaryLine(site: Site, crawl: Crawl) {
  const when = crawl.finishedAt ?? crawl.startedAt ?? crawl.createdAt;
  const pages = crawl.progress.pagesAnalysed;
  const parts = [
    `${crawl.finishedAt ? "Analysed" : "Started"} ${formatDateTime(when)}`,
    typeof pages === "number" ? count(pages, "page read", "pages read") : null,
    typeof crawl.progress.discovered === "number" ? count(crawl.progress.discovered, "URL found", "URLs found") : null,
    coverageNote(crawl),
  ];
  return [site.origin, ...parts].filter(Boolean).join(" · ");
}

type StageState = "done" | "active" | "waiting";

/** Where a running crawl is: reading pages, checking links and images, then finishing the analysis. */
export function CrawlStages({ crawl }: { crawl: Crawl }) {
  const { isAdmin } = useOrganization();
  const cancel = useZqAction(`/crawls/${crawl.id}/cancel`);
  const resume = useZqAction(`/crawls/${crawl.id}/resume`);
  const active = isActive(crawl.status);
  const p = crawl.progress;
  const read = typeof p.pagesAnalysed === "number" ? p.pagesAnalysed : 0;
  const limit = crawl.limits.maxPages;
  const verification = (crawl.verification ?? {}) as { status?: string; targets?: number; checked?: number };
  const verifying = active && crawl.phase === "verifying";
  const reading: StageState = !active || verifying ? "done" : crawl.status === "queued" ? "waiting" : "active";
  const checking: StageState = verifying ? "active" : !active ? "done" : "waiting";
  const finishing: StageState = !active ? "active" : "waiting";
  const stages = [
    {
      label: crawl.status === "queued" ? "Waiting to start" : "Reading pages",
      state: reading,
      detail: `${formatNumber(read)} of up to ${formatNumber(limit)}`,
      share: reading === "done" ? 1 : Math.min(1, read / Math.max(1, limit)),
    },
    {
      label: "Checking links and images",
      state: checking,
      detail:
        typeof verification.targets === "number"
          ? typeof verification.checked === "number"
            ? `${formatNumber(verification.checked)} of ${formatNumber(verification.targets)}`
            : `${formatNumber(verification.targets)} to check`
          : null,
      share: checking === "done" ? 1 : verification.targets ? Math.min(1, (verification.checked ?? 0) / verification.targets) : 0,
    },
    { label: "Finishing the analysis", state: finishing, detail: null, share: finishing === "active" ? 0.5 : 0 },
  ];
  const waiting = waitingText("website", crawl.waiting, crawl.status !== "queued");
  return (
    <section aria-label="Progress" className="rounded-card border border-line bg-surface px-5 py-4">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <p className="flex items-center gap-2 text-sm font-semibold text-ink">
          <LoaderCircle className={cn("size-4 text-cobalt", !waiting && "animate-spin")} aria-hidden />
          {crawl.status === "paused" ? "Paused" : crawl.status === "cancelling" ? "Cancelling" : waiting ? "Waiting" : "Analysis in progress"}
        </p>
        <span className="flex gap-2">
          {isAdmin && active && crawl.status !== "cancelling" && (
            <Button size="sm" variant="ghost" onClick={() => cancel.mutate(undefined)} disabled={cancel.isPending}>
              <Square aria-hidden /> Stop
            </Button>
          )}
          {isAdmin && crawl.status === "paused" && (
            <Button size="sm" variant="primary" onClick={() => resume.mutate(undefined)} disabled={resume.isPending}>
              <Play aria-hidden /> Resume
            </Button>
          )}
        </span>
      </div>
      {waiting && <p role="status" className="mt-1 text-[0.8125rem] text-ink-soft">{waiting}</p>}
      <ol className="mt-3 grid gap-3 sm:grid-cols-3">
        {stages.map((stage, i) => {
          const bar = stageBar(stage.state, stage.share);
          return (
          <li key={stage.label} aria-current={stage.state === "active" ? "step" : undefined}>
            <p className="flex items-center gap-2 text-[0.8125rem]">
              <span
                aria-hidden
                className={cn(
                  "flex size-5 shrink-0 items-center justify-center rounded-full text-[0.6875rem] font-semibold",
                  stage.state === "done" ? "bg-teal text-white" : stage.state === "active" ? "bg-cobalt text-white" : "bg-line text-ink-muted",
                )}
              >
                {stage.state === "done" ? <Check className="size-3" /> : i + 1}
              </span>
              <span className={cn("font-medium", stage.state === "waiting" ? "text-ink-muted" : "text-ink")}>{stage.label}</span>
              <span className="sr-only">{stage.state === "done" ? ", done" : stage.state === "active" ? ", in progress" : ", next"}</span>
              {stage.detail && stage.state !== "waiting" && <span className="ms-auto text-xs text-ink-muted tabular-nums">{stage.detail}</span>}
            </p>
            <div className="mt-1.5 h-1.5 overflow-hidden rounded-full bg-line" aria-hidden>
              <div
                className={cn("h-full rounded-full", stage.state === "done" ? "bg-teal" : "bg-cobalt", bar.pulse && "animate-pulse")}
                style={{ width: bar.width }}
              />
            </div>
          </li>
          );
        })}
      </ol>
      {(cancel.error || resume.error) && (
        <div className="mt-3">
          <ActionResult error={cancel.error ?? resume.error} />
        </div>
      )}
    </section>
  );
}

/** A finding that is no longer in the crawl's results: preliminary findings are replaced by each update. */
export const FINDING_MISSING = (error: { code: string; message: string }) =>
  CHECKS_MISSING(error) ??
  (error.code === "not_found"
    ? {
        title: "This finding is not in the crawl's current results",
        reason:
          "The findings shown while a crawl runs are replaced by each update and by the final results, so this one may have been replaced. Open it again from the list of findings.",
      }
    : null);

/** The API's answer when checks or pages are not available yet, shown as missing data. */
export const CHECKS_MISSING = (error: { code: string; message: string }) =>
  error.code === "checks_not_available" || error.code === "pages_removed" || error.code === "no_comparison_available"
    ? { title: "Not available for this crawl", reason: error.message }
    : null;
