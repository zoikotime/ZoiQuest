"use client";

import { ChevronRight, Search } from "lucide-react";
import Link from "next/link";
import { useSearchParams } from "next/navigation";
import { useState, type ReactNode } from "react";
import { Badge } from "@/components/ui/badge";
import { Card, CardHeader } from "@/components/ui/card";
import { Select } from "@/components/ui/select";
import { formatDateTime, formatNumber } from "@/lib/format";
import { cn } from "@/lib/utils";
import {
  depthText,
  pathOf,
  query,
  words,
  type InboundLink,
  type PageDetail,
  type PageFindings,
  type PageImage,
  type PageLink,
  type Paged,
  type StructurePage,
  type StructureSummary,
} from "@/lib/website";
import { CHECKS_MISSING, CrawlFrame, crawlHref } from "./crawl-frame";
import { useZq } from "./hooks";
import { CursorPager, Dash, SeverityBadge, TextLink, ZqView, inputClass, useCursor } from "./ui";

const ALL = "all";
const SORTS = [
  { value: "url", label: "Address" },
  { value: "depth", label: "Deepest first" },
  { value: "inbound", label: "Fewest links in" },
  { value: "outbound", label: "Most links out" },
];
const DEPTH_STATUS = [
  { value: ALL, label: "All" },
  { value: "exact", label: "Exact" },
  { value: "at_most", label: "At most" },
  { value: "not_linked", label: "Not linked" },
  { value: "unknown", label: "Not known" },
];

export function PagesView({ siteId, crawlId }: { siteId: string; crawlId: string }) {
  return (
    <CrawlFrame siteId={siteId} crawlId={crawlId} title="Pages">
      {() => <Inventory siteId={siteId} crawlId={crawlId} />}
    </CrawlFrame>
  );
}

