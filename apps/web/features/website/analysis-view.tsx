"use client";

import type { ReactNode } from "react";
import { BarListCard, type BarRow } from "@/components/charts/bar-list";
import { EmptyState } from "@/components/evidence/states";
import { Badge } from "@/components/ui/badge";
import { Card, CardHeader } from "@/components/ui/card";
import { formatCount, formatNumber, formatPercent } from "@/lib/format";
import {
  ANALYSIS_STATE,
  depthText,
  pathOf,
  topTopics,
  type Analysis,
  type AnalysisData,
  type Distribution,
  type LinkItem,
  type Opportunity,
  type PageRef,
} from "@/lib/website";
import { crawlHref } from "./crawl-frame";
import { useZq } from "./hooks";
import { SeverityBadge, TextLink, ZqView } from "./ui";

/** The crawl's analysis, re-read every few seconds until it is ready, and until it is final. */
export function useAnalysis(crawlId: string) {
  return useZq<Analysis>(`/crawls/${crawlId}/analysis`, (a) => ["pending", "crawl_not_finished", "preliminary"].includes(a.state));
}

/** Shows the analysis once it exists, else why there is none yet; never sample figures. */
export function WithAnalysis({ crawlId, children }: { crawlId: string; children: (data: AnalysisData, analysis: Analysis) => ReactNode }) {
  const analysis = useAnalysis(crawlId);
  return (
    <ZqView query={analysis} label="the analysis">
      {(a) =>
        a.data ? (
          <>
            {a.state === "outdated" && <Note>This analysis is from an earlier version and is being updated.</Note>}
            {children(a.data, a)}
          </>
        ) : (
          <EmptyState
            title={a.state === "pending" || a.state === "crawl_not_finished" ? "Your analysis will appear here" : "No analysis for this crawl"}
            reason={a.state === "pending" || a.state === "crawl_not_finished" ? "It fills in as the crawl reads pages." : (ANALYSIS_STATE[a.state] ?? a.message ?? "Not available.")}
          />
        )
      }
    </ZqView>
  );
}

export function Note({ children }: { children: ReactNode }) {
  return <p className="rounded-md bg-amber-wash px-3 py-2 text-[0.8125rem] text-amber-deep">{children}</p>;
}

const buckets = (d: Distribution): BarRow[] => d.buckets.map((b) => ({ label: b.label, value: b.pages }));

function PageLinkText({ siteId, crawlId, page }: { siteId: string; crawlId: string; page: PageRef }) {
  if (!page.url) return <span className="text-ink-muted">Not known</span>;
  return page.pageId !== null ? (
    <TextLink href={crawlHref(siteId, crawlId, `/pages/${page.pageId}`)} inline>
      {pathOf(page.url)}
    </TextLink>
  ) : (
    <span className="wrap-anywhere">{pathOf(page.url)}</span>
  );
}

