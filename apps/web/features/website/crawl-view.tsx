"use client";

import { RotateCcw, Square, Play } from "lucide-react";
import Link from "next/link";
import { Button } from "@/components/ui/button";
import { Card, CardHeader } from "@/components/ui/card";
import { Badge } from "@/components/ui/badge";
import { formatDateTime, formatNumber, formatPercent } from "@/lib/format";
import {
  CRAWL_PHASE,
  GROUP_LABEL,
  PATTERN_KIND,
  SEVERITIES,
  UNAVAILABLE_AREA,
  coverageText,
  isActive,
  words,
  type Checks,
  type Crawl,
  type Recommendation,
  type Score,
  type Site,
  type StructureSummary,
} from "@/lib/website";
import { AnalysisOverview } from "./analysis-view";
import { CHECKS_MISSING, CrawlFrame, crawlHref } from "./crawl-frame";
import { useOrganization, useZq, useZqAction } from "./hooks";
import { ActionResult, SeverityBadge, Stat, TextLink, ZqView } from "./ui";

export function CrawlView({ siteId, crawlId }: { siteId: string; crawlId: string }) {
  return (
    <CrawlFrame
      siteId={siteId}
      crawlId={crawlId}
      title="Website report"
      description="What this crawl found: health, the checks' coverage, what the site's pages, links and text show, and what to fix first."
    >
      {({ site, crawl }) => <Analysis site={site} crawl={crawl} />}
    </CrawlFrame>
  );
}

function Analysis({ site, crawl }: { site: Site; crawl: Crawl }) {
  const finished = !isActive(crawl.status);
  const checks = useZq<Checks>(`/crawls/${crawl.id}/checks`, (data) => data.state === "crawl_not_finished" || data.state === "pending");
  return (
    <>
      <CrawlProgress crawl={crawl} />
      <ZqView query={checks} label="the checks">
        {(data) => (
          <>
            <ChecksState checks={data} crawl={crawl} />
            {data.run && (
              <>
                <div className="grid gap-5 xl:grid-cols-3">
                  <ScoreCard crawlId={crawl.id} />
                  <FindingsCard checks={data} siteId={site.id} crawlId={crawl.id} />
                  <CoverageCard checks={data} />
                </div>
                <AnalysisOverview crawlId={crawl.id} />
                <TopRecommendations siteId={site.id} crawlId={crawl.id} />
              </>
            )}
          </>
        )}
      </ZqView>
      {finished && <StructureCard siteId={site.id} crawlId={crawl.id} />}
    </>
  );
}

function CrawlProgress({ crawl }: { crawl: Crawl }) {
  const { isAdmin } = useOrganization();
  const cancel = useZqAction(`/crawls/${crawl.id}/cancel`);
  const resume = useZqAction(`/crawls/${crawl.id}/resume`);
  const p = crawl.progress;
  const active = isActive(crawl.status);
  return (
    <Card>
      <CardHeader
        title={active ? "Crawl in progress" : "Crawl"}
        description={
          active
            ? `${crawl.phase ? `${CRAWL_PHASE[crawl.phase] ?? words(crawl.phase)}. ` : ""}Updated every few seconds while the crawl runs. The report below fills in as pages are read, and is final when the crawl ends.`
            : (crawl.message ?? undefined)
        }
      >
        {isAdmin && active && crawl.status !== "cancelling" && (
          <Button size="sm" onClick={() => cancel.mutate(undefined)} disabled={cancel.isPending}>
            <Square aria-hidden /> Cancel crawl
          </Button>
        )}
        {isAdmin && crawl.status === "paused" && (
          <Button size="sm" variant="primary" onClick={() => resume.mutate(undefined)} disabled={resume.isPending}>
            <Play aria-hidden /> Resume
          </Button>
        )}
      </CardHeader>
      <div className="grid gap-3 px-5 pb-5 sm:grid-cols-3 xl:grid-cols-6">
        <Stat label="Addresses found" value={p.discovered} />
        <Stat label="Pages analysed" value={p.pagesAnalysed} />
        <Stat label="Waiting" value={active ? p.queued : null} hint={active ? undefined : "Only while the crawl runs"} />
        <Stat label="Redirects" value={p.redirects} />
        <Stat label="Not read (errors)" value={p.failed} tone="critical" />
        <Stat label="Not fetched" value={typeof p.notFetched === "number" ? p.notFetched : null} hint="Limits, robots.txt or exclusions" />
      </div>
      <dl className="grid gap-x-6 gap-y-1 border-t border-line px-5 py-3 text-[0.8125rem] sm:grid-cols-2 xl:grid-cols-4">
        <Fact label="Coverage">{coverageText(crawl.coverage)}</Fact>
        <Fact label="robots.txt">
          {words(crawl.robotsStatus)}
          {crawl.robotsHttpStatus !== null && ` (HTTP ${crawl.robotsHttpStatus})`}
        </Fact>
        <Fact label="Limits">
          {formatNumber(crawl.limits.maxPages)} pages, depth {crawl.limits.maxDepth}, {formatNumber(crawl.limits.delayMs)} ms apart
        </Fact>
        <Fact label="Pages kept">{crawl.pagesRemovedAt ? `Removed by retention ${formatDateTime(crawl.pagesRemovedAt)}` : crawl.pinnedAt ? "Pinned as a baseline" : "Kept"}</Fact>
      </dl>
      {(cancel.error || resume.error) && (
        <div className="px-5 pb-4">
          <ActionResult error={cancel.error ?? resume.error} />
        </div>
      )}
    </Card>
  );
}

