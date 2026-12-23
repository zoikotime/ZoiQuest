"use client";

import { Card, CardHeader } from "@/components/ui/card";
import { formatNumber } from "@/lib/format";
import type { StructureSummary } from "@/lib/website";
import { LinkImportance } from "./analysis-view";
import { CHECKS_MISSING, CrawlFrame, crawlHref } from "./crawl-frame";
import { useZq } from "./hooks";
import { Stat, TextLink, ZqView } from "./ui";

export function StructureView({ siteId, crawlId }: { siteId: string; crawlId: string }) {
  return (
    <CrawlFrame
      siteId={siteId}
      crawlId={crawlId}
      title="Internal links"
      description="How pages are linked: click depth from the home page over links crawlers follow, link importance, sections, and weakly linked pages."
    >
      {() => (
        <>
          <Structure siteId={siteId} crawlId={crawlId} />
          <LinkImportance siteId={siteId} crawlId={crawlId} />
        </>
      )}
    </CrawlFrame>
  );
}

function Structure({ siteId, crawlId }: { siteId: string; crawlId: string }) {
  const summary = useZq<StructureSummary>(`/crawls/${crawlId}/structure`);
  const pagesHref = (params: string) => `${crawlHref(siteId, crawlId, "/pages")}?${params}`;
  return (
    <ZqView query={summary} label="the structure" missing={CHECKS_MISSING}>
      {(s) => (
        <>
          {!s.certain && (
            <p role="status" className="rounded-card border border-amber/35 bg-amber-wash px-4 py-3 text-[0.8125rem] text-amber-deep">
              {s.coverage.state === "complete"
                ? "Some pages had more links than were stored, so the structure may be missing links."
                : "The crawl did not reach every page, so depths are upper bounds and counts that need the whole site are withheld."}
            </p>
          )}
          <div className="grid gap-3 sm:grid-cols-2 xl:grid-cols-4">
            <Stat label="Pages read" value={s.pagesRead} hint={`${formatNumber(s.notRead)} other addresses were not pages that could be read`} />
            <Stat label="Deepest page (clicks)" value={s.depth.max} hint={s.certain ? undefined : "At most"} />
            <Stat label={`Deeper than ${s.depth.limit} clicks`} value={s.depth.deeperThanLimit} hint={s.certain ? undefined : "Needs complete coverage"} />
            <Stat label="Not linked from the home page" value={s.depth.notLinked} hint={s.certain ? "No followed path from the home page" : "Needs complete coverage"} />
          </div>
          <div className="grid gap-5 xl:grid-cols-3">
            <Card className="xl:col-span-2">
              <CardHeader title="Pages by click depth" description="Clicks from the home page. A redirect is not a click.">
                <TextLink href={pagesHref("sort=depth")}>Deepest pages</TextLink>
              </CardHeader>
              <DepthBars summary={s} />
            </Card>
            <Card>
              <CardHeader title="Internal linking" />
              <dl className="grid grid-cols-[1fr_auto] gap-y-2 px-5 pb-5 text-[0.8125rem]">
                <dt className="text-ink-muted">Followed internal links</dt>
                <dd className="text-end tabular-nums">{formatNumber(s.links.internalFollowed)}</dd>
                <dt className="text-ink-muted">Nofollow internal links</dt>
                <dd className="text-end tabular-nums">{formatNumber(s.links.internalNofollow)}</dd>
                <dt className="text-ink-muted">External links</dt>
                <dd className="text-end tabular-nums">{formatNumber(s.links.external)}</dd>
                <dt className="text-ink-muted">Pages whose links were cut off</dt>
                <dd className="text-end tabular-nums">{formatNumber(s.links.pagesWithLinksCutOff)}</dd>
                <dt className="text-ink-muted">Pages no other page links to (followed)</dt>
                <dd className="text-end tabular-nums">{s.inbound.pagesWithoutFollowedInbound === null ? <span className="text-ink-muted">Needs complete coverage</span> : formatNumber(s.inbound.pagesWithoutFollowedInbound)}</dd>
                <dt className="text-ink-muted">Pages with one followed link in</dt>
                <dd className="text-end tabular-nums">{s.inbound.pagesWithOneFollowedInbound === null ? <span className="text-ink-muted">Needs complete coverage</span> : formatNumber(s.inbound.pagesWithOneFollowedInbound)}</dd>
              </dl>
              <p className="border-t border-line px-5 py-3 text-[0.8125rem]">
                <TextLink href={pagesHref("sort=inbound")}>Pages with the fewest links in</TextLink>
              </p>
            </Card>
          </div>
          <Card>
            <CardHeader title="Sections" description={`The first part of each page's address. ${formatNumber(s.sectionsTotal)} sections; the largest are shown.`} />
            <div className="overflow-x-auto border-t border-line">
              <table className="w-full text-[0.8125rem]">
                <thead className="bg-sunken text-ink-soft">
                  <tr>
                    <th scope="col" className="h-9 px-2.5 ps-5 text-start font-medium">Section</th>
                    <th scope="col" className="px-2.5 text-end font-medium">Pages</th>
                    <th scope="col" className="px-2.5 text-end font-medium">Average depth</th>
                    <th scope="col" className="px-2.5 text-end font-medium">Deepest</th>
                    <th scope="col" className="px-2.5 pe-5 text-end font-medium">Followed links in</th>
                  </tr>
                </thead>
                <tbody>
                  {s.sections.map((section) => (
                    <tr key={section.section} className="border-t border-line">
                      <th scope="row" className="px-2.5 py-2 ps-5 text-start font-medium">
                        <TextLink href={pagesHref(`section=${encodeURIComponent(section.section)}`)}>{section.section}</TextLink>
                      </th>
                      <td className="px-2.5 py-2 text-end tabular-nums">{formatNumber(section.pages)}</td>
                      <td className="px-2.5 py-2 text-end tabular-nums">{section.averageDepth === null ? <span className="text-ink-muted">Unknown</span> : section.averageDepth.toFixed(1)}</td>
                      <td className="px-2.5 py-2 text-end tabular-nums">{section.maxDepth === null ? <span className="text-ink-muted">Unknown</span> : section.maxDepth}</td>
                      <td className="px-2.5 py-2 pe-5 text-end tabular-nums">{formatNumber(section.inboundFollowed)}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </Card>
        </>
      )}
    </ZqView>
  );
}

/** A bar table: one row per depth, the count printed, so the table is the chart's own text view. */
function DepthBars({ summary }: { summary: StructureSummary }) {
  const rows: { label: string; pages: number; muted?: boolean }[] = summary.depth.buckets.map((b) => ({
    label: b.depth === 0 ? "0 (home)" : String(b.depth),
    pages: b.pages,
  }));
  if (summary.depth.notLinked) rows.push({ label: "Not linked", pages: summary.depth.notLinked, muted: true });
  if (summary.depth.unknown) rows.push({ label: "Unknown", pages: summary.depth.unknown, muted: true });
  const max = Math.max(1, ...rows.map((r) => r.pages));
  if (rows.length === 0) return <p className="border-t border-line px-5 py-6 text-ink-soft">No page has a known click depth.</p>;
  return (
    <table className="w-full text-[0.8125rem]">
      <caption className="sr-only">Pages by click depth</caption>
      <thead className="sr-only">
        <tr>
          <th scope="col">Clicks from the home page</th>
          <th scope="col">Pages</th>
        </tr>
      </thead>
      <tbody>
        {rows.map((row) => (
          <tr key={row.label}>
            <th scope="row" className="w-28 py-1.5 ps-5 pe-3 text-start font-normal whitespace-nowrap text-ink-soft">{row.label}</th>
            <td className="py-1.5 pe-5">
              <div className="flex items-center gap-3">
                <div className="h-4 flex-1">
                  <div
                    className={row.muted ? "h-4 rounded-e bg-line-strong" : "h-4 rounded-e bg-cobalt"}
                    style={{ width: `${Math.max(1, (row.pages / max) * 100)}%` }}
                  />
                </div>
                <span className="w-14 text-end tabular-nums text-ink">{formatNumber(row.pages)}</span>
              </div>
            </td>
          </tr>
        ))}
      </tbody>
    </table>
  );
}