export function ContentIntelligence({ siteId, crawlId }: { siteId: string; crawlId: string }) {
  return (
    <WithAnalysis crawlId={crawlId}>
      {(data) => {
        const c = data.content;
        if (!c.evaluated) {
          return (
            <EmptyState
              title="Content was not evaluated"
              reason={
                c.notEvaluatedReason === "no_english_text"
                  ? `Topic analysis reads English text only. The pages read are in: ${c.languages.map((l) => l.language).join(", ") || "languages not declared"}.`
                  : "No page's main text could be read, so there is nothing to analyse."
              }
            />
          );
        }
        return (
          <>
            {c.fewPages && <Note>Topics are rough: only {formatNumber(c.englishPages)} English {c.englishPages === 1 ? "page was" : "pages were"} read.</Note>}
            <div className="grid gap-5 xl:grid-cols-2">
              <BarListCard
                title="Main topics"
                description="The terms the site's text is most about, and how many pages use them."
                rows={topTopics(c.topics, 15).map((t) => ({ label: t.term, value: t.pages }))}
                unit="pages"
                total={c.englishPages}
              />
              <div className="grid gap-5">
                <BarListCard
                  title="Readability"
                  description={c.readability.median === null ? "How easy the text is to read." : `Median reading ease ${formatNumber(c.readability.median)} out of 100 (higher is easier).`}
                  rows={buckets(c.readability)}
                  unit="pages"
                  empty={c.readability.count ? null : "No English page has 100 words of running text or more."}
                />
                <Card>
                  <CardHeader title="Languages" description="As declared by the pages." />
                  <p className="border-t border-line px-5 py-3 text-[0.8125rem] text-ink-soft">
                    {c.languages.map((l) => `${l.language}: ${formatNumber(l.pages)}`).join(" · ") || "None declared"}
                    {c.otherLanguagePages > 0 && ` · ${formatNumber(c.otherLanguagePages)} non-English pages not evaluated`}
                  </p>
                </Card>
              </div>
            </div>
            <Card>
              <CardHeader
                title="Related pages that do not link to each other"
                description="Pages about the same topic that could link to each other."
              />
              {c.relatedNotLinked.items.length === 0 ? (
                <p className="border-t border-line px-5 py-5 text-[0.8125rem] text-ink-soft">No such pair: related pages already link to each other, or there is too little text to compare.</p>
              ) : (
                <Table head={["Page", "Related page", "Similarity", "Shared terms"]}>
                  {c.relatedNotLinked.items.map((pair, i) => (
                    <tr key={i} className="border-t border-line align-top">
                      <td className="px-5 py-2"><PageLinkText siteId={siteId} crawlId={crawlId} page={pair.pages[0]} /></td>
                      <td className="px-3 py-2"><PageLinkText siteId={siteId} crawlId={crawlId} page={pair.pages[1]} /></td>
                      <td className="px-3 py-2 tabular-nums">{formatPercent(pair.similarity, 0)}</td>
                      <td className="px-3 py-2 text-ink-soft">{pair.sharedTerms.join(", ")}</td>
                    </tr>
                  ))}
                </Table>
              )}
            </Card>
            <div className="grid gap-5 xl:grid-cols-2">
              <Card>
                <CardHeader title="Topics without a page of their own" description="Topics several pages talk about, but no page is titled for." />
                {!c.topicsWithoutPageEvaluated ? (
                  <p className="border-t border-line px-5 py-5 text-[0.8125rem] text-ink-soft">
                    Not evaluated:{" "}
                    {c.topicsWithoutPageReason === "titles_not_descriptive"
                      ? "most pages share their title with other pages, so titles do not say what each page is about."
                      : "fewer than 10 English pages were read, too few for site-wide term statistics."}
                  </p>
                ) : c.topicsWithoutPage.length === 0 ? (
                  <p className="border-t border-line px-5 py-5 text-[0.8125rem] text-ink-soft">None: every strong recurring term is named by some page&rsquo;s title or first heading.</p>
                ) : (
                  <Table head={["Topic", "Pages", "For example"]}>
                    {c.topicsWithoutPage.map((t) => (
                      <tr key={t.term} className="border-t border-line align-top">
                        <td className="px-5 py-2 font-medium">{t.term}</td>
                        <td className="px-3 py-2 tabular-nums">{formatNumber(t.pages)}</td>
                        <td className="px-3 py-2">
                          {t.examples.map((e, i) => (
                            <span key={i} className="me-2 inline-block"><PageLinkText siteId={siteId} crawlId={crawlId} page={e} /></span>
                          ))}
                        </td>
                      </tr>
                    ))}
                  </Table>
                )}
              </Card>
              <Card>
                <CardHeader title="Titles that miss the page's main topic" description={`${formatCount(c.titleMisses.total, "pages")} whose title does not name what the page is mostly about.`} />
                {c.titleMisses.items.length === 0 ? (
                  <p className="border-t border-line px-5 py-5 text-[0.8125rem] text-ink-soft">None found.</p>
                ) : (
                  <Table head={["Page", "Title", "Main terms"]}>
                    {c.titleMisses.items.map((p, i) => (
                      <tr key={i} className="border-t border-line align-top">
                        <td className="px-5 py-2"><PageLinkText siteId={siteId} crawlId={crawlId} page={p} /></td>
                        <td className="px-3 py-2">{p.title}</td>
                        <td className="px-3 py-2 text-ink-soft">{p.mainTerms.join(", ")}</td>
                      </tr>
                    ))}
                  </Table>
                )}
              </Card>
            </div>
          </>
        );
      }}
    </WithAnalysis>
  );
}

