"use client";

import { useState } from "react";
import { EmptyState } from "@/components/evidence/states";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardHeader } from "@/components/ui/card";
import { formatDateTime, formatNumber } from "@/lib/format";
import type { Tone } from "@/lib/status";
import { GROUP_LABEL, coverageText, isActive, words, type Checks, type Crawl, type RuleResult } from "@/lib/website";
import { CHECKS_MISSING, CrawlFrame, crawlHref, siteHref } from "./crawl-frame";
import { useZq } from "./hooks";
import { CoverageBadge, CrawlStatusBadge, SeverityBadge, TextLink, ZqView } from "./ui";

const STATE: Record<string, { label: string; tone: Tone }> = {
  issues: { label: "Issues found", tone: "critical" },
  incomplete: { label: "Incomplete", tone: "caution" },
  passed: { label: "Passed", tone: "positive" },
  not_checked: { label: "Not checked", tone: "neutral" },
  not_applicable: { label: "Not applicable", tone: "neutral" },
};
const ORDER = ["issues", "incomplete", "passed", "not_checked", "not_applicable"];

export function AuditView({ siteId, crawlId }: { siteId: string; crawlId: string }) {
  return (
    <CrawlFrame
      siteId={siteId}
      crawlId={crawlId}
      title="Technical audit"
      description="Every technical rule run on this crawl, by area: what it found, what passed, and what could not be checked and why."
    >
      {() => <Audit siteId={siteId} crawlId={crawlId} />}
    </CrawlFrame>
  );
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
              title="No audit yet"
              reason={
                data.state === "crawl_not_finished"
                  ? "The first results appear a few seconds after the crawl reads its first pages, and are final when it ends."
                  : "The crawl's checks have not run yet."
              }
            />
          );
        }
        const counts = Object.fromEntries(ORDER.map((s) => [s, data.rules.filter((r) => r.state === s).length]));
        const rules = shown === "all" ? data.rules : data.rules.filter((r) => r.state === shown);
        const groups = new Map<string, RuleResult[]>();
        for (const rule of rules) groups.set(rule.group, [...(groups.get(rule.group) ?? []), rule]);
        return (
          <>
            <div className="flex flex-wrap items-center gap-2" role="group" aria-label="Show rules by result">
              <Button size="sm" variant={shown === "all" ? "primary" : undefined} onClick={() => setShown("all")} aria-pressed={shown === "all"}>
                All {formatNumber(data.rules.length)}
              </Button>
              {ORDER.map((s) => (
                <Button key={s} size="sm" variant={shown === s ? "primary" : undefined} onClick={() => setShown(s)} aria-pressed={shown === s} disabled={!counts[s]}>
                  {STATE[s].label} {formatNumber(counts[s])}
                </Button>
              ))}
              <span className="text-[0.8125rem] text-ink-muted">
                Rule set {data.run.rulesetVersion}, checked {formatDateTime(data.run.finishedAt)}. Coverage: {coverageText(data.run.coverage)}.
              </span>
            </div>
            {[...groups.entries()].map(([group, list]) => (
              <Card key={group}>
                <CardHeader title={GROUP_LABEL[group] ?? words(group)} description={`${formatNumber(list.length)} rules`} />
                <div className="overflow-x-auto border-t border-line" role="region" aria-label={GROUP_LABEL[group] ?? group} tabIndex={0}>
                  <table className="w-full text-[0.8125rem]">
                    <thead className="bg-sunken text-ink-soft">
                      <tr>
                        <th scope="col" className="h-9 px-3 ps-5 text-start font-medium">Rule</th>
                        <th scope="col" className="px-3 text-start font-medium">Severity</th>
                        <th scope="col" className="px-3 text-start font-medium">Result</th>
                        <th scope="col" className="px-3 text-end font-medium">Errors</th>
                        <th scope="col" className="px-3 text-end font-medium">Warnings</th>
                        <th scope="col" className="px-3 text-end font-medium">Passed</th>
                        <th scope="col" className="px-3 pe-5 text-start font-medium">Not checked</th>
                      </tr>
                    </thead>
                    <tbody>
                      {list.map((r) => (
                        <tr key={r.ruleId} className="border-t border-line align-top">
                          <td className="px-3 py-2 ps-5">
                            {r.findings > 0 ? (
                              <TextLink href={`${crawlHref(siteId, crawlId, "/issues")}?view=findings&rule=${encodeURIComponent(r.ruleId)}`} inline>
                                {r.title}
                              </TextLink>
                            ) : (
                              <span className="text-ink">{r.title}</span>
                            )}
                            <span className="block font-mono text-xs text-ink-muted">{r.ruleId}</span>
                          </td>
                          <td className="px-3 py-2"><SeverityBadge severity={r.severity} /></td>
                          <td className="px-3 py-2"><Badge tone={STATE[r.state]?.tone ?? "neutral"}>{STATE[r.state]?.label ?? words(r.state)}</Badge></td>
                          <td className="px-3 py-2 text-end tabular-nums">{formatNumber(r.errors)}</td>
                          <td className="px-3 py-2 text-end tabular-nums">{formatNumber(r.warnings)}</td>
                          <td className="px-3 py-2 text-end tabular-nums">{formatNumber(r.passed)}</td>
                          <td className="px-3 py-2 pe-5 text-ink-soft">
                            {r.notChecked === 0
                              ? "None"
                              : `${formatNumber(r.notChecked)}: ${Object.entries(r.notCheckedReasons)
                                  .map(([reason, n]) => `${words(reason).toLowerCase()} ${formatNumber(n)}`)
                                  .join(", ")}`}
                          </td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              </Card>
            ))}
          </>
        );
      }}
    </ZqView>
  );
}

export function HistoryView({ siteId, crawlId }: { siteId: string; crawlId: string }) {
  return (
    <CrawlFrame siteId={siteId} crawlId={crawlId} title="Crawl history" description="Every crawl of this website, newest first, with its coverage. Open one to see its report, or compare two.">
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
          <CardHeader title="Crawls" description={`${formatNumber(list.length)} crawls of this website.`}>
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
                  <th scope="col" className="px-3 text-end font-medium">Pages analysed</th>
                  <th scope="col" className="px-3 text-end font-medium">Page limit</th>
                  <th scope="col" className="px-3 pe-5 text-start font-medium">Report</th>
                </tr>
              </thead>
              <tbody>
                {list.map((c) => (
                  <tr key={c.id} className="border-t border-line">
                    <td className="px-3 py-2 ps-5">{c.startedAt ? formatDateTime(c.startedAt) : `Queued ${formatDateTime(c.createdAt)}`}</td>
                    <td className="px-3 py-2"><CrawlStatusBadge status={c.status} /></td>
                    <td className="px-3 py-2"><CoverageBadge coverage={c.coverage} /></td>
                    <td className="px-3 py-2 text-end tabular-nums">{c.progress.pagesAnalysed === undefined ? "Not recorded" : formatNumber(c.progress.pagesAnalysed)}</td>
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
