"use client";

import { Card, CardHeader } from "@/components/ui/card";
import { formatCount, formatNumber } from "@/lib/format";
import { clicksText, depthIsExact, depthNote, type StructureSummary } from "@/lib/website";
import { LinkImportance } from "./analysis-view";
import { CHECKS_MISSING, CrawlFrame, crawlHref } from "./crawl-frame";
import { useZq } from "./hooks";
import { Dash, Stat, TextLink, ZqView } from "./ui";

const COUNTED_PER_PAGE = "Each address counted once per page";

export function StructureView({ siteId, crawlId }: { siteId: string; crawlId: string }) {
  return (
    <CrawlFrame
      siteId={siteId}
      crawlId={crawlId}
      title="Internal links"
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
          <div className="grid gap-3 sm:grid-cols-2 xl:grid-cols-4">
            <Stat label="Pages read" value={s.pagesRead} />
            <Stat
              label="Deepest page"
              value={s.depth.max === null ? null : `${depthIsExact(s.depth.max, s.certain, s.depth.exactUpTo) ? "" : "At most "}${clicksText(s.depth.max)}`}
            />
            {s.depth.deeperThanLimit !== null && <Stat label={`Deeper than ${s.depth.limit} clicks`} value={s.depth.deeperThanLimit} />}
            {s.depth.notLinked !== null && <Stat label="Not linked from the home page" value={s.depth.notLinked} />}
            <Stat label="Internal links" value={s.links.internalFollowed} hint={s.links.internalNofollow ? `${COUNTED_PER_PAGE}, plus ${formatNumber(s.links.internalNofollow)} nofollow` : COUNTED_PER_PAGE} />
            <Stat label="External links" value={s.links.external} hint={COUNTED_PER_PAGE} />
          </div>
          {!s.certain && (
            <p className="text-xs text-ink-muted">
              {[depthNote(s.certain, s.depth.exactUpTo, s.depth.max), "The crawl did not read every page, so figures that need the whole site are left out."]
                .filter(Boolean)
                .join(" ")}
            </p>
          )}
          <Card>
            <CardHeader title="Pages by click depth" description="Clicks from the home page. A redirect is not a click.">
              <TextLink href={pagesHref("sort=depth")}>Deepest pages</TextLink>
              <TextLink href={pagesHref("sort=inbound")}>Fewest links in</TextLink>
            </CardHeader>
            <DepthBars summary={s} />
          </Card>
          <Card>
            <CardHeader title="Sections" description={`Grouped by the first part of each page's address: ${formatCount(s.sectionsTotal, "sections")}, the largest shown.`} />
            <div className="overflow-x-auto border-t border-line">
              <table className="w-full text-[0.8125rem]">
                <thead className="bg-sunken text-ink-soft">
                  <tr>
                    <th scope="col" className="h-9 px-2.5 ps-5 text-start font-medium">Section</th>
                    <th scope="col" className="px-2.5 text-end font-medium">Pages</th>
                    <th scope="col" className="px-2.5 text-end font-medium">Average depth</th>
                    <th scope="col" className="px-2.5 text-end font-medium">Deepest</th>
                    <th scope="col" className="px-2.5 pe-5 text-end font-medium">Links in</th>
                  </tr>
                </thead>
                <tbody>
                  {s.sections.map((section) => (
                    <tr key={section.section} className="border-t border-line">
                      <th scope="row" className="px-2.5 py-2 ps-5 text-start font-medium">
                        <TextLink href={pagesHref(`section=${encodeURIComponent(section.section)}`)}>{section.section}</TextLink>
                      </th>
                      <td className="px-2.5 py-2 text-end tabular-nums">{formatNumber(section.pages)}</td>
                      <td className="px-2.5 py-2 text-end tabular-nums">{section.averageDepth === null ? <Dash /> : section.averageDepth.toFixed(1)}</td>
                      <td className="px-2.5 py-2 text-end tabular-nums">{section.maxDepth === null ? <Dash /> : section.maxDepth}</td>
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
    label: b.depth === 0 ? "Home page" : clicksText(b.depth),
    pages: b.pages,
  }));
  if (summary.depth.notLinked) rows.push({ label: "Not linked", pages: summary.depth.notLinked, muted: true });
  if (summary.depth.unknown) rows.push({ label: "Depth not known", pages: summary.depth.unknown, muted: true });
  const max = Math.max(1, ...rows.map((r) => r.pages));
  if (rows.length === 0) return <p className="border-t border-line px-5 py-6 text-ink-soft">No page has a known click depth.</p>;
  return (
    <table className="mb-3 w-full text-[0.8125rem]">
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
