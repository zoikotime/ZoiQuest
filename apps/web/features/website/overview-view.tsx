"use client";

import { useQueryClient } from "@tanstack/react-query";
import { Plus } from "lucide-react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useState } from "react";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardHeader } from "@/components/ui/card";
import { formatDateTime, formatNumber } from "@/lib/format";
import { PURPOSE, coverageText, isActive, type Challenge, type Mode, type PublicAvailability, type Site, type SiteOverview, type WebsiteOverview } from "@/lib/website";
import { AnalyzeForm } from "./analyze-form";
import { crawlHref, siteHref } from "./crawl-frame";
import { useOrganization, useZq, useZqAction } from "./hooks";
import { challengeKey } from "./site-view";
import { ActionResult, CoverageBadge, CrawlStatusBadge, ModeBadge, SiteStatusBadge, Stat, TextLink, WebsiteFrame, ZqView, inputClass } from "./ui";

const activeSites = (data: WebsiteOverview) => data.sites.some((s) => s.latestCrawl && isActive(s.latestCrawl.status));

export function OverviewView() {
  const overview = useZq<WebsiteOverview>("/website/overview", activeSites);
  const availability = useZq<PublicAvailability>("/public-analysis");
  return (
    <WebsiteFrame
      title="Website Intelligence"
      description="Enter a website to crawl it and get its technical health, structure, content and what to fix first, with the evidence for every finding."
      actions={
        <Button asChild>
          <Link href="/website/sites#add">
            <Plus aria-hidden /> Add a website you own
          </Link>
        </Button>
      }
    >
      <Card>
        <CardHeader
          title="Analyze a website"
          description="ZoiQuest reads the site's public pages, checks them against its technical rules, analyses their links and text, and builds a report as the crawl runs."
        />
        <div className="px-5 pb-5">
          <ZqView query={availability} label="whether website analysis is available">
            {(a) => <AnalyzeForm availability={a} />}
          </ZqView>
        </div>
      </Card>
      <ZqView query={overview} label="the overview">
        {(data) =>
          data.sites.length === 0 ? (
            <FirstReport />
          ) : (
            <>
              <div className="grid gap-3 sm:grid-cols-2 xl:grid-cols-5">
                <Stat label="Public analyses" value={data.totals.public} hint="Sites analysed without ownership" />
                <Stat label="Owned websites" value={data.totals.owned} hint={`${formatNumber(data.totals.ownedAuthorized)} authorized for crawling`} />
                <Stat label="Crawls in progress" value={data.totals.crawlsActive} />
                <Stat label="Critical findings" value={data.totals.critical} tone="critical" hint="Across each site's latest checked crawl" />
                <Stat label="High findings" value={data.totals.high} tone="critical" hint="Across each site's latest checked crawl" />
              </div>
              <SitesHealth sites={data.sites} />
              <Card>
                <CardHeader title="Recent crawls" description="The organization's latest ten crawls." />
                {data.recent.length === 0 ? (
                  <p className="border-t border-line px-5 py-6 text-ink-soft">No crawl has been started yet.</p>
                ) : (
                  <ul className="divide-y divide-line border-t border-line">
                    {data.recent.map((c) => (
                      <li key={c.crawlId} className="flex flex-wrap items-center justify-between gap-3 px-5 py-2.5 text-[0.8125rem]">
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
                )}
              </Card>
            </>
          )
        }
      </ZqView>
    </WebsiteFrame>
  );
}

const REPORT_PARTS = [
  { title: "Technical audit", text: "Status codes, redirects, titles, descriptions, headings, canonicals, robots directives, sitemaps, broken links, images and structured data, each rule with its evidence." },
  { title: "Pages", text: "Every page read, with its indexability, click depth, links, main-text length and the evidence behind each finding." },
  { title: "Content intelligence", text: "The site's main topics, topics without a page of their own, titles that miss their topic, readability, and related pages that do not link to each other." },
  { title: "Internal links", text: "Click depth from the home page, the most and least linked pages by link importance, and how link value spreads across sections." },
  { title: "Recommendations", text: "What to fix first: which pages, the evidence, why it matters and how to fix it." },
];

/** Before any analysis: what the report will hold, instead of sample figures. */
function FirstReport() {
  return (
    <Card>
      <CardHeader
        title="Your website intelligence report will appear here after your first analysis"
        description="Enter a website above. The report fills in while the crawl runs; nothing is shown until it has been measured."
      />
      <ul className="grid gap-3 border-t border-line p-5 sm:grid-cols-2 xl:grid-cols-5">
        {REPORT_PARTS.map((part) => (
          <li key={part.title} className="rounded-md border border-dashed border-line-strong px-4 py-3">
            <p className="font-medium text-ink">{part.title}</p>
            <p className="mt-1 text-[0.8125rem] text-ink-soft">{part.text}</p>
          </li>
        ))}
      </ul>
    </Card>
  );
}

function SitesHealth({ sites }: { sites: SiteOverview[] }) {
  return (
    <Card>
      <CardHeader title="Websites" description="Each site's latest crawl and its latest checked results. A withheld score means the evidence is not enough to score." />
      <div className="overflow-x-auto border-t border-line" role="region" aria-label="Websites" tabIndex={0}>
        <table className="w-full text-[0.8125rem]">
          <thead className="bg-sunken text-ink-soft">
            <tr>
              <th scope="col" className="h-9 px-2.5 ps-5 text-start font-medium">Website</th>
              <th scope="col" className="px-2.5 text-start font-medium">Kind</th>
              <th scope="col" className="px-2.5 text-start font-medium">Latest crawl</th>
              <th scope="col" className="px-2.5 text-start font-medium">Health</th>
              <th scope="col" className="px-2.5 text-end font-medium">Critical</th>
              <th scope="col" className="px-2.5 text-end font-medium">High</th>
              <th scope="col" className="px-2.5 pe-5 text-end font-medium">All findings</th>
            </tr>
          </thead>
          <tbody>
            {sites.map(({ site, latestCrawl, latestChecked }) => {
              const counts = latestChecked?.findings;
              const sum = (severity: string) => (counts?.[severity] ? counts[severity].errors + counts[severity].warnings : null);
              return (
                <tr key={site.id} className="border-t border-line align-top hover:bg-sunken/60">
                  <th scope="row" className="px-2.5 py-2.5 ps-5 text-start font-medium">
                    <Link href={siteHref(site.id)} className="text-cobalt-deep hover:underline">{site.origin}</Link>
                    <span className="mt-1 block"><SiteStatusBadge status={site.status} mode={site.mode} /></span>
                  </th>
                  <td className="px-2.5 py-2.5"><ModeBadge mode={site.mode} /></td>
                  <td className="px-2.5 py-2.5">
                    {latestCrawl ? (
                      <>
                        <Link href={crawlHref(site.id, latestCrawl.id)} className="text-cobalt-deep hover:underline">{formatDateTime(latestCrawl.createdAt)}</Link>
                        <span className="mt-1 flex flex-wrap gap-1.5">
                          <CrawlStatusBadge status={latestCrawl.status} />
                          {latestCrawl.status !== "queued" && latestCrawl.status !== "running" && <CoverageBadge coverage={latestCrawl.coverage} />}
                        </span>
                      </>
                    ) : (
                      <span className="text-ink-muted">Never crawled</span>
                    )}
                  </td>
                  <td className="px-2.5 py-2.5">
                    {!latestChecked ? (
                      <span className="text-ink-muted">Not checked yet</span>
                    ) : latestChecked.score.state === "withheld" || latestChecked.score.value === null ? (
                      <span className="text-ink-muted">Withheld</span>
                    ) : (
                      <span>
                        <span className="font-semibold tabular-nums">{latestChecked.score.value}</span>
                        <span className="text-ink-muted"> / 100, provisional</span>
                      </span>
                    )}
                    {latestChecked?.outdated && <span className="block text-xs text-amber-deep">Older rule set</span>}
                  </td>
                  <td className="px-2.5 py-2.5 text-end tabular-nums">{sum("critical") ?? <span className="text-ink-muted">Not available</span>}</td>
                  <td className="px-2.5 py-2.5 text-end tabular-nums">{sum("high") ?? <span className="text-ink-muted">Not available</span>}</td>
                  <td className="px-2.5 py-2.5 pe-5 text-end tabular-nums">{latestChecked ? formatNumber(latestChecked.findingsTotal) : <span className="text-ink-muted">Not available</span>}</td>
                </tr>
              );
            })}
          </tbody>
        </table>
      </div>
    </Card>
  );
}

/** Websites: owned sites and public analyses in separate lists, and adding a site the organization owns. */
export function SitesView() {
  const overview = useZq<WebsiteOverview>("/website/overview", activeSites);
  return (
    <WebsiteFrame title="Websites" description="Sites the organization owns, and sites it analyses publicly. Ownership is checked by ZoiQuest, never assumed.">
      <ZqView query={overview} label="the websites">
        {(data) => (
          <>
            <SiteList
              title="Owned websites"
              description="Crawled only after the organization proves ownership and an admin authorizes crawling."
              mode="owned"
              sites={data.sites.filter((s) => s.site.mode === "owned")}
              empty="No owned website yet. Add one below."
            />
            <SiteList
              title="Public analyses"
              description="Websites analysed without ownership, from what anyone can see. They never belong to the organization."
              mode="public"
              sites={data.sites.filter((s) => s.site.mode === "public")}
              empty="No public analysis yet."
            />
          </>
        )}
      </ZqView>
      <AddOwnedSite />
    </WebsiteFrame>
  );
}

function SiteList({ title, description, sites, empty, mode }: { title: string; description: string; sites: SiteOverview[]; empty: string; mode: Mode }) {
  return (
    <Card>
      <CardHeader title={title} description={description}>
        {mode === "public" && <TextLink href="/website/public">Start a public analysis</TextLink>}
      </CardHeader>
      {sites.length === 0 ? (
        <p className="border-t border-line px-5 py-6 text-ink-soft">{empty}</p>
      ) : (
        <ul className="divide-y divide-line border-t border-line">
          {sites.map(({ site, latestCrawl, latestChecked }) => (
            <li key={site.id} className="flex flex-wrap items-center justify-between gap-3 px-5 py-3 text-[0.8125rem]">
              <span className="min-w-0">
                <Link href={siteHref(site.id)} className="font-medium text-cobalt-deep hover:underline">{site.origin}</Link>
                <span className="block text-ink-soft">
                  {site.mode === "public" && site.publicPurpose ? `${PURPOSE[site.publicPurpose] ?? site.publicPurpose}. ` : ""}
                  {latestCrawl ? `Last crawl ${formatDateTime(latestCrawl.createdAt)}: ${coverageText(latestCrawl.coverage).toLowerCase()}.` : "Never crawled."}
                  {latestChecked && ` ${formatNumber(latestChecked.findingsTotal)} findings.`}
                </span>
              </span>
              <span className="flex flex-wrap gap-1.5">
                <SiteStatusBadge status={site.status} mode={site.mode} />
                {latestCrawl && <CrawlStatusBadge status={latestCrawl.status} />}
              </span>
            </li>
          ))}
        </ul>
      )}
    </Card>
  );
}

function AddOwnedSite() {
  const { isAdmin, organization } = useOrganization();
  const router = useRouter();
  const client = useQueryClient();
  const [url, setUrl] = useState("");
  const register = useZqAction<{ url: string }, { site: Site; challenge: Challenge }>("/sites");
  // Shown once the organization is known: before that, who may add a site is not known either.
  if (!organization) return null;
  return (
    <Card id="add">
      <CardHeader
        title="Add a website you own"
        description="ZoiQuest gives you a token to publish on the site. Crawling starts only after the token is found and an admin authorizes it."
      />
      <form
        className="flex flex-wrap items-end gap-3 px-5 pb-5"
        onSubmit={(event) => {
          event.preventDefault();
          register.mutate(
            { url: url.trim() },
            {
              onSuccess: (result) => {
                // The token is shown once, on the site's page, to publish on the site.
                client.setQueryData(challengeKey(result.site.id), result.challenge);
                router.push(siteHref(result.site.id));
              },
            },
          );
        }}
      >
        <label className="min-w-64 flex-1 text-[0.8125rem] text-ink-soft">
          Website address
          <input
            type="url"
            required
            value={url}
            onChange={(e) => setUrl(e.target.value)}
            placeholder="https://www.example.com"
            className={`${inputClass} mt-1`}
            disabled={!isAdmin}
          />
        </label>
        <Button type="submit" variant="primary" disabled={!isAdmin || register.isPending || !url.trim()}>
          {register.isPending ? "Adding" : "Add website"}
        </Button>
        {!isAdmin && <p className="w-full text-[0.8125rem] text-ink-muted">Only an admin of the organization can add a website.</p>}
        <div className="w-full">
          <ActionResult error={register.error} />
        </div>
      </form>
    </Card>
  );
}
