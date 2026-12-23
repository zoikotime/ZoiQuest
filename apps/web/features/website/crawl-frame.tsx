"use client";

import { useQueryClient } from "@tanstack/react-query";
import Link from "next/link";
import { usePathname } from "next/navigation";
import { useEffect, useRef, type ReactNode } from "react";
import { EmptyState } from "@/components/evidence/states";
import { formatDateTime, formatNumber } from "@/lib/format";
import { cn } from "@/lib/utils";
import { isActive, type Crawl, type Live, type Site } from "@/lib/website";
import { useOrganization, useZq } from "./hooks";
import { CoverageBadge, CrawlStatusBadge, ModeBadge, WebsiteFrame, ZqView } from "./ui";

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

/** Updates come seconds apart, so their time is shown to the second (UTC, as everywhere). */
const updateTime = new Intl.DateTimeFormat("en-US", { hour: "2-digit", minute: "2-digit", second: "2-digit", hour12: false, timeZone: "UTC" });
const count = (n: number, one: string, many: string) => `${formatNumber(n)} ${n === 1 ? one : many}`;

/** Says that the results shown are preliminary, from how many pages and when. */
export function LiveNotice({ live, active }: { live: Live; active: boolean }) {
  const pages = count(live.pagesIncluded, "page", "pages");
  return (
    <p className="mt-3 rounded-md bg-cobalt-wash px-3 py-2 text-[0.8125rem] text-cobalt-deep">
      <span className="font-semibold">Preliminary results.</span>{" "}
      {active
        ? `From the ${pages} read so far, of ${count(live.addressesKnown, "address", "addresses")} found; updated at ${updateTime.format(new Date(live.asOf))} UTC. They change as more pages are read, and are final when the crawl ends.`
        : `The crawl has ended. These are from ${pages}, until the final results replace them in a moment.`}{" "}
      Until then nothing is compared with earlier crawls, and no score is given.
    </p>
  );
}

const TABS = [
  { label: "Overview", page: "" },
  { label: "Technical audit", page: "/audit" },
  { label: "Pages", page: "/pages" },
  { label: "Content", page: "/content" },
  { label: "Internal links", page: "/structure" },
  { label: "Issues & recommendations", page: "/issues" },
  { label: "History", page: "/history" },
];

/** One crawl's pages: its site, status and coverage, and links between its analysis pages. */
export function CrawlFrame({
  siteId,
  crawlId,
  title,
  description,
  children,
}: {
  siteId: string;
  crawlId: string;
  title: string;
  description: string;
  children: (context: { site: Site; crawl: Crawl }) => ReactNode;
}) {
  const site = useZq<Site>(`/sites/${siteId}`);
  const crawl = useCrawl(crawlId);
  useLiveRefresh(crawl.data);
  const pathname = usePathname();
  return (
    <WebsiteFrame title={title} description={description} parent>
      <ZqView query={site} label="the website">
        {(siteData) => (
          <ZqView query={crawl} label="the crawl">
            {(crawlData) =>
              crawlData.siteId !== siteData.id ? (
                <EmptyState title="This crawl is not of this website" reason="Open the crawl from its own website's page." />
              ) : (
                <>
                  <div className="rounded-card border border-line bg-surface px-5 py-4">
                    <div className="flex flex-wrap items-center gap-x-3 gap-y-2">
                      <Link href={siteHref(siteData.id)} className="font-semibold text-ink hover:underline">
                        {siteData.origin}
                      </Link>
                      <ModeBadge mode={siteData.mode} />
                      <CrawlStatusBadge status={crawlData.status} />
                      <CoverageBadge coverage={crawlData.coverage} />
                    </div>
                    <p className="mt-1.5 text-[0.8125rem] text-ink-soft">
                      Crawl started {crawlData.startedAt ? formatDateTime(crawlData.startedAt) : "not yet"}
                      {crawlData.finishedAt && `, ended ${formatDateTime(crawlData.finishedAt)}`}. Pages analysed:{" "}
                      {crawlData.progress.pagesAnalysed !== undefined ? formatNumber(crawlData.progress.pagesAnalysed) : "not recorded"}, of a limit of{" "}
                      {formatNumber(crawlData.limits.maxPages)}.{" "}
                      <span className="font-mono text-xs">Crawl {crawlData.id}</span>
                    </p>
                    {crawlData.live && <LiveNotice live={crawlData.live} active={isActive(crawlData.status)} />}
                    <nav aria-label="Analysis pages" className="mt-4 -mb-4 flex gap-5 overflow-x-auto border-t border-line">
                      {TABS.map((tab) => {
                        const href = crawlHref(siteId, crawlId, tab.page);
                        const active = tab.page === "" ? pathname === href : pathname.startsWith(href);
                        return (
                          <Link
                            key={tab.page}
                            href={href}
                            aria-current={active ? "page" : undefined}
                            className={cn(
                              "-mt-px border-t-2 py-2.5 text-sm font-medium whitespace-nowrap",
                              active ? "border-cobalt text-cobalt-deep" : "border-transparent text-ink-soft hover:text-ink",
                            )}
                          >
                            {tab.label}
                          </Link>
                        );
                      })}
                    </nav>
                  </div>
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
