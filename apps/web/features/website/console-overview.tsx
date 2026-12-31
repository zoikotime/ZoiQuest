"use client";

import { Radar } from "lucide-react";
import Link from "next/link";
import { useId } from "react";
import { EmptyState } from "@/components/evidence/states";
import { PageArea } from "@/components/shell/page-header";
import { Button } from "@/components/ui/button";
import { Card, CardHeader } from "@/components/ui/card";
import { formatDateTime, formatNumber } from "@/lib/format";
import { cn } from "@/lib/utils";
import { latestFirst, stillChanging, type WebsiteOverview } from "@/lib/website";
import { crawlHref } from "./crawl-frame";
import { useZq } from "./hooks";
import { SiteCard } from "./site-cards";
import { CrawlStatusBadge, ModeBadge, TextLink, ZqView } from "./ui";

/** How many websites the Overview shows. The rest are a click away. */
const SHOWN = 4;

/** The organization's websites on the Overview: their issues and health, and what ran recently. */
export function WebsiteArea() {
  const overview = useZq<WebsiteOverview>("/website/overview", stillChanging);
  const heading = useId();
  const analyze = (
    <Button asChild variant="primary">
      <Link href="/website">
        <Radar aria-hidden /> Analyze a website
      </Link>
    </Button>
  );
  return (
    // Before the first website, the area itself starts with this button.
    <PageArea title="Website Intelligence" actions={overview.data?.sites.length === 0 ? undefined : analyze}>
      <ZqView narrow query={overview} label="your websites">
        {(data) =>
          data.sites.length === 0 ? (
            <EmptyState
              title="No website analysed yet"
              reason="Enter any website address. ZoiQuest reads its pages, checks them and shows what to fix, with the evidence for every issue."
              actions={analyze}
            />
          ) : (
            <>
              <div className="grid gap-3 min-[22rem]:grid-cols-2 sm:gap-4">
                <Figure label="Websites" value={data.sites.length} sub={`${formatNumber(data.totals.public)} public · ${formatNumber(data.totals.owned)} your own`} />
                <Figure label="Critical issues" value={data.totals.critical} tone={data.totals.critical ? "critical" : undefined} sub="In each site's latest report" />
                <Figure label="High issues" value={data.totals.high} sub="In each site's latest report" />
                <Figure label="Analyses running" value={data.totals.crawlsActive} sub={data.totals.crawlsActive ? "Reports fill in as they run" : "None right now"} />
              </div>
              <div className="space-y-3">
                <div className="flex flex-wrap items-center justify-between gap-x-4">
                  <h3 id={heading} className="text-[0.9375rem] font-semibold text-ink">Your websites</h3>
                  {data.sites.length > SHOWN && (
                    <span className="text-[0.8125rem]">
                      <TextLink href="/website/sites">{`See all ${formatNumber(data.sites.length)} websites`}</TextLink>
                    </span>
                  )}
                </div>
                <ul aria-labelledby={heading} className="grid gap-4 sm:grid-cols-2">
                  {latestFirst(data.sites)
                    .slice(0, SHOWN)
                    .map((s) => (
                      <li key={s.site.id} className="flex min-w-0">
                        <SiteCard site={s} />
                      </li>
                    ))}
                </ul>
              </div>
              {data.recent.length > 0 && (
                <Card>
                  <CardHeader title="Recent analyses" />
                  <ul className="divide-y divide-line border-t border-line">
                    {data.recent.slice(0, 6).map((c) => (
                      <li key={c.crawlId}>
                        <Link href={crawlHref(c.siteId, c.crawlId)} className="flex flex-wrap items-center justify-between gap-3 px-5 py-2.5 text-[0.8125rem] hover:bg-sunken">
                          <span className="min-w-0">
                            <span className="font-medium text-cobalt-deep">{hostOf(c.origin)}</span>
                            <span className="ms-2 text-ink-muted">{formatDateTime(c.startedAt ?? c.createdAt)}</span>
                          </span>
                          <span className="flex gap-1.5">
                            <ModeBadge mode={c.mode} />
                            {c.status !== "completed" && <CrawlStatusBadge status={c.status} />}
                          </span>
                        </Link>
                      </li>
                    ))}
                  </ul>
                </Card>
              )}
            </>
          )
        }
      </ZqView>
    </PageArea>
  );
}

const hostOf = (origin: string) => origin.replace(/^https?:\/\//, "");

function Figure({ label, value, sub, tone }: { label: string; value: number; sub?: string; tone?: "critical" }) {
  return (
    <Card className="px-5 py-4">
      <p className="text-[0.8125rem] font-medium text-ink-soft">{label}</p>
      <p className={cn("mt-2 text-4xl font-semibold tracking-tight", tone === "critical" ? "text-rose-deep" : "text-ink")}>{formatNumber(value)}</p>
      {sub && <p className="mt-1 text-xs text-ink-muted">{sub}</p>}
    </Card>
  );
}

const PARTS = [
  { title: "Health score", text: "A provisional score: the share of checks passed, weighted by how serious each one is." },
  { title: "What to fix first", text: "Issues in order of impact, with the pages affected and how to fix them." },
  { title: "Pages, content and links", text: "Every page read, its topics, and how the site links its pages together." },
  { title: "PDF report", text: "A summary to download and share once the analysis ends." },
];

/** Before any analysis: what a report holds, and the way to start one. Never sample figures. */
export function Welcome() {
  return (
    <Card>
      <div className="px-6 py-8 text-center">
        <p className="text-lg font-semibold text-ink">Your website intelligence report will appear here after your first analysis</p>
        <p className="mx-auto mt-1 max-w-xl text-ink-soft">Enter any website address. ZoiQuest reads its pages, checks them and shows what to fix, with the evidence for every issue.</p>
        <Button asChild variant="primary" className="mt-4">
          <Link href="/website">
            <Radar aria-hidden /> Analyze a website
          </Link>
        </Button>
      </div>
      <ul className="grid gap-3 border-t border-line p-5 sm:grid-cols-2 xl:grid-cols-4">
        {PARTS.map((part) => (
          <li key={part.title} className="rounded-md border border-dashed border-line-strong px-4 py-3">
            <p className="font-medium text-ink">{part.title}</p>
            <p className="mt-1 text-[0.8125rem] text-ink-soft">{part.text}</p>
          </li>
        ))}
      </ul>
    </Card>
  );
}
