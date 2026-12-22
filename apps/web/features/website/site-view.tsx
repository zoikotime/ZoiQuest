"use client";

import { useQueryClient } from "@tanstack/react-query";
import { Pin, PinOff, Play, ShieldCheck } from "lucide-react";
import Link from "next/link";
import { useRouter, useSearchParams } from "next/navigation";
import { useState, type ReactNode } from "react";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardHeader } from "@/components/ui/card";
import { Select } from "@/components/ui/select";
import { CopyId } from "@/components/evidence/states";
import { formatDateTime, formatNumber } from "@/lib/format";
import {
  PURPOSE,
  api,
  coverageText,
  isActive,
  pathOf,
  publicAvailabilityText,
  query,
  words,
  type Challenge,
  type Changes,
  type Crawl,
  type PublicAvailability,
  type Site,
} from "@/lib/website";
import { CHECKS_MISSING, crawlHref, siteHref } from "./crawl-frame";
import { useOrganization, useZq, useZqAction } from "./hooks";
import {
  ActionResult,
  CoverageBadge,
  CrawlStatusBadge,
  CursorPager,
  ModeBadge,
  SeverityBadge,
  SiteStatusBadge,
  TextLink,
  WebsiteFrame,
  ZqView,
  inputClass,
  useCursor,
} from "./ui";

export const challengeKey = (siteId: string) => ["zq-challenge", siteId];

export function SiteView({ siteId }: { siteId: string }) {
  const site = useZq<Site>(`/sites/${siteId}`);
  const crawls = useZq<Crawl[]>(`/sites/${siteId}/crawls`, (list) => list.some((c) => isActive(c.status)));
  return (
    <WebsiteFrame title="Website" description="Ownership, crawl settings and the crawl history of one website." parent>
      <ZqView query={site} label="the website">
        {(s) => (
          <>
            <div className="flex flex-wrap items-center gap-3 rounded-card border border-line bg-surface px-5 py-4">
              <h2 className="text-lg font-semibold">{s.origin}</h2>
              <ModeBadge mode={s.mode} />
              <SiteStatusBadge status={s.status} mode={s.mode} />
              <span className="font-mono text-xs text-ink-muted">Site {s.id}</span>
            </div>
            <div className="grid gap-5 xl:grid-cols-2">
              {s.mode === "owned" ? <Ownership site={s} /> : <PublicBasis site={s} />}
              <StartCrawl site={s} crawls={crawls.data ?? []} />
            </div>
            <ZqView query={crawls} label="the crawl history">
              {(list) => <History site={s} crawls={list} />}
            </ZqView>
          </>
        )}
      </ZqView>
    </WebsiteFrame>
  );
}

function Ownership({ site }: { site: Site }) {
  const { isAdmin } = useOrganization();
  const client = useQueryClient();
  const [challenge, setChallenge] = useState<Challenge | undefined>(() => client.getQueryData<Challenge>(challengeKey(site.id)));
  const [method, setMethod] = useState("well_known_file");
  const issue = useZqAction<unknown, Challenge>(`/sites/${site.id}/challenges`);
  const verify = useZqAction<{ method: string }, Site>(`/sites/${site.id}/verify`);
  const authorize = useZqAction<unknown, Site>(`/sites/${site.id}/authorize`);
  const proving = ["pending", "proof_expired"].includes(site.status);
  return (
    <Card>
      <CardHeader title="Ownership" description="ZoiQuest crawls a site only after the organization proves it owns it and an admin authorizes crawling." />
      <div className="space-y-4 px-5 pb-5 text-[0.8125rem]">
        <ol className="space-y-1">
          <Step done={site.status !== "pending" && site.status !== "proof_expired"} label="Prove ownership with a token published on the site" />
          <Step done={site.status === "authorized"} label="An admin authorizes crawling" />
        </ol>
        {site.verifiedAt && (
          <p className="text-ink-soft">
            Proven {formatDateTime(site.verifiedAt)} by {site.proofMethod === "meta_tag" ? "a meta tag" : "a file"}
            {site.proofExpiresAt && `; the proof is checked again before ${formatDateTime(site.proofExpiresAt)}`}.
          </p>
        )}
        {!isAdmin && <p className="text-ink-muted">Only an admin of the organization can prove ownership or authorize crawling.</p>}
        {isAdmin && proving && (
          <>
            {challenge ? (
              <div className="space-y-2 rounded-md bg-sunken p-3">
                <p className="font-medium text-ink">Publish this token, by one of the two methods</p>
                <p>
                  File: put the token alone in <span className="break-all font-mono">{challenge.wellKnownUrl}</span>
                </p>
                <p>
                  Or a tag in the home page&apos;s head: <span className="break-all font-mono">{challenge.metaTag}</span>
                </p>
                <div className="flex flex-wrap items-center gap-2">
                  Token <CopyId id={challenge.token} />
                </div>
                <p className="text-ink-muted">The token expires {formatDateTime(challenge.expiresAt)}.</p>
              </div>
            ) : (
              <p className="text-ink-soft">The token was shown when the site was added. Create a new one if you no longer have it.</p>
            )}
            <div className="flex flex-wrap items-end gap-2">
              <Button size="sm" onClick={() => issue.mutate(undefined, { onSuccess: setChallenge })} disabled={issue.isPending}>
                {challenge ? "Create a new token" : "Create a token"}
              </Button>
              <Select
                label="Method"
                value={method}
                options={[
                  { value: "well_known_file", label: "File" },
                  { value: "meta_tag", label: "Meta tag" },
                ]}
                onChange={setMethod}
                className="h-8"
              />
              <Button size="sm" variant="primary" onClick={() => verify.mutate({ method })} disabled={verify.isPending}>
                <ShieldCheck aria-hidden /> {verify.isPending ? "Checking the site" : "Check the token"}
              </Button>
            </div>
          </>
        )}
        {isAdmin && site.status === "verified" && (
          <Button size="sm" variant="primary" onClick={() => authorize.mutate(undefined)} disabled={authorize.isPending}>
            Authorize crawling
          </Button>
        )}
        <ActionResult
          error={issue.error ?? verify.error ?? authorize.error}
          success={authorize.isSuccess ? "Crawling is authorized." : verify.isSuccess ? "Ownership proven. An admin can now authorize crawling." : null}
        />
      </div>
    </Card>
  );
}