function Inventory({ siteId, crawlId }: { siteId: string; crawlId: string }) {
  const params = useSearchParams();
  const [text, setText] = useState(params.get("url") ?? "");
  const [urlContains, setUrlContains] = useState(params.get("url") ?? "");
  const [sort, setSort] = useState(params.get("sort") ?? "url");
  const [depthStatus, setDepthStatus] = useState(ALL);
  const [section, setSection] = useState(params.get("section") ?? ALL);
  const pages = useCursor();
  const summary = useZq<StructureSummary>(`/crawls/${crawlId}/structure`);
  const list = useZq<Paged<StructurePage> & { certain: boolean }>(
    `/crawls/${crawlId}/structure/pages${query({
      urlContains: urlContains || null,
      sort,
      depthStatus: depthStatus === ALL ? null : depthStatus,
      section: section === ALL ? null : section,
      cursor: pages.cursor,
      limit: 50,
    })}`,
  );
  const sections = [{ value: ALL, label: "All" }, ...(summary.data?.sections ?? []).map((s) => ({ value: s.section, label: s.section }))];
  const filter = (apply: () => void) => {
    apply();
    pages.reset();
  };
  return (
    <Card>
      <CardHeader title="Pages read" description="Open a page to see its details, issues and links.">
        <Select label="Sort" value={sort} options={SORTS} onChange={(v) => filter(() => setSort(v))} className="h-8" />
        <Select label="Depth" value={depthStatus} options={DEPTH_STATUS} onChange={(v) => filter(() => setDepthStatus(v))} className="h-8" />
        {sections.length > 2 && <Select label="Section" value={section} options={sections} onChange={(v) => filter(() => setSection(v))} className="h-8" />}
        <form
          role="search"
          onSubmit={(event) => {
            event.preventDefault();
            filter(() => setUrlContains(text.trim()));
          }}
          className="relative"
        >
          <label className="sr-only" htmlFor="page-url">Address contains</label>
          <Search className="pointer-events-none absolute start-2.5 top-2 size-4 text-ink-muted" aria-hidden />
          <input id="page-url" type="search" value={text} onChange={(e) => setText(e.target.value)} placeholder="Address contains" className={cn(inputClass, "h-8 w-52 ps-8 text-[0.8125rem]")} />
        </form>
      </CardHeader>
      <ZqView query={list} label="the pages" missing={CHECKS_MISSING}>
        {(data) => {
          // A column with nothing to say is left out: without a sitemap, no page can be in one.
          const sitemap = data.items.some((p) => p.inSitemap !== null);
          return (
          <>
            {data.items.length === 0 ? (
              <p className="border-t border-line px-5 py-8 text-center text-ink-soft">No page matches these filters.</p>
            ) : (
              <div className="overflow-x-auto border-t border-line" role="region" aria-label="Pages" tabIndex={0}>
                <table className="w-full text-[0.8125rem]">
                  <thead className="bg-sunken text-ink-soft">
                    <tr>
                      <th scope="col" className="h-9 px-2.5 ps-5 text-start font-medium">Page</th>
                      <th scope="col" className="px-2.5 text-start font-medium">Status</th>
                      <th scope="col" className="px-2.5 text-start font-medium">Indexable</th>
                      <th scope="col" className="px-2.5 text-start font-medium">Click depth</th>
                      <th scope="col" className="px-2.5 text-end font-medium">Links in</th>
                      <th scope="col" className={cn("px-2.5 text-end font-medium", !sitemap && "pe-5")}>Links out</th>
                      {sitemap && <th scope="col" className="px-2.5 pe-5 text-start font-medium">In sitemap</th>}
                    </tr>
                  </thead>
                  <tbody>
                    {data.items.map((p) => (
                      <tr key={p.pageId} className="border-t border-line align-top hover:bg-sunken/60">
                        <th scope="row" className="max-w-xl px-2.5 py-2.5 ps-5 text-start font-medium">
                          <Link href={crawlHref(siteId, crawlId, `/pages/${p.pageId}`)} className="break-all text-cobalt-deep hover:underline">
                            {pathOf(p.url)}
                          </Link>
                          {p.title && <span className="block font-normal text-ink-soft">{p.title}</span>}
                        </th>
                        <td className="px-2.5 py-2.5 tabular-nums">{p.httpStatus ?? <Dash />}</td>
                        <td className="px-2.5 py-2.5">{p.indexable ? "Yes" : <Badge tone="caution">Noindex</Badge>}</td>
                        <td className="px-2.5 py-2.5 whitespace-nowrap">{p.isHome ? "Home page" : <DepthCell page={p} />}</td>
                        <td className="px-2.5 py-2.5 text-end tabular-nums">{formatNumber(p.inboundFollowed)}</td>
                        <td className={cn("px-2.5 py-2.5 text-end tabular-nums", !sitemap && "pe-5")}>{formatNumber(p.outboundInternal)}</td>
                        {sitemap && <td className="px-2.5 py-2.5 pe-5">{p.inSitemap === null ? <Dash /> : p.inSitemap ? "Yes" : "No"}</td>}
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
            {data.items.some((p) => p.depthStatus === "at_most") && (
              <p className="border-t border-line px-5 py-2 text-xs text-ink-muted">At most: some pages were not read, so the page may be closer to the home page than shown.</p>
            )}
            <CursorPager label="Pages" page={pages.page} nextCursor={data.nextCursor} onNext={pages.next} onPrevious={pages.previous} total={data.total} shown={data.items.length} />
          </>
          );
        }}
      </ZqView>
    </Card>
  );
}

export function PageView({ siteId, crawlId, pageId }: { siteId: string; crawlId: string; pageId: string }) {
  return (
    <CrawlFrame siteId={siteId} crawlId={crawlId} title="Page" detail>
      {() => <PageDetailCards siteId={siteId} crawlId={crawlId} pageId={pageId} />}
    </CrawlFrame>
  );
}

function PageDetailCards({ siteId, crawlId, pageId }: { siteId: string; crawlId: string; pageId: string }) {
  const id = encodeURIComponent(pageId);
  const page = useZq<PageDetail>(`/crawls/${crawlId}/pages/${id}`);
  const node = useZq<StructurePage>(`/crawls/${crawlId}/structure/pages/${id}`);
  return (
    <ZqView query={page} label="the page" missing={CHECKS_MISSING}>
      {(p) => (
        <>
          <div className="grid gap-5 xl:grid-cols-3">
            <Card className="xl:col-span-2">
              <CardHeader title={p.facts?.title ?? "No title"} description={p.url} />
              <dl className="grid gap-x-6 gap-y-2 px-5 pb-5 text-[0.8125rem] sm:grid-cols-[minmax(9rem,max-content)_1fr]">
                <Row label="HTTP status">{p.httpStatus ?? <Dash />}{p.notModified && " (not modified since the last crawl)"}</Row>
                <Row label="Read">
                  {formatDateTime(p.fetchedAt)} · {READ[p.extraction] ?? words(p.extraction)}
                </Row>
                {p.facts ? (
                  <>
                    <Row label="Description">{p.facts.description ?? <Missing>No meta description</Missing>}{p.facts.descriptionCount > 1 && ` (${p.facts.descriptionCount} found)`}</Row>
                    <Row label="Title tags">{formatNumber(p.facts.titleCount)}</Row>
                    <Row label="H1">{p.facts.h1.length ? p.facts.h1.join(" · ") : <Missing>No H1</Missing>}</Row>
                    <Row label="Canonical">{p.facts.canonical ?? <Missing>None</Missing>}</Row>
                    <Row label="Robots">{[p.facts.noindex && "noindex", p.facts.nofollow && "nofollow"].filter(Boolean).join(", ") || "Indexable, links followed"}</Row>
                    <Row label="Language">{p.facts.language ?? <Missing>Not declared</Missing>}</Row>
                    <Row label="Words">{p.facts.wordCount === null ? <Missing>Not counted</Missing> : formatNumber(p.facts.wordCount)}</Row>
                    <Row label="JavaScript">{p.facts.javascriptDependence ? words(p.facts.javascriptDependence) : <Missing>Not assessed</Missing>}</Row>
                  </>
                ) : (
                  <Row label="Metadata"><Missing>Not extracted: {words(p.extraction).toLowerCase()}</Missing></Row>
                )}
                <Row label="Links">{formatNumber(p.linksTotal)} found, {formatNumber(p.linksStored)} stored</Row>
                <Row label="Images">{formatNumber(p.imagesTotal)} found, {formatNumber(p.imagesStored)} stored</Row>
                {p.problems.length > 0 && <Row label="Problems">{p.problems.map(words).join("; ")}</Row>}
                {p.notes.length > 0 && <Row label="Notes">{p.notes.map(words).join("; ")}</Row>}
              </dl>
              <details className="group border-t border-line px-5 py-3 text-[0.8125rem] text-ink-muted">
                <summary className="inline-flex min-h-6 cursor-pointer items-center gap-1 hover:text-ink">
                  <ChevronRight className="size-3.5 transition-transform group-open:rotate-90" aria-hidden /> Technical details
                </summary>
                <p className="mt-1">
                  Page record {p.id}, read with version {p.extractorVersion} of the page reader.
                </p>
              </details>
            </Card>
            <Card>
              <CardHeader title="Place in the site" description="Each page that links here, and each address linked to, is counted once." />
              <div className="px-5 pb-5">
                <ZqView query={node} label="the page's structure" missing={CHECKS_MISSING}>
                  {(n) => (
                    <dl className="grid grid-cols-[1fr_auto] gap-y-2 text-[0.8125rem]">
                      <dt className="text-ink-muted">Click depth</dt>
                      <dd className="text-end">{depthText(n)}</dd>
                      <dt className="text-ink-muted">Followed links in</dt>
                      <dd className="text-end tabular-nums">{formatNumber(n.inboundFollowed)}</dd>
                      <dt className="text-ink-muted">Nofollow links in</dt>
                      <dd className="text-end tabular-nums">{formatNumber(n.inboundNofollow)}</dd>
                      <dt className="text-ink-muted">Internal links out</dt>
                      <dd className="text-end tabular-nums">{formatNumber(n.outboundInternal)}</dd>
                      <dt className="text-ink-muted">External links out</dt>
                      <dd className="text-end tabular-nums">{formatNumber(n.outboundExternal)}</dd>
                      <dt className="text-ink-muted">Section</dt>
                      <dd className="text-end">{n.section}</dd>
                      <dt className="text-ink-muted">In sitemap</dt>
                      <dd className="text-end">{n.inSitemap === null ? "No sitemap read" : n.inSitemap ? "Yes" : "No"}</dd>
                    </dl>
                  )}
                </ZqView>
              </div>
            </Card>
          </div>
          <PageFindingsCard siteId={siteId} crawlId={crawlId} pageId={id} />
          <div className="grid gap-5 xl:grid-cols-2">
            <InboundCard crawlId={crawlId} pageId={id} siteId={siteId} />
            <OutboundCard crawlId={crawlId} pageId={id} />
          </div>
          <ImagesCard crawlId={crawlId} pageId={id} />
        </>
      )}
    </ZqView>
  );
}

function PageFindingsCard({ siteId, crawlId, pageId }: { siteId: string; crawlId: string; pageId: string }) {
  const findings = useZq<PageFindings>(`/crawls/${crawlId}/pages/${pageId}/findings`);
  return (
    <Card>
      <CardHeader title="Findings for this page" description="Including findings about groups of pages this page belongs to." />
      <ZqView query={findings} label="the page's findings" missing={CHECKS_MISSING}>
        {(data) =>
          data.items.length === 0 ? (
            <p className="border-t border-line px-5 py-6 text-ink-soft">
              The checks reported nothing for this page. Rules that could not judge it are counted on the analysis page, not as passed.
            </p>
          ) : (
            <ul className="divide-y divide-line border-t border-line">
              {data.items.map((f) => (
                <li key={f.id} className="flex flex-wrap items-center justify-between gap-3 px-5 py-2.5 text-[0.8125rem]">
                  <TextLink href={crawlHref(siteId, crawlId, `/issues/${f.id}`)}>{f.title ?? words(f.ruleId.split(".").pop())}</TextLink>
                  <span className="flex gap-1.5">
                    <SeverityBadge severity={f.severity} />
                    {f.subject === "group" && <Badge>Group of pages</Badge>}
                  </span>
                </li>
              ))}
              {data.groupsListedOnly && (
                <li className="px-5 py-2.5 text-xs text-ink-muted">Groups larger than their stored sample may not be listed here.</li>
              )}
            </ul>
          )
        }
      </ZqView>
    </Card>
  );
}

function LinkTable<T>({ rows, columns, empty }: { rows: T[]; columns: [label: string, cell: (row: T) => ReactNode][]; empty: string }) {
  if (rows.length === 0) return <p className="border-t border-line px-5 py-6 text-ink-soft">{empty}</p>;
  return (
    <div className="overflow-x-auto border-t border-line">
      <table className="w-full text-[0.8125rem]">
        <thead className="bg-sunken text-ink-soft">
          <tr>
            {columns.map(([label]) => (
              <th key={label} scope="col" className="h-9 px-2.5 text-start font-medium first:ps-5 last:pe-5">{label}</th>
            ))}
          </tr>
        </thead>
        <tbody>
          {rows.map((row, i) => (
            <tr key={i} className="border-t border-line align-top">
              {columns.map(([label, cell]) => (
                <td key={label} className="max-w-md px-2.5 py-2 break-all first:ps-5 last:pe-5">{cell(row)}</td>
              ))}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

function InboundCard({ siteId, crawlId, pageId }: { siteId: string; crawlId: string; pageId: string }) {
  const pages = useCursor();
  const list = useZq<Paged<InboundLink>>(`/crawls/${crawlId}/structure/pages/${pageId}/inbound${query({ cursor: pages.cursor, limit: 25 })}`);
  return (
    <Card>
      <CardHeader title="Links to this page" description="From other pages of this crawl." />
      <ZqView query={list} label="the links to this page" missing={CHECKS_MISSING}>
        {(data) => (
          <>
            <LinkTable
              rows={data.items}
              empty="No other page of this crawl links here."
              columns={[
                ["From", (l) => (l.fromUrl ? <TextLink href={crawlHref(siteId, crawlId, `/pages/${l.fromPageId}`)}>{pathOf(l.fromUrl)}</TextLink> : "Not recorded")],
                ["Anchor text", (l) => l.text ?? <Missing>No text</Missing>],
                ["Followed", (l) => <span className="whitespace-nowrap">{l.nofollow ? "No (nofollow)" : "Yes"}</span>],
              ]}
            />
            <CursorPager label="Links to this page" page={pages.page} nextCursor={data.nextCursor} onNext={pages.next} onPrevious={pages.previous} total={data.total} shown={data.items.length} />
          </>
        )}
      </ZqView>
    </Card>
  );
}

const KIND = [
  { value: ALL, label: "All" },
  { value: "internal", label: "Internal" },
  { value: "external", label: "External" },
];

function OutboundCard({ crawlId, pageId }: { crawlId: string; pageId: string }) {
  const [kind, setKind] = useState(ALL);
  const pages = useCursor();
  const list = useZq<Paged<PageLink> & { linksTotal: number; linksStored: number }>(
    `/crawls/${crawlId}/pages/${pageId}/links${query({ kind: kind === ALL ? null : kind, cursor: pages.cursor, limit: 25 })}`,
  );
  return (
    <Card>
      <CardHeader title="Links on this page">
        <Select
          label="Kind"
          value={kind}
          options={KIND}
          onChange={(v) => {
            setKind(v);
            pages.reset();
          }}
          className="h-8"
        />
      </CardHeader>
      <ZqView query={list} label="the page's links">
        {(data) => (
          <>
            {data.linksStored < data.linksTotal && (
              <p className="border-t border-line px-5 py-2 text-xs text-ink-muted">
                {formatNumber(data.linksStored)} of {formatNumber(data.linksTotal)} links were stored; the rest were cut off.
              </p>
            )}
            <LinkTable
              rows={data.items}
              empty="No links of this kind."
              columns={[
                ["To", (l) => l.url],
                ["Anchor text", (l) => l.text ?? <Missing>No text</Missing>],
                ["Kind", (l) => <span className="whitespace-nowrap">{`${words(l.kind)}${l.nofollow ? ", nofollow" : ""}`}</span>],
              ]}
            />
            <CursorPager label="Links on this page" page={pages.page} nextCursor={data.nextCursor} onNext={pages.next} onPrevious={pages.previous} total={data.total} shown={data.items.length} />
          </>
        )}
      </ZqView>
    </Card>
  );
}

function ImagesCard({ crawlId, pageId }: { crawlId: string; pageId: string }) {
  const [missingAlt, setMissingAlt] = useState(false);
  const pages = useCursor();
  const list = useZq<Paged<PageImage>>(`/crawls/${crawlId}/pages/${pageId}/images${query({ missingAlt: missingAlt || null, cursor: pages.cursor, limit: 25 })}`);
  return (
    <Card>
      <CardHeader title="Images">
        <label className="flex items-center gap-2 text-[0.8125rem] text-ink-soft">
          <input
            type="checkbox"
            checked={missingAlt}
            onChange={(e) => {
              setMissingAlt(e.target.checked);
              pages.reset();
            }}
          />
          Missing alt text only
        </label>
      </CardHeader>
      <ZqView query={list} label="the page's images">
        {(data) => (
          <>
            <LinkTable
              rows={data.items}
              empty={missingAlt ? "Every stored image has an alt attribute." : "No images were stored for this page."}
              columns={[
                ["Source", (i) => i.src ?? <Missing>None</Missing>],
                ["Alt text", (i) => (i.alt === null ? <Badge tone="caution">Missing</Badge> : i.alt === "" ? "Empty (decorative)" : i.alt)],
                ["Size set", (i) => (i.hasSize ? "Yes" : "No")],
              ]}
            />
            <CursorPager label="Images" page={pages.page} nextCursor={data.nextCursor} onNext={pages.next} onPrevious={pages.previous} total={data.total} shown={data.items.length} />
          </>
        )}
      </ZqView>
    </Card>
  );
}

function Row({ label, children }: { label: string; children: ReactNode }) {
  return (
    <div className="contents">
      <dt className="text-ink-muted">{label}</dt>
      <dd className="min-w-0 break-words text-ink">{children}</dd>
    </div>
  );
}

function Missing({ children }: { children: ReactNode }) {
  return <span className="text-ink-muted">{children}</span>;
}

const READ: Record<string, string> = { ok: "read in full", partial: "read in part", failed: "could not be read" };

/** Click depth in a table cell: exact, at most, not linked, or not known (a dash, never 0). */
export function DepthCell({ page }: { page: Pick<StructurePage, "clickDepth" | "depthStatus"> }) {
  if (page.depthStatus === "not_linked") return <span className="text-ink-muted">Not linked</span>;
  if (page.clickDepth === null) return <Dash />;
  return <>{depthText(page)}</>;
}
