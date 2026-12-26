"use client";

import { useQueryClient } from "@tanstack/react-query";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useState } from "react";
import { Button } from "@/components/ui/button";
import { Card, CardHeader } from "@/components/ui/card";
import { formatDateTime, formatNumber } from "@/lib/format";
import { isActive, type Challenge, type Mode, type PublicAvailability, type Site, type SiteOverview, type WebsiteOverview } from "@/lib/website";
import { AnalyzeForm } from "./analyze-form";
import { Welcome } from "./console-overview";
import { siteHref } from "./crawl-frame";
import { useOrganization, useZq, useZqAction } from "./hooks";
import { challengeKey } from "./site-view";
import { SitesTable } from "./site-cards";
import { ActionResult, CrawlStatusBadge, SiteStatusBadge, TextLink, WebsiteFrame, ZqView, inputClass } from "./ui";

const activeSites = (data: WebsiteOverview) => data.sites.some((s) => s.latestCrawl && isActive(s.latestCrawl.status));

export function OverviewView() {
  const overview = useZq<WebsiteOverview>("/website/overview", activeSites);
  const availability = useZq<PublicAvailability>("/public-analysis");
  return (
    <WebsiteFrame title="Analyze a website" description="Enter any website to see its health, its issues and what to fix first.">
      <Card>
        <div className="px-5 py-5">
          <ZqView query={availability} label="whether website analysis is available">
            {(a) => <AnalyzeForm availability={a} />}
          </ZqView>
        </div>
      </Card>
      <ZqView query={overview} label="your websites">
        {(data) =>
          data.sites.length === 0 ? (
            <Welcome />
          ) : (
            <Card>
              <CardHeader title="Your analyses" description="Open a website for its latest report.">
                <TextLink href="/website/sites#add">Add a website you own</TextLink>
              </CardHeader>
              <div className="border-t border-line">
                <SitesTable sites={data.sites} />
              </div>
            </Card>
          )
        }
      </ZqView>
    </WebsiteFrame>
  );
}

/** Websites: owned sites and public analyses in separate lists, and adding a site the organization owns. */
export function SitesView() {
  const overview = useZq<WebsiteOverview>("/website/overview", activeSites);
  return (
    <WebsiteFrame title="Websites" description="Your own websites, and the public websites you have analysed.">
      <ZqView query={overview} label="the websites">
        {(data) => (
          <>
            <SiteList
              title="Your websites"
              description="Crawled after you prove ownership and an admin authorizes it, up to the page limit you choose. Pages your robots.txt blocks are not read."
              mode="owned"
              sites={data.sites.filter((s) => s.site.mode === "owned")}
              empty="No website of your own yet. Add one below."
            />
            <SiteList
              title="Public websites"
              description="Analysed from what anyone can see, without ownership."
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
        {mode === "public" && <TextLink href="/website">Analyze a website</TextLink>}
      </CardHeader>
      {sites.length === 0 ? (
        <p className="border-t border-line px-5 py-6 text-ink-soft">{empty}</p>
      ) : (
        <ul className="divide-y divide-line border-t border-line">
          {sites.map(({ site, latestCrawl, latestChecked }) => (
            <li key={site.id} className="flex flex-wrap items-center justify-between gap-3 px-5 py-3 text-[0.8125rem]">
              <span className="min-w-0">
                <Link href={siteHref(site.id)} className="font-medium text-cobalt-deep hover:underline">{site.host}</Link>
                <span className="block text-ink-soft">
                  {latestCrawl ? `Last analysed ${formatDateTime(latestCrawl.createdAt)}` : "Not analysed yet"}
                  {latestChecked && ` · ${formatNumber(latestChecked.findingsTotal)} ${latestChecked.findingsTotal === 1 ? "issue" : "issues"}`}
                </span>
              </span>
              <span className="flex flex-wrap gap-1.5">
                {(site.mode === "owned" || site.status !== "authorized") && <SiteStatusBadge status={site.status} mode={site.mode} />}
                {latestCrawl && latestCrawl.status !== "completed" && <CrawlStatusBadge status={latestCrawl.status} />}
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
        description="You get a short code to publish on the site. Once ZoiQuest finds it, an admin can authorize crawling and start a crawl."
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
