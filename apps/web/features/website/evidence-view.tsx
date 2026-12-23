"use client";

import Link from "next/link";
import type { ReactNode } from "react";
import { Badge } from "@/components/ui/badge";
import { Card, CardHeader } from "@/components/ui/card";
import { formatDateTime } from "@/lib/format";
import { GROUP_LABEL, words, type Checks, type FindingDetail, type ResolutionDetail } from "@/lib/website";
import { CHECKS_MISSING, CrawlFrame, FINDING_MISSING, crawlHref } from "./crawl-frame";
import { useZq } from "./hooks";
import { EvidenceList, SeverityBadge, ZqView } from "./ui";

const PREVIOUS: Record<string, string> = {
  passed: "it passed in the previous crawl",
  not_checked: "it could not be checked in the previous crawl",
  not_applicable: "the rule did not apply to it in the previous crawl",
  reported: "it was part of another finding of this rule",
  not_seen: "the previous crawl did not reach it",
  unknown: "what it was before is not known",
};

/** A finding of this crawl, or one of the previous crawl that is gone, with everything stored about it. */
export function EvidenceView({ siteId, crawlId, id, gone }: { siteId: string; crawlId: string; id: string; gone?: boolean }) {
  return (
    <CrawlFrame
      siteId={siteId}
      crawlId={crawlId}
      title={gone ? "Finding that is gone" : "Finding"}
      description="The rule, the page and the values the check observed, as stored when the crawl was checked."
    >
      {() => (gone ? <GoneDetail crawlId={crawlId} id={id} /> : <FindingDetailView siteId={siteId} crawlId={crawlId} id={id} />)}
    </CrawlFrame>
  );
}

function FindingDetailView({ siteId, crawlId, id }: { siteId: string; crawlId: string; id: string }) {
  const finding = useZq<FindingDetail>(`/crawls/${crawlId}/checks/findings/${encodeURIComponent(id)}`);
  const checks = useZq<Checks>(`/crawls/${crawlId}/checks`);
  return (
    <ZqView query={finding} label="the finding" missing={FINDING_MISSING}>
      {(f) => (
        <div className="grid gap-5 xl:grid-cols-3">
          <Card className="xl:col-span-2">
            <CardHeader title={f.title ?? f.ruleId} description={f.rule?.counts}>
              <SeverityBadge severity={f.severity} />
              <Badge tone={f.kind === "error" ? "critical" : "caution"}>{f.kind === "error" ? "Error" : "Warning"}</Badge>
            </CardHeader>
            <div className="space-y-5 px-5 pb-5">
              <dl className="grid gap-x-6 gap-y-2 text-[0.8125rem] sm:grid-cols-[minmax(9rem,max-content)_1fr]">
                <Row label="Affected">
                  {f.url ? (
                    <Link href={`${crawlHref(siteId, crawlId, "/pages")}?url=${encodeURIComponent(f.url)}`} className="break-all text-cobalt-deep hover:underline">
                      {f.url}
                    </Link>
                  ) : (
                    `${words(f.subject)} (several pages)`
                  )}
                </Row>
                <Row label="Rule">
                  <span className="font-mono">{f.ruleId}</span> · {GROUP_LABEL[f.group ?? ""] ?? words(f.group)}
                  {f.rule?.siteWide && " · compares the whole site"}
                </Row>
                <Row label="Change">
                  {f.change === "new" && `New: ${PREVIOUS[f.previousOutcome ?? "unknown"] ?? words(f.previousOutcome)}.`}
                  {f.change === "persisting" && "Also reported by the previous crawl, unchanged."}
                  {f.change === "changed" && "Also reported by the previous crawl, with different values."}
                  {!f.change && "Not compared: there is no earlier checked crawl."}
                </Row>
                <Row label="First seen">{f.firstSeen.at ? formatDateTime(f.firstSeen.at) : "Not known"}</Row>
                <Row label="Detected">
                  {checks.data?.run ? `${formatDateTime(checks.data.run.finishedAt)}, rule set ${checks.data.run.rulesetVersion}` : "When this crawl was checked"}
                </Row>
                <Row label="Reference">
                  <span className="font-mono text-xs">
                    Finding {f.id} · crawl {crawlId}
                    {checks.data?.run && ` · run ${checks.data.run.id}`}
                  </span>
                </Row>
              </dl>
              <section>
                <h3 className="mb-2 font-semibold text-ink">Evidence observed</h3>
                <EvidenceList evidence={f.evidence} />
              </section>
              {f.changeDetail && Object.keys(f.changeDetail).length > 0 && (
                <section>
                  <h3 className="mb-2 font-semibold text-ink">What changed since the previous crawl</h3>
                  <EvidenceList evidence={f.changeDetail} />
                </section>
              )}
            </div>
          </Card>
          <RuleCard rule={f.rule} />
        </div>
      )}
    </ZqView>
  );
}

