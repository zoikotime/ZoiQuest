"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useState } from "react";
import { Button } from "@/components/ui/button";
import { Card, CardHeader } from "@/components/ui/card";
import { Select } from "@/components/ui/select";
import { formatDateTime, formatNumber } from "@/lib/format";
import { PURPOSE, publicAvailabilityText, type PublicAvailability, type Site } from "@/lib/website";
import { siteHref } from "./crawl-frame";
import { useOrganization, useZq, useZqAction } from "./hooks";
import { ActionResult, SiteStatusBadge, WebsiteFrame, ZqView, inputClass } from "./ui";

export function PublicView() {
  const availability = useZq<PublicAvailability>("/public-analysis");
  const sites = useZq<Site[]>("/public-sites");
  return (
    <WebsiteFrame
      title="Public analysis"
      description="Analyse a website the organization does not own, from what anyone can see. The site never becomes the organization's."
    >
      <ZqView query={availability} label="whether public analysis is available">
        {(a) => (
          <div className="grid gap-5 xl:grid-cols-3">
            <Card className="xl:col-span-2">
              <CardHeader title="Start a public analysis" description="State why the site is analysed. The purpose is recorded with the analysis." />
              <AddPublicSite availability={a} />
            </Card>
            <Card>
              <CardHeader title="What public analysis can and cannot show" />
              <div className="space-y-3 px-5 pb-5 text-[0.8125rem] text-ink-soft">
                <p>
                  <span className="font-medium text-ink">Observed:</span> status codes, redirects, titles, descriptions, headings, canonicals, robots
                  directives, robots.txt, sitemaps, internal and external links, image alt text, structured data, page structure and content signals.
                </p>
                <p>
                  <span className="font-medium text-ink">Not available:</span> traffic, rankings, Search Console data, backlink counts and anything
                  only the owner can see. ZoiQuest never estimates them.
                </p>
                <p>
                  <span className="font-medium text-ink">Limits:</span> a first crawl reads at most {formatNumber(a.firstCrawlMaxPages)} pages; a
                  later one can read up to {formatNumber(a.maxPages)} when the first stopped at its limit. Requests are at least{" "}
                  {formatNumber(a.minDelayMs)} ms apart, robots.txt is always followed, and sites that asked not to be crawled are refused.
                </p>
              </div>
            </Card>
            <Card className="xl:col-span-2">
              <CardHeader title="How ZoiQuest crawls public sites" description="What site owners see, and the rights the crawler honours." />
              <CrawlerIdentity availability={a} />
            </Card>
            <Card>
              <CardHeader title="Limits in the last 24 hours" description="Counted over a rolling 24 hours, so capacity returns as earlier analyses age." />
              <Quotas availability={a} />
            </Card>
          </div>
        )}
      </ZqView>
      <Card>
        <CardHeader title="Public analyses" description="Separate from the organization's own websites." />
        <ZqView query={sites} label="the public analyses">
          {(list) =>
            list.length === 0 ? (
              <p className="border-t border-line px-5 py-6 text-ink-soft">No public analysis yet.</p>
            ) : (
              <ul className="divide-y divide-line border-t border-line">
                {list.map((s) => (
                  <li key={s.id} className="flex flex-wrap items-center justify-between gap-3 px-5 py-3 text-[0.8125rem]">
                    <span>
                      <Link href={siteHref(s.id)} className="font-medium text-cobalt-deep hover:underline">{s.origin}</Link>
                      <span className="block text-ink-soft">
                        {s.publicPurpose ? PURPOSE[s.publicPurpose] ?? s.publicPurpose : "Purpose not recorded"} · added {formatDateTime(s.createdAt)}
                      </span>
                    </span>
                    <SiteStatusBadge status={s.status} mode="public" />
                  </li>
                ))}
              </ul>
            )
          }
        </ZqView>
      </Card>
    </WebsiteFrame>
  );
}

