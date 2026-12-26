"use client";

import { ChevronRight } from "lucide-react";
import Link from "next/link";
import type { ReactNode } from "react";
import { Badge } from "@/components/ui/badge";
import { Card, CardHeader } from "@/components/ui/card";
import { formatDateTime } from "@/lib/format";
import { GROUP_LABEL, subjectText, userEvidence, words, type Checks, type FindingDetail, type ResolutionDetail } from "@/lib/website";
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
      title={gone ? "Issue that is gone" : "Issue"} detail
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
            <CardHeader title={f.title ?? words(f.ruleId.split(".").pop())} description={GROUP_LABEL[f.group ?? ""] ?? words(f.group)}>
              <SeverityBadge severity={f.severity} />
              {f.kind === "warning" && <Badge tone="caution">Likely issue: check before changing</Badge>}
            </CardHeader>
            <div className="space-y-5 px-5 pb-5">
              <dl className="grid gap-x-6 gap-y-2 text-[0.8125rem] sm:grid-cols-[minmax(9rem,max-content)_1fr]">
                <Row label={f.url ? "Page" : "Applies to"}>
                  {f.url ? (
                    <Link href={`${crawlHref(siteId, crawlId, "/pages")}?url=${encodeURIComponent(f.url)}`} className="break-all text-cobalt-deep hover:underline">
                      {f.url}
                    </Link>
                  ) : (
                    subjectText(f.subject)
                  )}
                </Row>
                {f.change && (
                  <Row label="Since the last crawl">
                    {f.change === "new" && `New: ${PREVIOUS[f.previousOutcome ?? "unknown"] ?? words(f.previousOutcome)}.`}
                    {f.change === "persisting" && "Still there, unchanged."}
                    {f.change === "changed" && "Still there, with different values."}
                  </Row>
                )}
                {f.firstSeen.at && <Row label="First seen">{formatDateTime(f.firstSeen.at)}</Row>}
                {checks.data?.run && <Row label="Checked">{formatDateTime(checks.data.run.finishedAt)}</Row>}
              </dl>
              <section>
                <h3 className="mb-2 font-semibold text-ink">What the crawl found</h3>
                <EvidenceList evidence={userEvidence(f.evidence)} />
              </section>
              {f.changeDetail && Object.keys(f.changeDetail).length > 0 && (
                <section>
                  <h3 className="mb-2 font-semibold text-ink">What changed since the previous crawl</h3>
                  <EvidenceList evidence={userEvidence(f.changeDetail)} />
                </section>
              )}
              <TechnicalDetails values={{ finding: f.id, rule: f.ruleId, evidence: f.evidence, ...(f.changeDetail && { changeDetail: f.changeDetail }) }} />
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
            <CardHeader title={r.title ?? words(r.ruleId.split(".").pop())} description="Found by the last crawl, not by this one.">
              <SeverityBadge severity={r.severity} />
            </CardHeader>
            <div className="space-y-5 px-5 pb-5">
              <p className="rounded-md bg-sunken px-3 py-2 text-[0.8125rem] text-ink">
                {GONE[r.state] ?? words(r.state)}
                {r.reason && <span className="block text-xs text-ink-muted">Reason: {words(r.reason)}</span>}
              </p>
              <dl className="grid gap-x-6 gap-y-2 text-[0.8125rem] sm:grid-cols-[minmax(9rem,max-content)_1fr]">
                <Row label={r.url ? "Page" : "Applies to"}>{r.url ? <span className="break-all">{r.url}</span> : subjectText(r.subject)}</Row>
                {r.firstSeen.at && <Row label="First seen">{formatDateTime(r.firstSeen.at)}</Row>}
              </dl>
              <section>
                <h3 className="mb-2 font-semibold text-ink">Evidence from the previous crawl</h3>
                <EvidenceList evidence={userEvidence(r.evidence)} />
              </section>
              <TechnicalDetails values={{ finding: r.id, rule: r.ruleId, evidence: r.evidence }} />
            </div>
          </Card>
          <RuleCard rule={r.rule} />
        </div>
      )}
    </ZqView>
  );
}

/** The stored evidence exactly as recorded, with its record numbers, for whoever needs to trace it. */
function TechnicalDetails({ values }: { values: Record<string, unknown> }) {
  return (
    <details className="group text-[0.8125rem] text-ink-muted">
      <summary className="inline-flex min-h-6 cursor-pointer items-center gap-1 hover:text-ink">
        <ChevronRight className="size-3.5 transition-transform group-open:rotate-90" aria-hidden /> Technical details
      </summary>
      <pre className="mt-2 max-h-96 overflow-auto rounded-md bg-sunken p-3 text-xs break-all whitespace-pre-wrap text-ink-soft">
        {JSON.stringify(values, null, 2)}
      </pre>
    </details>
  );
}

function RuleCard({ rule }: { rule: { why: string; detection: string; fix: string; limits: string } | null }) {
  return (
    <Card>
      <CardHeader title="About this issue" />
      <div className="space-y-3 px-5 pb-5 text-[0.8125rem]">
        {rule ? (
          <>
            <Part title="What to do">{rule.fix}</Part>
            <Part title="Why it matters">{rule.why}</Part>
            <Part title="How we checked">{rule.detection}</Part>
            <Part title="Limits">{rule.limits}</Part>
          </>
        ) : (
          <p className="text-ink-muted">This check is no longer used, so its description is not available.</p>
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