function Step({ done, label }: { done: boolean; label: string }) {
  return (
    <li className="flex items-center gap-2">
      <Badge tone={done ? "positive" : "neutral"}>{done ? "Done" : "To do"}</Badge>
      <span className="text-ink">{label}</span>
    </li>
  );
}

function PublicBasis({ site }: { site: Site }) {
  return (
    <Card>
      <CardHeader title="Public analysis" description="This website is analysed without ownership. It does not belong to the organization." />
      <dl className="grid gap-x-6 gap-y-2 px-5 pb-5 text-[0.8125rem] sm:grid-cols-[minmax(9rem,max-content)_1fr]">
        <Row label="Purpose">{site.publicPurpose ? (PURPOSE[site.publicPurpose] ?? words(site.publicPurpose)) : "Not recorded"}</Row>
        <Row label="What is analysed">Only what anyone can see: pages, links, metadata, robots.txt and sitemaps, within small crawl limits.</Row>
        <Row label="Not available">Owner-only data, traffic, rankings and Search Console. Ownership steps do not apply.</Row>
        <Row label="Data class">{site.dataClass}</Row>
        <Row label="Added">{formatDateTime(site.createdAt)}</Row>
      </dl>
    </Card>
  );
}

function StartCrawl({ site, crawls }: { site: Site; crawls: Crawl[] }) {
  const { isAdmin } = useOrganization();
  const router = useRouter();
  const availability = useZq<PublicAvailability>(site.mode === "public" ? "/public-analysis" : null);
  const [maxPages, setMaxPages] = useState("");
  const [maxDepth, setMaxDepth] = useState("");
  const [delayMs, setDelayMs] = useState("");
  const start = useZqAction<Record<string, unknown>, Crawl>(`/sites/${site.id}/crawls`);
  const running = crawls.find((c) => isActive(c.status));
  const lastCompleted = crawls.find((c) => c.status === "completed");
  const canExpand = site.mode === "public" && lastCompleted?.coverage.reason === "page_limit";
  const [expand, setExpand] = useState(false);
  const blocked =
    site.status !== "authorized"
      ? site.mode === "owned"
        ? "Prove ownership and authorize crawling first."
        : site.status === "revoked"
          ? "The site's owner asked not to be analysed by ZoiQuest, so it cannot be crawled."
          : "This public analysis is not available for crawling."
      : running
        ? "A crawl of this site is in progress."
        : !isAdmin
          ? "Only an admin of the organization can start a crawl."
          : null;
  const number = (value: string) => (value.trim() === "" ? null : Number(value));
  const pub = availability.data;
  return (
    <Card>
      <CardHeader
        title="Crawl"
        description={
          site.mode === "public" && pub
            ? `A first crawl reads at most ${formatNumber(pub.firstCrawlMaxPages)} pages, at least ${formatNumber(pub.minDelayMs)} ms apart. robots.txt is always followed.`
            : "Empty fields use the defaults: 100 pages, depth 5, 1,000 ms between requests. robots.txt is always followed."
        }
      />
      <form
        className="space-y-3 px-5 pb-5"
        onSubmit={(event) => {
          event.preventDefault();
          start.mutate(
            { maxPages: number(maxPages), maxDepth: number(maxDepth), delayMs: number(delayMs), expand: canExpand && expand },
            { onSuccess: (crawl) => router.push(crawlHref(site.id, crawl.id)) },
          );
        }}
      >
        {site.mode === "public" && pub && pub.scope !== "public_sites" && (
          <p className="rounded-md bg-amber-wash px-3 py-2 text-[0.8125rem] text-amber-deep">
            {publicAvailabilityText(pub) ?? "Public crawling of third-party websites is not available."}
            {pub.scope === "local_test_sites_only" && " Only configured local test sites can be crawled in this development environment."}
          </p>
        )}
        <div className="grid gap-3 sm:grid-cols-3">
          <NumberField label="Page limit" value={maxPages} onChange={setMaxPages} placeholder={site.mode === "public" ? String(pub?.firstCrawlMaxPages ?? "") : "100"} />
          <NumberField label="Depth limit" value={maxDepth} onChange={setMaxDepth} placeholder="5" />
          <NumberField label="Delay (ms)" value={delayMs} onChange={setDelayMs} placeholder={site.mode === "public" ? String(pub?.minDelayMs ?? "") : "1000"} />
        </div>
        {canExpand && (
          <label className="flex items-center gap-2 text-[0.8125rem] text-ink-soft">
            <input type="checkbox" checked={expand} onChange={(e) => setExpand(e.target.checked)} />
            Expand beyond the first crawl&apos;s limit (up to {formatNumber(pub?.maxPages ?? 0)} pages): the last crawl stopped at its page limit.
          </label>
        )}
        <div className="flex flex-wrap items-center gap-3">
          <Button type="submit" variant="primary" disabled={Boolean(blocked) || start.isPending}>
            <Play aria-hidden /> {start.isPending ? "Starting" : "Start crawl"}
          </Button>
          {running && <TextLink href={crawlHref(site.id, running.id)}>Follow the crawl in progress</TextLink>}
        </div>
        {blocked && !running && <p className="text-[0.8125rem] text-ink-muted">{blocked}</p>}
        <ActionResult error={start.error} />
      </form>
    </Card>
  );
}

