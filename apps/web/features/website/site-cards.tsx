"use client";

import { ChevronRight } from "lucide-react";
import Link from "next/link";
import { VIZ } from "@/components/charts/segmented-bar";
import { Card } from "@/components/ui/card";
import { formatDate, formatNumber } from "@/lib/format";
import { cn } from "@/lib/utils";
import { isActive, scoreOutOf, type SiteOverview } from "@/lib/website";
import { crawlHref, siteHref } from "./crawl-frame";
import { CrawlStatusBadge, Dash, ModeBadge } from "./ui";

/** Where a site's row or card leads: its latest report, or the site's page before its first crawl. */
export const siteTarget = ({ site, latestCrawl }: SiteOverview) => (latestCrawl ? crawlHref(site.id, latestCrawl.id) : siteHref(site.id));

const issuesOf = (s: SiteOverview, severity: string) => {
  const f = s.latestChecked?.findings?.[severity];
  return f ? f.errors + f.warnings : 0;
};

/** A site's health score, or why there is none, in a few words. */
export function HealthValue({ site, size = "md" }: { site: SiteOverview; size?: "md" | "lg" }) {
  const checked = site.latestChecked;
  if (!checked) return <span className="text-[0.8125rem] text-ink-muted">{site.latestCrawl && isActive(site.latestCrawl.status) ? "Analysing" : "Not checked"}</span>;
  const value = checked.score.value;
  if (value === null) return <span className="text-[0.8125rem] text-ink-muted">Not scored</span>;
  const color = value >= 80 ? VIZ.good : value >= 50 ? VIZ.warning : VIZ.critical;
  return (
    <span className="inline-flex items-center gap-2">
      <span aria-hidden className="size-2.5 rounded-full" style={{ backgroundColor: color }} />
      <span className={cn("font-semibold text-ink tabular-nums", size === "lg" ? "text-3xl" : "text-sm")}>{value}</span>
      <span className="text-[0.8125rem] text-ink-muted">{scoreOutOf(checked.score.state)}</span>
    </span>
  );
}

/** One site on the Overview: its health, its issues and its latest crawl, leading to the report. */
export function SiteCard({ site: s }: { site: SiteOverview }) {
  const critical = issuesOf(s, "critical");
  const high = issuesOf(s, "high");
  const crawl = s.latestCrawl;
  return (
    <Card className="flex w-full flex-col">
      <Link href={siteTarget(s)} className="group flex flex-1 flex-col gap-3 rounded-card px-5 py-4 hover:bg-sunken/60">
        <div className="flex items-start justify-between gap-3">
          <div className="min-w-0">
            <p className="truncate font-semibold text-ink group-hover:underline">{s.site.host}</p>
            <p className="mt-0.5 text-xs text-ink-muted">{crawl ? `Last analysed ${formatDate(crawl.finishedAt ?? crawl.createdAt)}` : "Not analysed yet"}</p>
          </div>
          <ModeBadge mode={s.site.mode} />
        </div>
        <HealthValue site={s} size="lg" />
        <dl className="grid grid-cols-3 gap-2 text-[0.8125rem]">
          <div>
            <dt className="text-xs text-ink-muted">Critical</dt>
            <dd className={cn("font-semibold tabular-nums", critical ? "text-rose-deep" : "text-ink")}>{s.latestChecked ? formatNumber(critical) : <Dash />}</dd>
          </div>
          <div>
            <dt className="text-xs text-ink-muted">High</dt>
            <dd className="font-semibold text-ink tabular-nums">{s.latestChecked ? formatNumber(high) : <Dash />}</dd>
          </div>
          <div>
            <dt className="text-xs text-ink-muted">All issues</dt>
            <dd className="font-semibold text-ink tabular-nums">{s.latestChecked ? formatNumber(s.latestChecked.findingsTotal) : <Dash />}</dd>
          </div>
        </dl>
        <div className="mt-auto flex items-center justify-between gap-2 text-[0.8125rem]">
          {crawl && crawl.status !== "completed" ? <CrawlStatusBadge status={crawl.status} /> : <span className="text-ink-soft">View report</span>}
          <ChevronRight className="size-4 text-ink-muted rtl:rotate-180" aria-hidden />
        </div>
      </Link>
    </Card>
  );
}

/** Every site in one table: kind, last analysis, health and issues, each row leading to its report. */
export function SitesTable({ sites }: { sites: SiteOverview[] }) {
  return (
    <div className="overflow-x-auto" role="region" aria-label="Websites" tabIndex={0}>
      <table className="w-full text-[0.8125rem]">
        <thead className="bg-sunken text-ink-soft">
          <tr>
            <th scope="col" className="h-9 px-2.5 ps-5 text-start font-medium">Website</th>
            <th scope="col" className="px-2.5 text-start font-medium">Last analysed</th>
            <th scope="col" className="px-2.5 text-start font-medium">Health</th>
            <th scope="col" className="px-2.5 text-end font-medium">Critical</th>
            <th scope="col" className="px-2.5 text-end font-medium">High</th>
            <th scope="col" className="px-2.5 pe-5 text-end font-medium">All issues</th>
          </tr>
        </thead>
        <tbody>
          {sites.map((s) => {
            const crawl = s.latestCrawl;
            return (
              <tr key={s.site.id} className="border-t border-line align-middle hover:bg-sunken/60">
                <th scope="row" className="px-2.5 py-2.5 ps-5 text-start font-medium">
                  <span className="flex flex-wrap items-center gap-2">
                    <Link href={siteTarget(s)} className="text-cobalt-deep hover:underline">{s.site.host}</Link>
                    <ModeBadge mode={s.site.mode} />
                  </span>
                </th>
                <td className="px-2.5 py-2.5 whitespace-nowrap">
                  {crawl ? (
                    <span className="flex items-center gap-2">
                      {formatDate(crawl.finishedAt ?? crawl.createdAt)}
                      {crawl.status !== "completed" && <CrawlStatusBadge status={crawl.status} />}
                    </span>
                  ) : (
                    <span className="text-ink-muted">Not yet</span>
                  )}
                </td>
                <td className="px-2.5 py-2.5"><HealthValue site={s} /></td>
                <td className={cn("px-2.5 py-2.5 text-end tabular-nums", issuesOf(s, "critical") && "font-semibold text-rose-deep")}>
                  {s.latestChecked ? formatNumber(issuesOf(s, "critical")) : <Dash />}
                </td>
                <td className="px-2.5 py-2.5 text-end tabular-nums">{s.latestChecked ? formatNumber(issuesOf(s, "high")) : <Dash />}</td>
                <td className="px-2.5 py-2.5 pe-5 text-end tabular-nums">{s.latestChecked ? formatNumber(s.latestChecked.findingsTotal) : <Dash />}</td>
              </tr>
            );
          })}
        </tbody>
      </table>
    </div>
  );
}