function Fact({ label, children }: { label: string; children: React.ReactNode }) {
  return (
    <div className="flex gap-2">
      <dt className="text-ink-muted">{label}:</dt>
      <dd className="text-ink">{children}</dd>
    </div>
  );
}

const CHECKS_STATE: Record<string, string> = {
  crawl_not_finished: "The first results appear a few seconds after the crawl reads its first pages, and are final when it ends.",
  // Said in the crawl's header, on every page of the report.
  preliminary: "",
  pending: "The crawl has ended; its checks are waiting for a worker.",
  not_checked: "Retention removed this crawl's pages before it was checked, so it has no results.",
  failed: "The checks of this crawl failed. An admin can run them again.",
  outdated: "These results come from an older rule set. The crawl is checked again when a worker is free.",
  completed: "",
};

function ChecksState({ checks, crawl }: { checks: Checks; crawl: Crawl }) {
  const { isAdmin } = useOrganization();
  const rerun = useZqAction(`/crawls/${crawl.id}/checks/run`);
  const failed = checks.run?.recheckFailed;
  const message = CHECKS_STATE[checks.state] ?? words(checks.state);
  if (!message && !failed) return null;
  const canRun = isAdmin && !isActive(crawl.status) && !crawl.pagesRemovedAt && ["failed", "outdated", "pending"].includes(checks.state);
  return (
    <div role="status" className="flex flex-wrap items-center justify-between gap-3 rounded-card border border-amber/35 bg-amber-wash px-4 py-3 text-[0.8125rem] text-amber-deep">
      <div>
        <p>{message}</p>
        {failed && (
          <p className="mt-1">
            A re-check with rule set {failed.rulesetVersion} failed {formatDateTime(failed.at)}. The results below are the last
            successful ones{checks.run ? `, from rule set ${checks.run.rulesetVersion}` : ""}, kept until a re-check succeeds.
          </p>
        )}
        <ActionResult error={rerun.error} />
      </div>
      {canRun && (
        <Button size="sm" onClick={() => rerun.mutate(undefined)} disabled={rerun.isPending}>
          <RotateCcw aria-hidden /> {rerun.isPending ? "Checking" : "Run the checks again"}
        </Button>
      )}
    </div>
  );
}