function Table({ head, children }: { head: string[]; children: ReactNode }) {
  return (
    <div className="overflow-x-auto border-t border-line" role="region" aria-label={head.join(", ")} tabIndex={0}>
      <table className="w-full text-[0.8125rem]">
        <thead className="bg-sunken text-ink-soft">
          <tr>
            {head.map((h, i) => (
              <th key={h} scope="col" className={`h-9 px-3 text-start font-medium ${i === 0 ? "ps-5" : ""}`}>
                {h}
              </th>
            ))}
          </tr>
        </thead>
        <tbody>{children}</tbody>
      </table>
    </div>
  );
}

// Links

function LinkTable({ siteId, crawlId, items }: { siteId: string; crawlId: string; items: LinkItem[] }) {
  return (
    <Table head={["Page", "Link score", "Inbound links", "Click depth"]}>
      {items.map((item) => (
        <tr key={item.url ?? item.pageId} className="border-t border-line">
          <td className="px-5 py-2">
            <PageLinkText siteId={siteId} crawlId={crawlId} page={item} />
            {!item.indexable && <Badge tone="caution" className="ms-2">Noindex</Badge>}
          </td>
          <td className="px-3 py-2 tabular-nums">{item.score === null ? "—" : formatNumber(item.score)}</td>
          <td className="px-3 py-2 tabular-nums">{formatNumber(item.inbound)}</td>
          <td className="px-3 py-2 tabular-nums">
            {item.depth === null && item.depthStatus !== "not_linked" ? "—" : depthText({ clickDepth: item.depth, depthStatus: item.depthStatus })}
          </td>
        </tr>
      ))}
    </Table>
  );
}

export function LinkImportance({ siteId, crawlId }: { siteId: string; crawlId: string }) {
  return (
    <WithAnalysis crawlId={crawlId}>
      {(data) => {
        const l = data.links;
        return (
          <>
            <div className="grid gap-5 xl:grid-cols-2">
              <Card>
                <CardHeader title="Most important pages" description="Pages with the most link value from the rest of the site." />
                {l.important.length ? <LinkTable siteId={siteId} crawlId={crawlId} items={l.important} /> : <p className="border-t border-line px-5 py-5 text-ink-soft">No page was read.</p>}
              </Card>
              <BarListCard
                title="Inbound internal links per page"
                description="Distinct pages that link to each page with a followed link, home page left out."
                rows={l.inboundDistribution.map((b) => ({ label: b.label, value: b.pages }))}
                unit="pages"
                footer={l.certain ? undefined : "Counted among the pages read."}
              />
            </div>
            <div className="grid gap-5 xl:grid-cols-2">
              <Card>
                <CardHeader title="Weakly linked pages" description={`${formatNumber(l.weak.total)} indexable pages with one internal link or none pointing to them.`} />
                {l.weak.items.length ? (
                  <LinkTable siteId={siteId} crawlId={crawlId} items={l.weak.items} />
                ) : (
                  <p className="border-t border-line px-5 py-5 text-[0.8125rem] text-ink-soft">None: every indexable page read has at least two followed internal links.</p>
                )}
              </Card>
              <Card>
                <CardHeader title="Pages that link out most" description="Navigation hubs and index pages." />
                {l.hubs.length ? (
                  <Table head={["Page", "Internal links out", "Link score"]}>
                    {l.hubs.map((item) => (
                      <tr key={item.url ?? item.pageId} className="border-t border-line">
                        <td className="px-5 py-2"><PageLinkText siteId={siteId} crawlId={crawlId} page={item} /></td>
                        <td className="px-3 py-2 tabular-nums">{formatNumber(item.outbound)}</td>
                        <td className="px-3 py-2 tabular-nums">{item.score === null ? "—" : formatNumber(item.score)}</td>
                      </tr>
                    ))}
                  </Table>
                ) : (
                  <p className="border-t border-line px-5 py-5 text-[0.8125rem] text-ink-soft">No page links to another page of the site.</p>
                )}
              </Card>
            </div>
          </>
        );
      }}
    </WithAnalysis>
  );
}