function NumberField({ label, value, onChange, placeholder }: { label: string; value: string; onChange: (v: string) => void; placeholder: string }) {
  return (
    <label className="text-[0.8125rem] text-ink-soft">
      {label}
      <input type="number" min={0} inputMode="numeric" value={value} onChange={(e) => onChange(e.target.value)} placeholder={placeholder} className={`${inputClass} mt-1`} />
    </label>
  );
}

function History({ site, crawls }: { site: Site; crawls: Crawl[] }) {
  const { isAdmin } = useOrganization();
  const client = useQueryClient();
  const { organization } = useOrganization();
  const [error, setError] = useState<Error | null>(null);
  const pin = async (crawl: Crawl) => {
    setError(null);
    try {
      const path = `/orgs/${organization!.id}/crawls/${crawl.id}/pin`;
      await (crawl.pinnedAt ? api.delete(path) : api.post(path));
      await client.invalidateQueries({ queryKey: ["zq", organization?.id] });
    } catch (e) {
      setError(e as Error);
    }
  };
  const completed = crawls.filter((c) => c.status === "completed");
  return (
    <Card>
      <CardHeader title="Crawl history" description="Newest first. A pinned crawl is kept as the baseline later crawls are compared with.">
        {completed.length >= 2 && <TextLink href={`${siteHref(site.id)}/compare`}>Compare crawls</TextLink>}
      </CardHeader>
      {crawls.length === 0 ? (
        <p className="border-t border-line px-5 py-6 text-ink-soft">This website has not been crawled yet.</p>
      ) : (
        <div className="overflow-x-auto border-t border-line" role="region" aria-label="Crawl history" tabIndex={0}>
          <table className="w-full text-[0.8125rem]">
            <thead className="bg-sunken text-ink-soft">
              <tr>
                <th scope="col" className="h-9 px-2.5 ps-5 text-start font-medium">Started</th>
                <th scope="col" className="px-2.5 text-start font-medium">Status</th>
                <th scope="col" className="px-2.5 text-end font-medium">Pages analysed</th>
                <th scope="col" className="px-2.5 text-end font-medium">Not read</th>
                <th scope="col" className="px-2.5 text-start font-medium">Coverage</th>
                <th scope="col" className="px-2.5 pe-5 text-start font-medium">Baseline</th>
              </tr>
            </thead>
            <tbody>
              {crawls.map((c) => (
                <tr key={c.id} className="border-t border-line align-top hover:bg-sunken/60">
                  <th scope="row" className="px-2.5 py-2.5 ps-5 text-start font-medium">
                    <Link href={crawlHref(site.id, c.id)} className="text-cobalt-deep hover:underline">
                      {formatDateTime(c.startedAt ?? c.createdAt)}
                    </Link>
                    {c.pagesRemovedAt && <span className="block text-xs font-normal text-ink-muted">Pages removed by retention</span>}
                  </th>
                  <td className="px-2.5 py-2.5"><CrawlStatusBadge status={c.status} /></td>
                  <td className="px-2.5 py-2.5 text-end tabular-nums">{c.progress.pagesAnalysed === undefined ? <span className="text-ink-muted">Not recorded</span> : formatNumber(c.progress.pagesAnalysed)}</td>
                  <td className="px-2.5 py-2.5 text-end tabular-nums">{c.progress.failed === undefined ? <span className="text-ink-muted">Not recorded</span> : formatNumber(c.progress.failed)}</td>
                  <td className="px-2.5 py-2.5">{isActive(c.status) ? <span className="text-ink-muted">When it ends</span> : <CoverageBadge coverage={c.coverage} />}</td>
                  <td className="px-2.5 py-2.5 pe-5">
                    {c.status === "completed" && isAdmin && !c.pagesRemovedAt ? (
                      <Button size="sm" variant="ghost" onClick={() => void pin(c)}>
                        {c.pinnedAt ? <><PinOff aria-hidden /> Unpin</> : <><Pin aria-hidden /> Pin</>}
                      </Button>
                    ) : c.pinnedAt ? (
                      <Badge tone="info">Pinned</Badge>
                    ) : (
                      <span className="text-ink-muted">—</span>
                    )}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      {error && (
        <div className="px-5 pb-4">
          <ActionResult error={error} />
        </div>
      )}
    </Card>
  );
}

function Row({ label, children }: { label: string; children: ReactNode }) {
  return (
    <div className="contents">
      <dt className="text-ink-muted">{label}</dt>
      <dd className="min-w-0 text-ink">{children}</dd>
    </div>
  );
}

const FINDING_COUNT: Record<string, string> = { new: "new", persisting: "persisting", changed: "changed", unknown: "not compared" };
const GONE_COUNT: Record<string, string> = {
  resolved: "resolved",
  not_rechecked: "not checked again",
  no_longer_applies: "no longer apply",
  superseded: "now part of another finding",
  undetermined: "cannot be determined",
};

/** Counts as words, leaving out the zeros; "none" when every count is zero. */
function countText(counts: Record<string, number>, labels: Record<string, string>) {
  const parts = Object.entries(counts)
    .filter(([, value]) => value > 0)
    .map(([key, value]) => `${formatNumber(value)} ${labels[key] ?? words(key).toLowerCase()}`);
  return parts.length ? parts.join(", ") : "none";
}

const CHANGE = [
  { value: "new", label: "New" },
  { value: "persisting", label: "Persisting" },
  { value: "changed", label: "Changed" },
  { value: "gone", label: "Gone" },
];

/** Findings across two crawls of one site: new, persisting, changed and gone, with the reason for each. */
export function CompareView({ siteId }: { siteId: string }) {
  const params = useSearchParams();
  const crawls = useZq<Crawl[]>(`/sites/${siteId}/crawls`);
  const [base, setBase] = useState(params.get("base") ?? "auto");
  const [target, setTarget] = useState(params.get("target") ?? "auto");
  const [change, setChange] = useState("new");
  const pages = useCursor();
  const changes = useZq<Changes>(
    `/sites/${siteId}/checks/changes${query({
      base: base === "auto" ? null : base,
      target: target === "auto" ? null : target,
      change,
      cursor: pages.cursor,
      limit: 50,
    })}`,
  );
  const options = (crawls.data ?? [])
    .filter((c) => c.status === "completed")
    .map((c) => ({ value: c.id, label: formatDateTime(c.startedAt ?? c.createdAt) }));
  return (
    <WebsiteFrame title="Compare crawls" description="What changed between two completed crawls of one website. A finding is only resolved when it was checked again and passed." parent>
      <Card>
        <CardHeader title="Crawls compared" description="By default the latest checked crawl, against the pinned baseline or else the crawl before it.">
          <Select label="Base" value={base} options={[{ value: "auto", label: "Pinned or previous" }, ...options]} onChange={(v) => { setBase(v); pages.reset(); }} className="h-8" />
          <Select label="Target" value={target} options={[{ value: "auto", label: "Latest checked" }, ...options]} onChange={(v) => { setTarget(v); pages.reset(); }} className="h-8" />
          <Select label="Change" value={change} options={CHANGE} onChange={(v) => { setChange(v); pages.reset(); }} className="h-8" />
        </CardHeader>
        <ZqView query={changes} label="the comparison" missing={(e) => (e.code === "crawls_not_comparable" ? { title: "These crawls cannot be compared", reason: e.message } : CHECKS_MISSING(e))}>
          {(data) => (
            <>
              <div className="grid gap-x-6 gap-y-1 border-t border-line px-5 py-3 text-[0.8125rem] sm:grid-cols-2">
                <p>
                  Base: <TextLink inline href={crawlHref(siteId, data.base.id)}>{data.base.startedAt ? formatDateTime(data.base.startedAt) : data.base.id}</TextLink>{" "}
                  <span className="text-ink-muted">({words(data.baseChosen).toLowerCase()}, {coverageText(data.base.coverage).toLowerCase()})</span>
                </p>
                <p>
                  Target: <TextLink inline href={crawlHref(siteId, data.target.id)}>{data.target.startedAt ? formatDateTime(data.target.startedAt) : data.target.id}</TextLink>{" "}
                  <span className="text-ink-muted">({coverageText(data.target.coverage).toLowerCase()})</span>
                </p>
                <p className="sm:col-span-2">
                  Target&apos;s findings: {countText(data.counts.findings, FINDING_COUNT)}. Gone since the base: {countText(data.counts.gone, GONE_COUNT)}.
                </p>
                {!data.complete && <p className="text-amber-deep sm:col-span-2">This comparison is incomplete: {data.notes.join(" ") || "see the notes."}</p>}
                {data.complete && data.notes.length > 0 && <p className="text-ink-soft sm:col-span-2">{data.notes.join(" ")}</p>}
              </div>
              {data.items.length === 0 ? (
                <p className="border-t border-line px-5 py-8 text-center text-ink-soft">No finding is {words(change).toLowerCase()} between these crawls.</p>
              ) : (
                <div className="overflow-x-auto border-t border-line" role="region" aria-label="Changes" tabIndex={0}>
                  <table className="w-full text-[0.8125rem]">
                    <thead className="bg-sunken text-ink-soft">
                      <tr>
                        <th scope="col" className="h-9 px-2.5 ps-5 text-start font-medium">Finding</th>
                        <th scope="col" className="px-2.5 text-start font-medium">Affected</th>
                        <th scope="col" className="px-2.5 text-start font-medium">Severity</th>
                        <th scope="col" className="px-2.5 pe-5 text-start font-medium">Change</th>
                      </tr>
                    </thead>
                    <tbody>
                      {data.items.map((item) => (
                        <tr key={`${item.id}-${item.change ?? item.state}`} className="border-t border-line align-top">
                          <th scope="row" className="px-2.5 py-2.5 ps-5 text-start font-medium">
                            {item.findingId ? (
                              <TextLink href={crawlHref(siteId, data.target.id, `/issues/${item.findingId}`)}>{item.title ?? item.ruleId}</TextLink>
                            ) : (
                              item.title ?? item.ruleId
                            )}
                          </th>
                          <td className="max-w-md px-2.5 py-2.5 break-all">{item.url ? pathOf(item.url) : words(item.subject)}</td>
                          <td className="px-2.5 py-2.5"><SeverityBadge severity={item.severity} /></td>
                          <td className="px-2.5 py-2.5 pe-5">
                            {item.change ? words(item.change) : `Gone: ${words(item.state).toLowerCase()}`}
                            {item.changedFields.length > 0 && <span className="block text-xs text-ink-muted">Changed: {item.changedFields.join(", ")}</span>}
                            {item.reason && <span className="block text-xs text-ink-muted">{words(item.reason)}</span>}
                          </td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              )}
              <CursorPager label="Changes" page={pages.page} nextCursor={data.nextCursor} onNext={pages.next} onPrevious={pages.previous} total={data.total} shown={data.items.length} />
            </>
          )}
        </ZqView>
      </Card>
    </WebsiteFrame>
  );
}
