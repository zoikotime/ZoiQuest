"use client";

import { Search } from "lucide-react";
import Link from "next/link";
import { PageHeader } from "@/components/shell/page-header";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardHeader } from "@/components/ui/card";
import { formatDateTime } from "@/lib/format";
import { PENDING } from "@/lib/modules";
import { isActive, type WebsiteOverview } from "@/lib/website";
import { crawlHref } from "./crawl-frame";
import { useZq } from "./hooks";
import { CrawlStatusBadge, Stat, TextLink, ZqView } from "./ui";

const AREAS = ["/ai-search", "/search", "/backlinks", "/competitors", "/content-optimization", "/website/agent-traffic"];

/** The organization's overview: what has been measured, and which areas have no source yet. */
export function ConsoleOverview() {
  const overview = useZq<WebsiteOverview>("/website/overview", (d) => d.sites.some((s) => s.latestCrawl && isActive(s.latestCrawl.status)));
  return (
    <>
      <PageHeader title="Overview" description="What ZoiQuest has measured for the organization. Areas without a connected data source say so instead of showing figures." />
      <Card>
        <CardHeader title="Website Intelligence" description="Crawls of public and owned websites: technical audit, pages, content, internal links and recommendations.">
          <Button asChild variant="primary" size="sm">
            <Link href="/website">
              <Search aria-hidden /> Analyze a website
            </Link>
          </Button>
        </CardHeader>
        <div className="space-y-4 px-5 pb-5">
          <ZqView query={overview} label="the website overview">
            {(data) =>
              data.sites.length === 0 ? (
                <p className="rounded-md border border-dashed border-line-strong px-4 py-6 text-center text-[0.8125rem] text-ink-soft">
                  No website has been analysed yet. Your website intelligence report will appear here after your first crawl.
                </p>
              ) : (
                <>
                  <div className="grid gap-3 sm:grid-cols-2 xl:grid-cols-5">
                    <Stat label="Public analyses" value={data.totals.public} />
                    <Stat label="Owned websites" value={data.totals.owned} />
                    <Stat label="Crawls in progress" value={data.totals.crawlsActive} />
                    <Stat label="Critical findings" value={data.totals.critical} tone="critical" hint="Latest checked crawl of each site" />
                    <Stat label="High findings" value={data.totals.high} tone="critical" hint="Latest checked crawl of each site" />
                  </div>
                  <ul className="divide-y divide-line rounded-md border border-line">
                    {data.recent.slice(0, 5).map((c) => (
                      <li key={c.crawlId} className="flex flex-wrap items-center justify-between gap-3 px-4 py-2.5 text-[0.8125rem]">
                        <span className="min-w-0">
                          <TextLink href={crawlHref(c.siteId, c.crawlId)}>{c.origin}</TextLink>
                          <span className="ms-2 text-ink-muted">{formatDateTime(c.createdAt)}</span>
                        </span>
                        <span className="flex gap-1.5">
                          {c.mode === "public" && <Badge tone="modeled">Public</Badge>}
                          <CrawlStatusBadge status={c.status} />
                        </span>
                      </li>
                    ))}
                  </ul>
                </>
              )
            }
          </ZqView>
        </div>
      </Card>
      <Card>
        <CardHeader title="Other areas" description="Each needs a data source that is not connected yet. They show no figures until one is." />
        <ul className="grid gap-3 border-t border-line p-5 sm:grid-cols-2 xl:grid-cols-3">
          {AREAS.map((href) => (
            <li key={href} className="rounded-md border border-line px-4 py-3">
              <div className="flex items-center justify-between gap-2">
                <TextLink href={href}>{PENDING[href].title}</TextLink>
                <Badge>No data yet</Badge>
              </div>
              <p className="mt-1 text-[0.8125rem] text-ink-soft">{PENDING[href].shows}</p>
              <p className="mt-1 text-xs text-ink-muted">Needs: {PENDING[href].needs}</p>
            </li>
          ))}
        </ul>
      </Card>
    </>
  );
}
