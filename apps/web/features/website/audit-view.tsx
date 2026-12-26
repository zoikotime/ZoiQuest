"use client";

import { useState } from "react";
import { EmptyState } from "@/components/evidence/states";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardHeader } from "@/components/ui/card";
import { formatCount, formatDateTime, formatNumber } from "@/lib/format";
import type { Tone } from "@/lib/status";
import {
  CHECK_STATE,
  GROUP_LABEL,
  LINK_KIND,
  checkDetail,
  isActive,
  linkCheckReasons,
  words,
  type Checks,
  type Crawl,
  type LinkCheckKind,
  type LinkChecks,
  type RuleResult,
} from "@/lib/website";
import { CHECKS_MISSING, CrawlFrame, coverageNote, crawlHref, siteHref } from "./crawl-frame";
import { useZq } from "./hooks";
import { CrawlStatusBadge, Dash, TextLink, ZqView } from "./ui";

const TONE: Record<string, Tone> = { issues: "critical", incomplete: "caution", passed: "positive" };
const ORDER = Object.keys(CHECK_STATE);
const stateLabel = (state: string) => CHECK_STATE[state]?.label ?? words(state);

export function AuditView({ siteId, crawlId }: { siteId: string; crawlId: string }) {
  return (
    <CrawlFrame siteId={siteId} crawlId={crawlId} title="All checks">
      {() => <Audit siteId={siteId} crawlId={crawlId} />}
    </CrawlFrame>
  );
}

/** The issues a check found, as the report counts them, and how much they affect when that differs. */
function foundText(r: RuleResult) {
  const affected = r.errors + r.warnings;
  if (r.findings === 0) return r.passed > 0 ? `${formatNumber(r.passed)} passed` : null;
  const issues = formatCount(r.findings, "issues");
  return affected === r.findings ? issues : `${issues} · ${formatNumber(affected)} affected`;
}

function Audit({ siteId, crawlId }: { siteId: string; crawlId: string }) {
  const checks = useZq<Checks>(`/crawls/${crawlId}/checks`, (d) => d.state === "crawl_not_finished" || d.state === "pending");
  // While the crawl runs, the crawl's frame re-reads this with each update of the preliminary results.
  const [shown, setShown] = useState("all");
  return (
    <ZqView query={checks} label="the checks" missing={CHECKS_MISSING}>
      {(data) => {
        if (!data.run || data.rules.length === 0) {
          return (
            <EmptyState
              title="No checks yet"
              reason={data.state === "crawl_not_finished" ? "The first results show up a few seconds after the first pages are read." : "The checks have not run yet."}
            />
          );
        }
        const counts = Object.fromEntries(ORDER.map((s) => [s, data.rules.filter((r) => r.state === s).length]));
        const rules = shown === "all" ? data.rules : data.rules.filter((r) => r.state === shown);
        const groups = new Map<string, RuleResult[]>();
        for (const rule of rules) groups.set(rule.group ?? "", [...(groups.get(rule.group ?? "") ?? []), rule]);
        return (
          <>
            <div className="flex flex-wrap items-center gap-2" role="group" aria-label="Show checks by result">
              <Button size="sm" variant={shown === "all" ? "primary" : undefined} onClick={() => setShown("all")} aria-pressed={shown === "all"}>
                All {formatNumber(data.rules.length)}
              </Button>
              {ORDER.filter((s) => counts[s]).map((s) => (
                <Button key={s} size="sm" variant={shown === s ? "primary" : undefined} onClick={() => setShown(s)} aria-pressed={shown === s}>
                  {stateLabel(s)} {formatNumber(counts[s])}
                </Button>
              ))}
            </div>
            <details className="text-[0.8125rem]">
              <summary className="inline-flex min-h-6 cursor-pointer items-center text-ink-muted hover:text-ink">What the results mean</summary>
              <dl className="mt-2 grid gap-x-4 gap-y-1 rounded-card border border-line bg-surface px-4 py-3 sm:grid-cols-[max-content_1fr]">
                {ORDER.map((s) => (
                  <div key={s} className="contents">
                    <dt className="font-medium text-ink">{CHECK_STATE[s].label}</dt>
                    <dd className="text-ink-soft">{CHECK_STATE[s].text.charAt(0).toUpperCase() + CHECK_STATE[s].text.slice(1)}</dd>
                  </div>
                ))}
              </dl>
            </details>
            {shown === "all" && <LinksAndImages checks={data.linkChecks} live={Boolean(data.run.live)} />}
            {[...groups.entries()].map(([group, list]) => (
              <Card key={group}>
                <CardHeader title={group ? GROUP_LABEL[group] ?? words(group) : "Checks no longer used"} description={formatCount(list.length, "checks")} />
                <ul className="divide-y divide-line border-t border-line text-[0.8125rem]">
                  {list.map((r) => (
                    <li key={r.ruleId} className="flex flex-wrap items-center gap-x-4 gap-y-1 px-5 py-2.5">
                      <span className="min-w-0 flex-1">
                        {r.findings > 0 ? (
                          <TextLink href={`${crawlHref(siteId, crawlId, "/issues")}?view=findings&rule=${encodeURIComponent(r.ruleId)}`} inline>
                            {r.title ?? "Check no longer used"}
                          </TextLink>
                        ) : (
                          <span className="text-ink">{r.title ?? "Check no longer used"}</span>
                        )}
                        {checkDetail(r) && <span className="block text-xs text-ink-muted">{checkDetail(r)}</span>}
                      </span>
                      <span className="text-ink-soft tabular-nums">{foundText(r)}</span>
                      <Badge tone={TONE[r.state] ?? "neutral"}>{stateLabel(r.state)}</Badge>
                    </li>
                  ))}
                </ul>
              </Card>
            ))}
            <p className="text-xs text-ink-muted">Checked {formatDateTime(data.run.finishedAt)}.</p>
          </>
        );
      }}
    </ZqView>
  );
}

