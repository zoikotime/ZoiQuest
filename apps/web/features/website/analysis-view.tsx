"use client";

import type { ReactNode } from "react";
import { BarListCard, type BarRow } from "@/components/charts/bar-list";
import { EmptyState } from "@/components/evidence/states";
import { Badge } from "@/components/ui/badge";
import { Card, CardHeader } from "@/components/ui/card";
import { formatNumber, formatPercent } from "@/lib/format";
import {
  ANALYSIS_STATE,
  FETCHED,
  INDEXABILITY,
  pathOf,
  type Analysis,
  type AnalysisData,
  type Distribution,
  type LinkItem,
  type Opportunity,
  type PageRef,
} from "@/lib/website";
import { crawlHref } from "./crawl-frame";
import { useZq } from "./hooks";
import { SeverityBadge, Stat, TextLink, ZqView } from "./ui";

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
            {a.state === "outdated" && <Note>{ANALYSIS_STATE.outdated}</Note>}
            {!a.data.certain && (
              <Note>
                The crawl did not read every page, so link and content figures cover the pages read only. Pages not read may change them.
              </Note>
            )}
            {children(a.data, a)}
          </>
        ) : (
          <EmptyState
            title={a.state === "pending" || a.state === "crawl_not_finished" ? "The analysis is not ready yet" : "No analysis for this crawl"}
            reason={ANALYSIS_STATE[a.state] ?? a.message ?? "Not available."}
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
const ms = (v: number | null) => (v === null ? "not known" : v >= 1000 ? `${(v / 1000).toFixed(1)} s` : `${formatNumber(v)} ms`);
const kb = (v: number | null) => (v === null ? "not known" : `${formatNumber(Math.round(v / 1000))} KB`);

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

// Overview

export function AnalysisOverview({ crawlId }: { crawlId: string }) {
  return (
    <WithAnalysis crawlId={crawlId}>
      {(data) => {
        const o = data.overview;
        const indexable = o.indexability.states.find((s) => s.state === "indexable")?.addresses ?? 0;
        const depthRows: BarRow[] = o.depth.buckets.map((b) => ({ label: b.depth === 0 ? "0 (home page)" : `${b.depth} click${b.depth === 1 ? "" : "s"}`, value: b.pages }));
        if (o.depth.unknown) depthRows.push({ label: "Unknown", value: o.depth.unknown });
        if (o.depth.notLinked) depthRows.push({ label: "Not linked", value: o.depth.notLinked });
        const states = o.indexability.states.filter((s) => s.addresses > 0 || s.state === "indexable");
        return (
          <>
            <div className="grid gap-3 sm:grid-cols-3 xl:grid-cols-6">
              <Stat label="Addresses found" value={o.addresses} hint="Links, sitemaps and redirects" />
              <Stat label="Pages read" value={o.fetched.pagesRead} hint={`${formatNumber(o.fetched.notFetched)} not fetched (limits)`} />
              <Stat label="Indexable pages" value={o.indexability.known ? indexable : null} hint={`Of ${formatNumber(o.indexability.known)} addresses with a known state`} />
              <Stat label="Median response" value={o.responseTime.median === null ? null : ms(o.responseTime.median)} hint="HTML download, not page load" />
              <Stat
                label="Pages on https"
                value={o.fetched.pagesRead ? `${formatNumber(o.https.pagesHttps)} of ${formatNumber(o.fetched.pagesRead)}` : null}
                hint={
                  o.https.pagesWithInsecureResources === null
                    ? o.https.pagesHttps === 0
                      ? "No page read over https"
                      : "Insecure resources not recorded"
                    : o.https.pagesWithInsecureResources
                      ? `${formatNumber(o.https.pagesWithInsecureResources)} load insecure resources`
                      : "No insecure resources found"
                }
              />
              <Stat
                label="Structured data"
                value={o.structuredData.pagesWithJsonLd === null ? null : `${formatNumber(o.structuredData.pagesWithJsonLd)} pages`}
                hint="With JSON-LD"
              />
            </div>
            <div className="grid gap-5 xl:grid-cols-2">
              <BarListCard
                title="HTTP answers"
                description={`What the site answered for ${formatNumber(o.status.answered)} addresses.`}
                rows={o.status.classes.map((c) => ({ label: c.class, value: c.addresses }))}
                unit="addresses"
                footer={o.status.codes.length ? o.status.codes.map((c) => `${c.status}: ${formatNumber(c.addresses)}`).join(" · ") : undefined}
                empty={o.status.answered ? null : "No address was answered."}
              />
              <BarListCard
                title="Indexability"
                description="Whether search engines may index each address, from what the crawl saw."
                rows={states.map((s) => ({ label: INDEXABILITY[s.state] ?? s.state, value: s.addresses }))}
                unit="addresses"
                footer="Addresses the crawl did not fetch are not counted: their state is not known."
                empty={o.indexability.known ? null : "No address has a known state."}
              />
              <BarListCard
                title="Click depth"
                description="Fewest followed links from the home page. On a partial crawl a depth is at most this."
                rows={depthRows}
                unit="pages"
                empty={depthRows.length ? null : "No depth could be worked out."}
              />
              <BarListCard
                title="Fetch outcome"
                description="What happened to every address the crawl found."
                rows={Object.entries(o.fetched)
                  .filter(([, v]) => v > 0)
                  .map(([k, v]) => ({ label: FETCHED[k] ?? k, value: v }))}
                unit="addresses"
              />
              <BarListCard
                title="Response time"
                description={`Median ${ms(o.responseTime.median)}, 90th percentile ${ms(o.responseTime.p90)}, slowest ${ms(o.responseTime.max)}.`}
                rows={buckets(o.responseTime)}
                unit="pages"
                footer={o.responseTime.basis}
                empty={o.responseTime.count ? null : "No response time was recorded."}
              />
              <BarListCard
                title="Main text length"
                description={`Median ${o.mainTextWords.median === null ? "not known" : `${formatNumber(o.mainTextWords.median)} words`}.`}
                rows={buckets(o.mainTextWords)}
                unit="pages"
                footer={o.mainTextWords.basis}
                empty={o.mainTextWords.count ? null : "No page's main text could be read."}
              />
            </div>
            <div className="grid gap-5 xl:grid-cols-3">
              <BarListCard
                title="HTML size"
                description={`Median ${kb(o.htmlSize.median)}, largest ${kb(o.htmlSize.max)}.`}
                rows={buckets(o.htmlSize)}
                unit="pages"
                empty={o.htmlSize.count ? null : "No page size was recorded."}
              />
              <Card>
                <CardHeader title="Structured data types" description={o.structuredData.basis} />
                {o.structuredData.types.length === 0 ? (
                  <p className="border-t border-line px-5 py-5 text-[0.8125rem] text-ink-soft">
                    {o.structuredData.pagesRead ? "No JSON-LD types were found on the pages read." : "No page was read."}
                  </p>
                ) : (
                  <ul className="divide-y divide-line border-t border-line text-[0.8125rem]">
                    {o.structuredData.types.map((t) => (
                      <li key={t.type} className="flex justify-between gap-3 px-5 py-2">
                        <span className="font-mono text-xs">{t.type}</span>
                        <span className="tabular-nums text-ink-soft">{formatNumber(t.pages)} pages</span>
                      </li>
                    ))}
                  </ul>
                )}
              </Card>
              <CollectionCard rendering={o.rendering} verification={o.verification} />
            </div>
          </>
        );
      }}
    </WithAnalysis>
  );
}

function num(value: unknown): number | null {
  return typeof value === "number" ? value : null;
}

/** What the browser rendering and the external link and image checks did. */
function CollectionCard({ rendering, verification }: { rendering: Record<string, unknown> | null; verification: Record<string, unknown> | null }) {
  const counts = (v: unknown) =>
    v && typeof v === "object"
      ? Object.entries(v as Record<string, number>)
          .map(([k, n]) => `${formatNumber(n)} ${k.replace(/_/g, " ")}`)
          .join(", ")
      : "none";
  return (
    <Card>
      <CardHeader title="Rendering and link checks" description="JavaScript rendering where pages need it, then external links and images checked once." />
      <dl className="space-y-2 border-t border-line px-5 py-4 text-[0.8125rem]">
        <div>
          <dt className="text-ink-muted">JavaScript rendering</dt>
          <dd className="text-ink">
            {rendering
              ? `${formatNumber(num(rendering.pagesRendered) ?? 0)} pages rendered in ${String(rendering.browser ?? "a browser")}; ${formatNumber(num(rendering.needingJavaScript) ?? 0)} need JavaScript for their content${rendering.siteNeedsJavaScript ? ", and the site as a whole does" : ""}.`
              : "Not recorded for this crawl."}
          </dd>
        </div>
        <div>
          <dt className="text-ink-muted">External links</dt>
          <dd className="text-ink">{verification ? counts(verification.externalLink) : "Not checked for this crawl."}</dd>
        </div>
        <div>
          <dt className="text-ink-muted">Images</dt>
          <dd className="text-ink">{verification ? counts(verification.image) : "Not checked for this crawl."}</dd>
        </div>
        {verification && verification.status !== "completed" && (
          <p className="text-amber-deep">The checks did not complete: {String(verification.problem ?? verification.status)}.</p>
        )}
      </dl>
    </Card>
  );
}

// Content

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
            {c.fewPages && <Note>Only {formatNumber(c.englishPages)} English page(s) were read. Topics are weighed across pages, so they are rough on so few.</Note>}
            <div className="grid gap-5 xl:grid-cols-2">
              <BarListCard
                title="Main topics"
                description="The site's strongest terms, and how many pages use them."
                rows={c.topics.slice(0, 15).map((t) => ({ label: t.term, value: t.pages }))}
                unit="pages"
                total={c.englishPages}
                footer={c.basis}
              />
              <div className="grid gap-5">
                <BarListCard
                  title="Readability"
                  description={`Median Flesch reading ease ${c.readability.median === null ? "not known" : formatNumber(c.readability.median)} (higher is easier).`}
                  rows={buckets(c.readability)}
                  unit="pages"
                  footer={c.readability.basis}
                  empty={c.readability.count ? null : "No English page has 100 words of running text or more."}
                />
                <Card>
                  <CardHeader title="Languages" description="Declared on the pages read." />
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
                description={`Pairs whose main text shares its strongest terms, among ${formatNumber(c.relatedNotLinked.comparedPages)} pages with enough text. ${formatNumber(c.relatedNotLinked.total)} pairs found.`}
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
                <CardHeader title="Topics without a page of their own" description="Among the ten strongest main-text terms of several pages (at most half the site), but in no page's title or first heading." />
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
                <CardHeader title="Titles that miss the page's main topic" description={`${formatNumber(c.titleMisses.total)} pages whose main heading and text name a topic that their title does not: none of the page's five strongest terms is in its title.`} />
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
          <td className="px-3 py-2 tabular-nums">{item.score === null ? "Not known" : formatNumber(item.score)}</td>
          <td className="px-3 py-2 tabular-nums">{formatNumber(item.inbound)}</td>
          <td className="px-3 py-2 tabular-nums">
            {item.depth === null ? (item.depthStatus === "not_linked" ? "Not linked" : "Unknown") : item.depthStatus === "at_most" ? `At most ${item.depth}` : item.depth}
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
                <CardHeader title="Most important pages" description={`By link importance over ${formatNumber(l.linksBetweenPages)} followed links between ${formatNumber(l.pages)} pages read. ${l.basis}`} />
                {l.important.length ? <LinkTable siteId={siteId} crawlId={crawlId} items={l.important} /> : <p className="border-t border-line px-5 py-5 text-ink-soft">No page was read.</p>}
              </Card>
              <BarListCard
                title="Inbound internal links per page"
                description="Distinct pages that link to each page with a followed link, home page left out."
                rows={l.inboundDistribution.map((b) => ({ label: b.label, value: b.pages }))}
                unit="pages"
                footer={l.certain ? undefined : "Counted among the pages read: pages not read may also link to them."}
              />
            </div>
            <div className="grid gap-5 xl:grid-cols-2">
              <Card>
                <CardHeader title="Weakly linked pages" description={`${formatNumber(l.weak.total)} indexable pages with one followed internal link or none, home page left out.`} />
                {l.weak.items.length ? (
                  <LinkTable siteId={siteId} crawlId={crawlId} items={l.weak.items} />
                ) : (
                  <p className="border-t border-line px-5 py-5 text-[0.8125rem] text-ink-soft">None: every indexable page read has at least two followed internal links.</p>
                )}
              </Card>
              <Card>
                <CardHeader title="Pages that link out most" description="Internal links on each page: navigation hubs and index pages." />
                {l.hubs.length ? (
                  <Table head={["Page", "Internal links out", "Link score"]}>
                    {l.hubs.map((item) => (
                      <tr key={item.url ?? item.pageId} className="border-t border-line">
                        <td className="px-5 py-2"><PageLinkText siteId={siteId} crawlId={crawlId} page={item} /></td>
                        <td className="px-3 py-2 tabular-nums">{formatNumber(item.outbound)}</td>
                        <td className="px-3 py-2 tabular-nums">{item.score === null ? "Not known" : formatNumber(item.score)}</td>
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
          <CardHeader
            title="Opportunities from the analysis"
            description="From the links and text of the pages read, not from the technical rules: a separate kind of evidence, shown apart from the findings."
          />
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