function AddPublicSite({ availability }: { availability: PublicAvailability }) {
  const { isAdmin } = useOrganization();
  const router = useRouter();
  const [url, setUrl] = useState("");
  const [purpose, setPurpose] = useState(availability.purposes[0] ?? "");
  const [confirmed, setConfirmed] = useState(false);
  const add = useZqAction<{ url: string; purpose: string; confirmLawfulPurpose: boolean }, Site>("/public-sites");
  const purposes = availability.purposes.map((value) => ({ value, label: PURPOSE[value] ?? value }));
  return (
    <form
      className="space-y-3 px-5 pb-5"
      onSubmit={(event) => {
        event.preventDefault();
        add.mutate({ url: url.trim(), purpose, confirmLawfulPurpose: confirmed }, { onSuccess: (site) => router.push(siteHref(site.id)) });
      }}
    >
      {!availability.enabled ? (
        <p role="status" className="rounded-md bg-amber-wash px-3 py-2 text-[0.8125rem] text-amber-deep">
          {publicAvailabilityText(availability) ?? "Public analysis of third-party websites is not available."}
        </p>
      ) : availability.scope === "local_test_sites_only" ? (
        <p role="status" className="rounded-md bg-amber-wash px-3 py-2 text-[0.8125rem] text-amber-deep">
          Development environment: only configured local test sites can be analysed. {publicAvailabilityText(availability)}
        </p>
      ) : null}
      <label className="block text-[0.8125rem] text-ink-soft">
        Website address
        <input type="url" required value={url} onChange={(e) => setUrl(e.target.value)} placeholder="https://www.example.com" className={`${inputClass} mt-1`} disabled={!isAdmin || !availability.enabled} />
      </label>
      <Select label="Purpose" value={purpose} options={purposes} onChange={setPurpose} />
      <label className="flex items-start gap-2 text-[0.8125rem] text-ink-soft">
        <input type="checkbox" checked={confirmed} onChange={(e) => setConfirmed(e.target.checked)} className="mt-0.5" disabled={!isAdmin || !availability.enabled} />
        I confirm the organization has a lawful purpose for this analysis, and that it does not claim to own this website.
      </label>
      <div className="flex flex-wrap items-center gap-3">
        <Button type="submit" variant="primary" disabled={!isAdmin || !availability.enabled || !confirmed || !url.trim() || add.isPending}>
          {add.isPending ? "Adding" : "Add public analysis"}
        </Button>
        {!isAdmin && <span className="text-[0.8125rem] text-ink-muted">Only an admin of the organization can start a public analysis.</span>}
      </div>
      <ActionResult error={add.error} />
    </form>
  );
}

/** The crawler's identity, the page that explains it to site owners, and the rights it honours. */
function CrawlerIdentity({ availability: a }: { availability: PublicAvailability }) {
  return (
    <div className="space-y-3 px-5 pb-5 text-[0.8125rem] text-ink-soft">
      <dl className="grid gap-x-4 gap-y-2 sm:grid-cols-[12rem_1fr]">
        <dt className="font-medium text-ink">User agent</dt>
        <dd className="font-mono text-xs break-all text-ink">{a.userAgent}</dd>
        <dt className="font-medium text-ink">Information page for site owners</dt>
        <dd>
          {a.crawlerInfoUrl ? (
            <a href={a.crawlerInfoUrl} className="text-cobalt-deep break-all hover:underline">
              {a.crawlerInfoUrl}
            </a>
          ) : (
            <>
              Not published yet.{" "}
              <a href="/zoiquestbot.html" className="text-cobalt-deep hover:underline">
                Read the draft
              </a>
            </>
          )}
        </dd>
        <dt className="font-medium text-ink">Contact for site owners</dt>
        <dd>{a.crawlerContact ?? "Not set yet"}</dd>
        <dt className="font-medium text-ink">Policy version</dt>
        <dd>{a.policyVersion ?? "Not recorded yet. It is recorded once the legal review approves public analysis."}</dd>
      </dl>
      <p>
        robots.txt is always followed. Pages whose owners reserve text and data mining rights (TDMRep) are neither stored nor analysed, and a site
        whose owner opts out is refused, with its analyses deleted for every organization. Pages behind a sign-in are never read.
      </p>
      {!a.contentDownloads && <p>Full copies of public pages cannot be downloaded. The findings, and the page facts behind them, can be viewed.</p>}
    </div>
  );
}

/** The organization's use of its public analysis limits, and the limit each analysed site has. */
function Quotas({ availability: { quotas, usage } }: { availability: PublicAvailability }) {
  const rows: [string, string, string?][] = [
    ["Public analyses at once", `${formatNumber(usage.activeCrawls)} of ${formatNumber(quotas.maxActiveCrawls)} running`],
    ["New public sites", `${formatNumber(usage.sitesAdded)} of ${formatNumber(quotas.maxNewSitesPerDay)} added`],
    [
      "Pages requested",
      `${formatNumber(usage.pagesRequested)} of ${formatNumber(quotas.maxPagesPerDay)}`,
      "A running analysis counts at its page limit until it ends.",
    ],
    [
      "Analyses of one site",
      `At most ${formatNumber(quotas.maxCrawlsPerSitePerDay)}`,
      "From all organizations together, to protect the site.",
    ],
  ];
  return (
    <dl className="divide-y divide-line border-t border-line text-[0.8125rem]">
      {rows.map(([label, value, hint]) => (
        <div key={label} className="px-5 py-2.5">
          <dt className="text-ink-soft">{label}</dt>
          <dd className="font-medium tabular-nums text-ink">{value}</dd>
          {hint && <dd className="text-xs text-ink-muted">{hint}</dd>}
        </div>
      ))}
    </dl>
  );
}
