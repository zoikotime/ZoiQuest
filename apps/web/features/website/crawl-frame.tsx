"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";
import type { ReactNode } from "react";
import { EmptyState } from "@/components/evidence/states";
import { formatDateTime, formatNumber } from "@/lib/format";
import { cn } from "@/lib/utils";
import { isActive, type Crawl, type Site } from "@/lib/website";
import { useZq } from "./hooks";
import { CoverageBadge, CrawlStatusBadge, ModeBadge, WebsiteFrame, ZqView } from "./ui";

export const siteHref = (siteId: string) => `/website/sites/${siteId}`;
export const crawlHref = (siteId: string, crawlId: string, page = "") => `/website/sites/${siteId}/crawls/${crawlId}${page}`;

/** The site and crawl every analysis page needs. A running crawl is re-read every few seconds. */
export function useCrawl(crawlId: string) {
  return useZq<Crawl>(`/crawls/${crawlId}`, (crawl) => isActive(crawl.status));
}

const TABS = [
  { label: "Analysis", page: "" },
  { label: "Issues & recommendations", page: "/issues" },
  { label: "Pages", page: "/pages" },
  { label: "Structure", page: "/structure" },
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

/** The API's answer when checks or pages are not available yet, shown as missing data. */
export const CHECKS_MISSING = (error: { code: string; message: string }) =>
  error.code === "checks_not_available" || error.code === "pages_removed" || error.code === "no_comparison_available"
    ? { title: "Not available for this crawl", reason: error.message }
    : null;