function ScoreCard({ crawlId }: { crawlId: string }) {
  const score = useZq<Score>(`/crawls/${crawlId}/checks/score`);
  return (
    <Card>
      <CardHeader title="Technical health" description="Provisional: the method's weights are not approved yet." />
      <div className="px-5 pb-5">
        <ZqView query={score} label="the score" missing={CHECKS_MISSING}>
          {(data) => (
            <div className="space-y-4">
              {data.state === "withheld" || data.value === null ? (
                <div>
                  <p className="text-lg font-semibold text-ink-muted">Score withheld</p>
                  <p className="mt-1 text-[0.8125rem] text-ink-soft">{WITHHELD[data.withheldReason ?? ""] ?? words(data.withheldReason)}</p>
                </div>
              ) : (
                <div>
                  <p className="flex items-baseline gap-1.5">
                    <span className="text-4xl font-semibold tabular-nums">{data.value}</span>
                    <span className="text-ink-muted">of 100</span>
                    <Badge tone="caution" className="ms-2">Provisional</Badge>
                  </p>
                  <p className="mt-1 text-[0.8125rem] text-ink-soft">
                    From {formatNumber(data.rulesCounted)} rules that judged pages
                    {data.judgedShare !== null && `; ${formatPercent(data.judgedShare, 0)} of what the rules apply to was judged`}.
                  </p>
                </div>
              )}
              {data.groups.length > 0 && (
                <table className="w-full text-[0.8125rem]">
                  <caption className="sr-only">Health by area</caption>
                  <tbody>
                    {data.groups.map((g) => (
                      <tr key={g.group} className="border-t border-line">
                        <th scope="row" className="py-1.5 text-start font-normal text-ink-soft">{GROUP_LABEL[g.group] ?? words(g.group)}</th>
                        <td className="py-1.5 text-end tabular-nums">{g.value === null ? <span className="text-ink-muted">Not available</span> : g.value}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              )}
              <details className="text-[0.8125rem] text-ink-soft">
                <summary className="cursor-pointer text-cobalt-deep">How this score is worked out</summary>
                <p className="mt-2">
                  Each rule counts once, whatever the number of pages. A rule&apos;s share is its passed pages plus half its warnings,
                  over the pages it judged. Rules are weighted by severity: critical 10, high 5, medium 3, low 1. Pages a rule could
                  not check are left out, and rules that compare the whole site count only when coverage is complete. The score is
                  withheld when fewer than half of the pages the rules apply to were judged. Method: {data.method}.
                </p>
                {Object.keys(data.rulesLeftOut).length > 0 && (
                  <p className="mt-2">
                    Left out:{" "}
                    {Object.entries(data.rulesLeftOut)
                      .map(([reason, count]) => `${formatNumber(count)} ${words(reason).toLowerCase()}`)
                      .join(", ")}
                    .
                  </p>
                )}
              </details>
            </div>
          )}
        </ZqView>
      </div>
    </Card>
  );
}

const WITHHELD: Record<string, string> = {
  no_coverage: "The crawl analysed no pages, so there is nothing to score.",
  too_little_judged: "Fewer than half of the pages the rules apply to could be judged, so a score would mislead.",
  no_rules_counted: "No rule could judge any page.",
  preliminary: "Given when the crawl ends: a score from part of the site would mislead.",
};

function FindingsCard({ checks, siteId, crawlId }: { checks: Checks; siteId: string; crawlId: string }) {
  const findings = checks.run?.summary.findings;
  return (
    <Card>
      <CardHeader title="Findings by severity" description="Errors are confirmed problems; warnings are likely ones, or depend on intent." />
      <div className="px-5 pb-5">
        {findings ? (
          <table className="w-full text-[0.8125rem]">
            <caption className="sr-only">Findings by severity</caption>
            <thead>
              <tr className="text-ink-muted">
                <th scope="col" className="py-1 text-start font-normal">Severity</th>
                <th scope="col" className="py-1 text-end font-normal">Errors</th>
                <th scope="col" className="py-1 text-end font-normal">Warnings</th>
              </tr>
            </thead>
            <tbody>
              {SEVERITIES.map((severity) => (
                <tr key={severity} className="border-t border-line">
                  <th scope="row" className="py-2 text-start font-normal">
                    <Link href={`${crawlHref(siteId, crawlId, "/issues")}?view=findings&severity=${severity}`} className="hover:underline">
                      <SeverityBadge severity={severity} />
                    </Link>
                  </th>
                  <td className="py-2 text-end tabular-nums">{formatNumber(findings[severity]?.errors ?? 0)}</td>
                  <td className="py-2 text-end tabular-nums">{formatNumber(findings[severity]?.warnings ?? 0)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        ) : (
          <p className="text-ink-muted">Not recorded for this run.</p>
        )}
        <p className="mt-3 text-[0.8125rem] text-ink-soft">
          {checks.run?.status === "preliminary"
            ? "Compared with the previous crawl of this site when this one ends."
            : checks.run?.compared.crawlId
              ? "Compared with the previous completed crawl of this site."
              : "The first checked crawl of this site: every finding is new."}
        </p>
      </div>
    </Card>
  );
}

const RULE_STATES: [state: string, label: string, help: string][] = [
  ["issues", "Found issues", "The rule judged pages and found problems."],
  ["passed", "Passed", "Every page the rule applies to was judged, and passed."],
  ["incomplete", "Incomplete", "Some pages could not be judged, or the crawl's coverage was partial."],
  ["not_checked", "Not evaluated", "The rule could not judge any page it applies to."],
  ["not_applicable", "Not applicable", "Nothing on the site this rule applies to."],
];

function CoverageCard({ checks }: { checks: Checks }) {
  const rules = checks.run?.summary.rules;
  return (
    <Card>
      <CardHeader title="What the checks covered" description={`${formatNumber(checks.rules.length)} rules, rule set ${checks.run?.rulesetVersion ?? "not recorded"}.`} />
      <div className="px-5 pb-5">
        <ul className="space-y-2 text-[0.8125rem]">
          {RULE_STATES.map(([state, label, help]) => (
            <li key={state} className="flex items-start justify-between gap-3 border-t border-line pt-2 first:border-0 first:pt-0">
              <span>
                <span className="font-medium text-ink">{label}</span>
                <span className="block text-xs text-ink-muted">{help}</span>
              </span>
              <span className="tabular-nums">{rules?.[state] === undefined ? "Not recorded" : formatNumber(rules[state])}</span>
            </li>
          ))}
        </ul>
        <p className="mt-3 text-[0.8125rem] text-ink-soft">
          A rule that was not evaluated is never counted as passed. Coverage: {coverageText(checks.run?.coverage)}.
        </p>
      </div>
    </Card>
  );
}

function TopRecommendations({ siteId, crawlId }: { siteId: string; crawlId: string }) {
  const list = useZq<{ total: number; items: Recommendation[] }>(`/crawls/${crawlId}/recommendations`);
  const score = useZq<Score>(`/crawls/${crawlId}/checks/score`);
  return (
    <div className="grid gap-5 xl:grid-cols-3">
      <Card className="xl:col-span-2">
        <CardHeader title="Fix first" description="Ordered by severity, then confirmed before likely, then the share of pages affected.">
          <TextLink href={crawlHref(siteId, crawlId, "/issues")}>All recommendations</TextLink>
        </CardHeader>
        <div className="px-5 pb-5">
          <ZqView query={list} label="the recommendations" missing={CHECKS_MISSING}>
            {(data) =>
              data.items.length === 0 ? (
                <p className="text-ink-soft">No rule found an issue on the pages it could judge. Rules that were not evaluated are listed under What the checks covered.</p>
              ) : (
                <ol className="divide-y divide-line">
                  {data.items.slice(0, 6).map((r) => (
                    <li key={r.ruleId} className="flex flex-wrap items-start justify-between gap-3 py-3">
                      <div className="min-w-0">
                        <p className="font-medium text-ink">{r.title}</p>
                        <p className="text-[0.8125rem] text-ink-soft">
                          {r.affected === 1 ? "1 affected" : `${formatNumber(r.affected)} affected`}
                          {r.judged > 0 && ` of ${formatNumber(r.judged)} judged`} · {GROUP_LABEL[r.group] ?? words(r.group)}
                          {r.newFindings > 0 && ` · ${formatNumber(r.newFindings)} new`}
                        </p>
                        {r.causes?.[0] && (
                          <p className="text-[0.8125rem] text-ink-soft">
                            {PATTERN_KIND[r.causes[0].kind]}
                            {r.causes[0].kind === "section" && r.causes[0].value ? `: ${r.causes[0].value}` : ""}
                            {" "}({formatNumber(r.causes[0].pages)} of {formatNumber(r.causes[0].outOf)}): one fix may cover them.
                          </p>
                        )}
                      </div>
                      <span className="flex gap-1.5">
                        <SeverityBadge severity={r.severity} />
                        <Badge tone={r.confidence === "confirmed" ? "info" : "neutral"}>{words(r.confidence)}</Badge>
                      </span>
                    </li>
                  ))}
                </ol>
              )
            }
          </ZqView>
        </div>
      </Card>
      <Card>
        <CardHeader title="Not covered by these checks" description="Each needs an integration or measurement ZoiQuest does not have for this site." />
        <div className="px-5 pb-5">
          <ZqView query={score} label="what is not covered" missing={CHECKS_MISSING}>
            {(data) => (
              <ul className="space-y-2 text-[0.8125rem]">
                {data.unavailable.map((u) => (
                  <li key={u.area}>
                    <span className="font-medium text-ink">{UNAVAILABLE_AREA[u.area] ?? words(u.area)}</span>
                    <span className="block text-ink-soft">Needs {u.needs}.</span>
                  </li>
                ))}
              </ul>
            )}
          </ZqView>
        </div>
      </Card>
    </div>
  );
}

function StructureCard({ siteId, crawlId }: { siteId: string; crawlId: string }) {
  const structure = useZq<StructureSummary>(`/crawls/${crawlId}/structure`);
  return (
    <Card>
      <CardHeader title="Structure" description="Click depth from the home page, over links crawlers follow.">
        <TextLink href={crawlHref(siteId, crawlId, "/structure")}>Open structure</TextLink>
      </CardHeader>
      <div className="px-5 pb-5">
        <ZqView query={structure} label="the structure" missing={CHECKS_MISSING}>
          {(data) => (
            <div className="grid gap-3 sm:grid-cols-2 xl:grid-cols-4">
              <Stat label="Pages read" value={data.pagesRead} />
              <Stat label="Deepest page (clicks)" value={data.depth.max} hint={data.certain ? undefined : "At most: coverage is incomplete"} />
              <Stat
                label={`Deeper than ${data.depth.limit} clicks`}
                value={data.depth.deeperThanLimit}
                hint={data.certain ? undefined : "Needs complete coverage"}
              />
              <Stat
                label="No followed link from another page"
                value={data.inbound.pagesWithoutFollowedInbound}
                hint={data.certain ? undefined : "Needs complete coverage"}
              />
            </div>
          )}
        </ZqView>
      </div>
    </Card>
  );
}