// Opportunities

export function Opportunities({ siteId, crawlId }: { siteId: string; crawlId: string }) {
  return (
    <WithAnalysis crawlId={crawlId}>
      {(data) => (
        <Card>
          <CardHeader title="Content and linking opportunities" description="Found from the site's text and links, so kept apart from the technical issues above." />
          {data.opportunities.length === 0 ? (
            <p className="border-t border-line px-5 py-5 text-[0.8125rem] text-ink-soft">The analysis found no linking or content opportunity among the pages read.</p>
          ) : (
            <ul className="divide-y divide-line border-t border-line">
              {data.opportunities.map((o) => (
                <OpportunityItem key={o.id} opportunity={o} siteId={siteId} crawlId={crawlId} />
              ))}
            </ul>
          )}
        </Card>
      )}
    </WithAnalysis>
  );
}

function OpportunityItem({ opportunity: o, siteId, crawlId }: { opportunity: Opportunity; siteId: string; crawlId: string }) {
  return (
    <li className="px-5 py-4 text-[0.8125rem]">
      <div className="flex flex-wrap items-center gap-2">
        <SeverityBadge severity={o.priority} />
        <span className="font-semibold text-ink">{o.title}</span>
        <span className="text-ink-muted">{formatNumber(o.affected)} affected</span>
      </div>
      <dl className="mt-2 grid gap-1.5 text-ink-soft sm:grid-cols-[7rem_1fr]">
        <dt className="text-ink-muted">Why it matters</dt>
        <dd>{o.why}</dd>
        <dt className="text-ink-muted">What to change</dt>
        <dd>{o.what}</dd>
        <dt className="text-ink-muted">How</dt>
        <dd>{o.how}</dd>
        <dt className="text-ink-muted">Evidence</dt>
        <dd>{o.evidence}</dd>
      </dl>
      <details className="mt-2">
        <summary className="text-cobalt-deep">Show the pages ({formatNumber(o.items.length)})</summary>
        <ul className="mt-2 space-y-1">
          {o.items.map((item, i) => (
            <li key={i}>
              <OpportunityRow item={item} siteId={siteId} crawlId={crawlId} />
            </li>
          ))}
        </ul>
      </details>
    </li>
  );
}

function OpportunityRow({ item, siteId, crawlId }: { item: Record<string, unknown>; siteId: string; crawlId: string }) {
  if (Array.isArray(item.pages)) {
    const [a, b] = item.pages as PageRef[];
    return (
      <span>
        <PageLinkText siteId={siteId} crawlId={crawlId} page={a} /> and <PageLinkText siteId={siteId} crawlId={crawlId} page={b} />
        <span className="text-ink-muted"> · share {(item.sharedTerms as string[]).join(", ")}</span>
      </span>
    );
  }
  if (typeof item.term === "string") {
    return (
      <span>
        <span className="font-medium">{item.term}</span>
        <span className="text-ink-muted"> · on {formatNumber(Number(item.pages))} pages</span>
      </span>
    );
  }
  return (
    <span>
      <PageLinkText siteId={siteId} crawlId={crawlId} page={item as unknown as PageRef} />
      {Array.isArray(item.mainTerms) && <span className="text-ink-muted"> · main terms {(item.mainTerms as string[]).join(", ")}</span>}
      {typeof item.inbound === "number" && <span className="text-ink-muted"> · {formatNumber(item.inbound)} inbound link(s)</span>}
    </span>
  );
}