const COLUMNS: { label: string; value: (kind: LinkCheckKind) => number }[] = [
  { label: "Found", value: (k) => k.found },
  { label: "Checked", value: (k) => k.requested },
  { label: "OK", value: (k) => k.ok },
  { label: "Redirected", value: (k) => k.redirected },
  { label: "Broken", value: (k) => k.broken },
  { label: "Could not verify", value: (k) => k.notVerifiable },
  { label: "Not requested", value: (k) => k.notRequested },
];

/** How the addresses the pages point to were checked: each once, however many pages link to it. */
function LinksAndImages({ checks, live }: { checks: LinkChecks | undefined; live: boolean }) {
  if (checks?.status !== "completed") {
    const text =
      checks?.status === "failed"
        ? "The link and image checks failed, so no link or image was judged."
        : live || checks?.status === "running"
          ? "Links to other sites and images are checked after the pages are read."
          : "Links to other sites and images were not checked.";
    return <p className="text-xs text-ink-muted">{text}</p>;
  }
  const kinds = checks.kinds.filter((k) => k.found > 0);
  if (!kinds.length) return <p className="text-xs text-ink-muted">The pages read have no links to other sites and no images to check.</p>;
  return (
    <Card>
      <CardHeader title="Links and images checked" description="Each address counted once for the whole site. The checks below count pages: a page passes only when every link or image on it was checked." />
      <div className="overflow-x-auto border-t border-line" role="region" aria-label="Links and images checked" tabIndex={0}>
        <table className="w-full text-[0.8125rem]">
          <thead className="bg-sunken text-ink-soft">
            <tr>
              <th scope="col" className="h-9 px-3 ps-5 text-start font-medium">Kind</th>
              {COLUMNS.map((c) => (
                <th key={c.label} scope="col" className="px-3 text-end font-medium whitespace-nowrap last:pe-5">{c.label}</th>
              ))}
            </tr>
          </thead>
          <tbody>
            {kinds.map((k) => (
              <tr key={k.kind} className="border-t border-line">
                <th scope="row" className="px-3 py-2 ps-5 text-start font-medium whitespace-nowrap">{LINK_KIND[k.kind] ?? words(k.kind)}</th>
                {COLUMNS.map((c) => (
                  <td key={c.label} className="px-3 py-2 text-end tabular-nums last:pe-5">{formatNumber(c.value(k))}</td>
                ))}
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      {kinds.some((k) => k.notRequested > 0 || k.notVerifiable > 0) && (
        <ul className="space-y-1 border-t border-line px-5 py-3 text-xs text-ink-muted">
          {kinds.flatMap((k) => {
            const reasons = linkCheckReasons(k);
            const name = LINK_KIND[k.kind] ?? words(k.kind);
            return [
              reasons.notRequested && <li key={`${k.kind}-requested`}>{name} not requested: {reasons.notRequested}.</li>,
              reasons.notVerifiable && <li key={`${k.kind}-verified`}>{name} that could not be verified: {reasons.notVerifiable}.</li>,
            ];
          })}
        </ul>
      )}
    </Card>
  );
}

export function HistoryView({ siteId, crawlId }: { siteId: string; crawlId: string }) {
  return (
    <CrawlFrame siteId={siteId} crawlId={crawlId} title="History">
      {({ site }) => <History siteId={site.id} crawlId={crawlId} />}
    </CrawlFrame>
  );
}

function History({ siteId, crawlId }: { siteId: string; crawlId: string }) {
  const crawls = useZq<Crawl[]>(`/sites/${siteId}/crawls`, (list) => list.some((c) => isActive(c.status)));
  return (
    <ZqView query={crawls} label="the crawls">
      {(list) => (
        <Card>
          <CardHeader title="Crawls" description={`${formatCount(list.length, "crawls")} of this website.`}>
            {list.filter((c) => c.status === "completed").length >= 2 && (
              <Button asChild size="sm">
                <a href={`${siteHref(siteId)}/compare`}>Compare crawls</a>
              </Button>
            )}
          </CardHeader>
          <div className="overflow-x-auto border-t border-line" role="region" aria-label="Crawls" tabIndex={0}>
            <table className="w-full text-[0.8125rem]">
              <thead className="bg-sunken text-ink-soft">
                <tr>
                  <th scope="col" className="h-9 px-3 ps-5 text-start font-medium">Started</th>
                  <th scope="col" className="px-3 text-start font-medium">Status</th>
                  <th scope="col" className="px-3 text-start font-medium">Coverage</th>
                  <th scope="col" className="px-3 text-end font-medium">Pages read</th>
                  <th scope="col" className="px-3 text-end font-medium">Page limit</th>
                  <th scope="col" className="px-3 pe-5 text-start font-medium">Report</th>
                </tr>
              </thead>
              <tbody>
                {list.map((c) => (
                  <tr key={c.id} className="border-t border-line">
                    <td className="px-3 py-2 ps-5">{c.startedAt ? formatDateTime(c.startedAt) : `Queued ${formatDateTime(c.createdAt)}`}</td>
                    <td className="px-3 py-2"><CrawlStatusBadge status={c.status} /></td>
                    <td className="px-3 py-2 text-ink-soft">{coverageNote(c) ?? (c.coverage?.state === "complete" ? "Complete" : <Dash />)}</td>
                    <td className="px-3 py-2 text-end tabular-nums">{c.progress.pagesAnalysed === undefined ? <Dash /> : formatNumber(c.progress.pagesAnalysed)}</td>
                    <td className="px-3 py-2 text-end tabular-nums">{formatNumber(c.limits.maxPages)}</td>
                    <td className="px-3 py-2 pe-5">
                      {c.id === crawlId ? <span className="text-ink-muted">This crawl</span> : <TextLink href={crawlHref(siteId, c.id)} inline>Open report</TextLink>}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </Card>
      )}
    </ZqView>
  );
}