const GONE: Record<string, string> = {
  resolved: "Resolved: the rule checked it again in this crawl and it passed.",
  not_rechecked: "Not checked again in this crawl, so whether it is fixed is not known.",
  no_longer_applies: "The rule no longer applies to it: for example it now redirects, is excluded or no longer has what the rule is about.",
  superseded: "It is now part of another finding of the same rule.",
  undetermined: "This cannot be determined from the data that is left.",
};

function GoneDetail({ crawlId, id }: { crawlId: string; id: string }) {
  const gone = useZq<ResolutionDetail>(`/crawls/${crawlId}/checks/resolutions/${encodeURIComponent(id)}`);
  return (
    <ZqView query={gone} label="the finding" missing={CHECKS_MISSING}>
      {(r) => (
        <div className="grid gap-5 xl:grid-cols-3">
          <Card className="xl:col-span-2">
            <CardHeader title={r.title ?? r.ruleId} description="Reported by the previous crawl, not by this one.">
              <SeverityBadge severity={r.severity} />
            </CardHeader>
            <div className="space-y-5 px-5 pb-5">
              <p className="rounded-md bg-sunken px-3 py-2 text-[0.8125rem] text-ink">
                {GONE[r.state] ?? words(r.state)}
                {r.reason && <span className="block text-xs text-ink-muted">Reason: {words(r.reason)}</span>}
              </p>
              <dl className="grid gap-x-6 gap-y-2 text-[0.8125rem] sm:grid-cols-[minmax(9rem,max-content)_1fr]">
                <Row label="Affected">{r.url ? <span className="break-all">{r.url}</span> : `${words(r.subject)} (several pages)`}</Row>
                <Row label="Rule"><span className="font-mono">{r.ruleId}</span></Row>
                <Row label="First seen">{r.firstSeen.at ? formatDateTime(r.firstSeen.at) : "Not known"}</Row>
                <Row label="Reference">
                  <span className="font-mono text-xs">
                    Gone finding {r.id} · previous crawl {r.previousCrawlId ?? "not recorded"}
                  </span>
                </Row>
              </dl>
              <section>
                <h3 className="mb-2 font-semibold text-ink">Evidence from the previous crawl</h3>
                <EvidenceList evidence={r.evidence} />
              </section>
            </div>
          </Card>
          <RuleCard rule={r.rule} />
        </div>
      )}
    </ZqView>
  );
}

function RuleCard({ rule }: { rule: { why: string; detection: string; fix: string; limits: string } | null }) {
  return (
    <Card>
      <CardHeader title="About this rule" />
      <div className="space-y-3 px-5 pb-5 text-[0.8125rem]">
        {rule ? (
          <>
            <Part title="Why it matters">{rule.why}</Part>
            <Part title="How to fix it">{rule.fix}</Part>
            <Part title="How it is detected">{rule.detection}</Part>
            <Part title="Limits">{rule.limits}</Part>
          </>
        ) : (
          <p className="text-ink-muted">This rule is no longer in the rule set, so its description is not available.</p>
        )}
      </div>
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

function Part({ title, children }: { title: string; children: ReactNode }) {
  return (
    <div>
      <p className="font-medium text-ink">{title}</p>
      <p className="text-ink-soft">{children}</p>
    </div>
  );
}
