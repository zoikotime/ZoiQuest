"use client";

import { Search } from "lucide-react";
import Link from "next/link";
import { usePathname, useRouter, useSearchParams } from "next/navigation";
import { useState } from "react";
import { Badge } from "@/components/ui/badge";
import { Card, CardHeader } from "@/components/ui/card";
import { Select } from "@/components/ui/select";
import { formatDateTime, formatNumber, formatPercent } from "@/lib/format";
import { cn } from "@/lib/utils";
import {
  GROUP_LABEL,
  PATTERN_KIND,
  SEVERITIES,
  pathOf,
  query,
  words,
  type FindingList,
  type Pattern,
  type PatternList,
  type Recommendation,
  type ResolutionList,
} from "@/lib/website";
import { Opportunities } from "./analysis-view";
import { CHECKS_MISSING, CrawlFrame, crawlHref } from "./crawl-frame";
import { useZq } from "./hooks";
import { CursorPager, SeverityBadge, TextLink, ZqView, inputClass, useCursor } from "./ui";

const VIEWS = [
  { id: "recommendations", label: "Recommendations" },
  { id: "findings", label: "All findings" },
  { id: "resolved", label: "Gone since the previous crawl" },
] as const;
type View = (typeof VIEWS)[number]["id"];

export function IssuesView({ siteId, crawlId }: { siteId: string; crawlId: string }) {
  const params = useSearchParams();
  const router = useRouter();
  const pathname = usePathname();
  const view = (VIEWS.find((v) => v.id === params.get("view"))?.id ?? "recommendations") as View;
  const setView = (next: View) => router.replace(`${pathname}?view=${next}`, { scroll: false });
  return (
    <CrawlFrame
      siteId={siteId}
      crawlId={crawlId}
      title="Issues & recommendations"
      description="What to fix, in order, with the pages affected and the evidence behind each finding."
    >
      {() => (
        <>
          <div role="tablist" aria-label="Issue lists" className="flex flex-wrap gap-2">
            {VIEWS.map((v) => (
              <button
                key={v.id}
                type="button"
                role="tab"
                aria-selected={view === v.id}
                onClick={() => setView(v.id)}
                className={cn(
                  "rounded-md border px-3 py-1.5 text-sm font-medium",
                  view === v.id ? "border-cobalt bg-cobalt-wash text-cobalt-deep" : "border-line-strong bg-surface text-ink-soft hover:bg-sunken",
                )}
              >
                {v.label}
              </button>
            ))}
          </div>
          {view === "recommendations" && (
            <>
              <Causes siteId={siteId} crawlId={crawlId} />
              <Recommendations siteId={siteId} crawlId={crawlId} />
              <Opportunities siteId={siteId} crawlId={crawlId} />
            </>
          )}
          {view === "findings" && <Findings siteId={siteId} crawlId={crawlId} initialSeverity={params.get("severity")} initialRule={params.get("rule")} />}
          {view === "resolved" && <Resolved siteId={siteId} crawlId={crawlId} />}
        </>
      )}
    </CrawlFrame>
  );
}

const ALL = "all";
const severityOptions = [{ value: ALL, label: "All" }, ...SEVERITIES.map((s) => ({ value: s, label: words(s) }))];
const groupOptions = [{ value: ALL, label: "All" }, ...Object.entries(GROUP_LABEL).map(([value, label]) => ({ value, label }))];

/** What a pattern is about, in a few words: the section, the shared item, or nearly every page. */
function causeTarget(p: Pattern) {
  if (p.kind === "section" && p.value) return `under ${p.value}`;
  if (p.kind === "shared_value" && p.value) return /^https?:\/\//.test(p.value) ? pathOf(p.value) : `“${p.value}”`;
  return null;
}

function CauseText({ cause }: { cause: Pattern }) {
  const target = causeTarget(cause);
  return (
    <>
      <p className="font-medium text-ink">
        {PATTERN_KIND[cause.kind]}
        {target && <span className="font-normal wrap-anywhere">: {target}</span>}
        <span className="font-normal text-ink-soft"> · {formatNumber(cause.pages)} of {formatNumber(cause.outOf)} ({formatPercent(cause.share, 0)})</span>
      </p>
      <p className="text-ink-soft">{cause.explanation}</p>
      <p className="text-xs text-ink-muted wrap-anywhere">
        Inferred from the findings&apos; counts. For example: {cause.examples.map((e) => pathOf(e.url)).join(", ")}.
      </p>
    </>
  );
}

/** Recurring causes across the crawl's findings: where one fix may remove many findings. */
function Causes({ siteId, crawlId }: { siteId: string; crawlId: string }) {
  const list = useZq<PatternList>(`/crawls/${crawlId}/checks/patterns`);
  return (
    <Card>
      <CardHeader
        title="Recurring causes"
        description="Issues that repeat across pages: on nearly every page, in one section, or with the same image, link, heading or robots.txt rule. Fixing the shared cause may fix every page at once."
      />
      <div className="border-t border-line">
        <ZqView query={list} label="the recurring causes" missing={CHECKS_MISSING}>
          {(data) =>
            data.items.length === 0 ? (
              <p className="px-5 py-6 text-center text-ink-soft">No issue repeats on enough pages to point to a shared cause.</p>
            ) : (
              <ul className="divide-y divide-line">
                {data.items.slice(0, 10).map((p) => (
                  <li key={p.id} className="px-5 py-3 text-[0.8125rem]">
                    <div className="flex flex-wrap items-start justify-between gap-2">
                      <TextLink href={`${crawlHref(siteId, crawlId, "/issues")}?view=findings&rule=${encodeURIComponent(p.ruleId)}`}>{p.ruleTitle}</TextLink>
                      <SeverityBadge severity={p.severity} />
                    </div>
                    <div className="mt-1">
                      <CauseText cause={p} />
                    </div>
                  </li>
                ))}
                {data.items.length > 10 && (
                  <li className="px-5 py-3 text-[0.8125rem] text-ink-soft">
                    {formatNumber(data.items.length - 10)} more are shown with their recommendations below.
                  </li>
                )}
              </ul>
            )
          }
        </ZqView>
      </div>
    </Card>
  );
}

function Recommendations({ siteId, crawlId }: { siteId: string; crawlId: string }) {
  const [severity, setSeverity] = useState(ALL);
  const [group, setGroup] = useState(ALL);
  const list = useZq<{ total: number; items: Recommendation[] }>(
    `/crawls/${crawlId}/recommendations${query({ severity: severity === ALL ? null : severity, group: group === ALL ? null : group })}`,
  );
  return (
    <Card>
      <CardHeader title="Recommendations" description="One per rule that found issues. Each says what is wrong, where, why it matters and how to fix it.">
        <Select label="Severity" value={severity} options={severityOptions} onChange={setSeverity} className="h-8" />
        <Select label="Area" value={group} options={groupOptions} onChange={setGroup} className="h-8" />
      </CardHeader>
      <div className="border-t border-line">
        <ZqView query={list} label="the recommendations" missing={CHECKS_MISSING}>
          {(data) =>
            data.items.length === 0 ? (
              <p className="px-5 py-8 text-center text-ink-soft">
                {severity === ALL && group === ALL
                  ? "No rule found an issue on the pages it could judge."
                  : "No recommendation matches these filters."}
              </p>
            ) : (
              <ol className="divide-y divide-line">
                {data.items.map((r) => (
                  <li key={r.ruleId} className="px-5 py-4">
                    <div className="flex flex-wrap items-start justify-between gap-3">
                      <div className="min-w-0">
                        <p className="text-xs text-ink-muted">
                          Priority {r.priority} · {GROUP_LABEL[r.group] ?? words(r.group)} · <span className="font-mono">{r.ruleId}</span>
                        </p>
                        <h3 className="mt-0.5 font-semibold text-ink">{r.title}</h3>
                      </div>
                      <span className="flex flex-wrap gap-1.5">
                        <SeverityBadge severity={r.severity} />
                        <Badge tone={r.confidence === "confirmed" ? "info" : "neutral"}>
                          {r.confidence === "confirmed" ? "Confirmed" : "Likely"}
                        </Badge>
                        {r.newFindings > 0 && <Badge tone="caution">{formatNumber(r.newFindings)} new</Badge>}
                      </span>
                    </div>
                    <p className="mt-2 text-[0.8125rem] text-ink-soft">
                      {formatNumber(r.findings)} {r.findings === 1 ? "finding" : "findings"}, affecting {formatNumber(r.affected)}
                      {r.judged > 0 && ` of ${formatNumber(r.judged)} judged (${formatPercent(r.affectedShare, 0)})`}
                      {r.notChecked > 0 && `; ${formatNumber(r.notChecked)} could not be checked`}.
                    </p>
                    <dl className="mt-3 grid gap-3 text-[0.8125rem] lg:grid-cols-2">
                      <div>
                        <dt className="font-medium text-ink">Why it matters</dt>
                        <dd className="text-ink-soft">{r.why}</dd>
                      </div>
                      <div>
                        <dt className="font-medium text-ink">How to fix it</dt>
                        <dd className="text-ink-soft">{r.how}</dd>
                      </div>
                      <div>
                        <dt className="font-medium text-ink">How it is detected</dt>
                        <dd className="text-ink-soft">{r.detection}</dd>
                      </div>
                      <div>
                        <dt className="font-medium text-ink">Limits</dt>
                        <dd className="text-ink-soft">{r.limits}</dd>
                      </div>
                    </dl>
                    {r.causes && r.causes.length > 0 && (
                      <div className="mt-3 rounded-md bg-sunken px-3 py-2 text-[0.8125rem]">
                        <p className="text-xs font-medium tracking-wide text-ink-muted uppercase">Likely shared cause</p>
                        <ul className="mt-1 space-y-2">
                          {r.causes.map((c) => (
                            <li key={c.id}>
                              <CauseText cause={c} />
                            </li>
                          ))}
                        </ul>
                      </div>
                    )}
                    <div className="mt-3 text-[0.8125rem]">
                      <p className="font-medium text-ink">Evidence</p>
                      <ul aria-label={`Evidence for ${r.title}`} className="mt-1 space-y-1">
                        {r.examples.map((e) => (
                          <li key={e.findingId}>
                            <TextLink href={crawlHref(siteId, crawlId, `/issues/${e.findingId}`)}>
                              {e.url ? pathOf(e.url) : words(e.subject)}
                            </TextLink>
                          </li>
                        ))}
                      </ul>
                      {r.findings > r.examples.length && (
                        <p className="mt-1">
                          <TextLink href={`${crawlHref(siteId, crawlId, "/issues")}?view=findings&rule=${encodeURIComponent(r.ruleId)}`}>
                            All {formatNumber(r.findings)} findings of this rule
                          </TextLink>
                        </p>
                      )}
                    </div>
                  </li>
                ))}
              </ol>
            )
          }
        </ZqView>
      </div>
    </Card>
  );
}

const CHANGE_LABEL: Record<string, string> = { new: "New", persisting: "Persisting", changed: "Changed" };
const changeOptions = [{ value: ALL, label: "All" }, ...Object.entries(CHANGE_LABEL).map(([value, label]) => ({ value, label }))];

function Findings({
  siteId,
  crawlId,
  initialSeverity,
  initialRule,
}: {
  siteId: string;
  crawlId: string;
  initialSeverity: string | null;
  initialRule: string | null;
}) {
  const [severity, setSeverity] = useState(initialSeverity && SEVERITIES.includes(initialSeverity as never) ? initialSeverity : ALL);
  const [group, setGroup] = useState(ALL);
  const [change, setChange] = useState(ALL);
  const [rule, setRule] = useState(initialRule);
  const [text, setText] = useState("");
  const [urlContains, setUrlContains] = useState("");
  const pages = useCursor();
  const list = useZq<FindingList>(
    `/crawls/${crawlId}/checks/findings${query({
      severity: severity === ALL ? null : severity,
      group: group === ALL ? null : group,
      change: change === ALL ? null : change,
      rule,
      urlContains: urlContains || null,
      cursor: pages.cursor,
      limit: 50,
    })}`,
  );
  const filter = (apply: () => void) => {
    apply();
    pages.reset();
  };
  return (
    <Card>
      <CardHeader title="All findings" description="Every finding of this crawl's checks, 50 at a time.">
        <Select label="Severity" value={severity} options={severityOptions} onChange={(v) => filter(() => setSeverity(v))} className="h-8" />
        <Select label="Area" value={group} options={groupOptions} onChange={(v) => filter(() => setGroup(v))} className="h-8" />
        <Select label="Change" value={change} options={changeOptions} onChange={(v) => filter(() => setChange(v))} className="h-8" />
        <form
          role="search"
          onSubmit={(event) => {
            event.preventDefault();
            filter(() => setUrlContains(text.trim()));
          }}
          className="relative"
        >
          <label className="sr-only" htmlFor="finding-url">Address contains</label>
          <Search className="pointer-events-none absolute start-2.5 top-2 size-4 text-ink-muted" aria-hidden />
          <input id="finding-url" type="search" value={text} onChange={(e) => setText(e.target.value)} placeholder="Address contains" className={cn(inputClass, "h-8 w-48 ps-8 text-[0.8125rem]")} />
        </form>
      </CardHeader>
      {rule && (
        <p className="flex flex-wrap items-center gap-2 px-5 pb-3 text-[0.8125rem] text-ink-soft">
          Rule <span className="font-mono">{rule}</span> only.
          <button type="button" className="text-cobalt-deep underline" onClick={() => filter(() => setRule(null))}>
            Show every rule
          </button>
        </p>
      )}
      <ZqView query={list} label="the findings" missing={CHECKS_MISSING}>
        {(data) => (
          <>
            {data.items.length === 0 ? (
              <p className="border-t border-line px-5 py-8 text-center text-ink-soft">No finding matches these filters.</p>
            ) : (
              <div className="overflow-x-auto border-t border-line" role="region" aria-label="Findings" tabIndex={0}>
                <table className="w-full text-[0.8125rem]">
                  <thead className="bg-sunken text-ink-soft">
                    <tr>
                      <th scope="col" className="h-9 px-2.5 ps-5 text-start font-medium">Finding</th>
                      <th scope="col" className="px-2.5 text-start font-medium">Affected</th>
                      <th scope="col" className="px-2.5 text-start font-medium">Severity</th>
                      <th scope="col" className="px-2.5 text-start font-medium">Change</th>
                      <th scope="col" className="px-2.5 pe-5 text-start font-medium">First seen</th>
                    </tr>
                  </thead>
                  <tbody>
                    {data.items.map((f) => (
                      <tr key={f.id} className="border-t border-line align-top hover:bg-sunken/60">
                        <th scope="row" className="px-2.5 py-2.5 ps-5 text-start font-medium">
                          <Link href={crawlHref(siteId, crawlId, `/issues/${f.id}`)} className="text-cobalt-deep hover:underline">
                            {f.title ?? f.ruleId}
                          </Link>
                          <span className="block text-xs font-normal text-ink-muted">{f.kind === "error" ? "Error" : "Warning"}</span>
                        </th>
                        <td className="max-w-md px-2.5 py-2.5 break-all">{f.url ? pathOf(f.url) : words(f.subject)}</td>
                        <td className="px-2.5 py-2.5"><SeverityBadge severity={f.severity} /></td>
                        <td className="px-2.5 py-2.5">{f.change ? CHANGE_LABEL[f.change] ?? words(f.change) : <span className="text-ink-muted">Not compared</span>}</td>
                        <td className="px-2.5 py-2.5 pe-5 whitespace-nowrap">{f.firstSeen.at ? formatDateTime(f.firstSeen.at) : <span className="text-ink-muted">Not known</span>}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
            <CursorPager label="Findings" page={pages.page} nextCursor={data.nextCursor} onNext={pages.next} onPrevious={pages.previous} total={data.total} shown={data.items.length} />
          </>
        )}
      </ZqView>
    </Card>
  );
}

/** Why a finding of the previous crawl is gone. Nothing is resolved by absence alone. */
const STATE_LABEL: Record<string, string> = {
  resolved: "Resolved: checked again and passed",
  not_rechecked: "Not checked again, so not known",
  no_longer_applies: "The rule no longer applies",
  superseded: "Now part of another finding",
  undetermined: "Cannot be determined",
};
const stateOptions = [{ value: ALL, label: "All" }, ...Object.entries(STATE_LABEL).map(([value, label]) => ({ value, label }))];

function Resolved({ siteId, crawlId }: { siteId: string; crawlId: string }) {
  const [state, setState] = useState(ALL);
  const pages = useCursor();
  const list = useZq<ResolutionList>(
    `/crawls/${crawlId}/checks/resolutions${query({ state: state === ALL ? null : state, cursor: pages.cursor, limit: 50 })}`,
  );
  return (
    <Card>
      <CardHeader
        title="Gone since the previous crawl"
        description="Findings of the previous crawl that this one did not report, and why. Only a finding the rule judged again counts as resolved."
      >
        <Select
          label="Reason"
          value={state}
          options={stateOptions}
          onChange={(v) => {
            setState(v);
            pages.reset();
          }}
          className="h-8"
        />
      </CardHeader>
      <ZqView query={list} label="the findings that are gone" missing={CHECKS_MISSING}>
        {(data) => (
          <>
            {!data.comparedCrawlId ? (
              <p className="border-t border-line px-5 py-8 text-center text-ink-soft">This is the first checked crawl of this site, so nothing is compared.</p>
            ) : data.items.length === 0 ? (
              <p className="border-t border-line px-5 py-8 text-center text-ink-soft">No finding of the previous crawl is gone{state === ALL ? "" : " for this reason"}.</p>
            ) : (
              <div className="overflow-x-auto border-t border-line" role="region" aria-label="Findings that are gone" tabIndex={0}>
                <table className="w-full text-[0.8125rem]">
                  <thead className="bg-sunken text-ink-soft">
                    <tr>
                      <th scope="col" className="h-9 px-2.5 ps-5 text-start font-medium">Finding</th>
                      <th scope="col" className="px-2.5 text-start font-medium">Affected</th>
                      <th scope="col" className="px-2.5 text-start font-medium">Severity</th>
                      <th scope="col" className="px-2.5 pe-5 text-start font-medium">Why it is gone</th>
                    </tr>
                  </thead>
                  <tbody>
                    {data.items.map((r) => (
                      <tr key={r.id} className="border-t border-line align-top hover:bg-sunken/60">
                        <th scope="row" className="px-2.5 py-2.5 ps-5 text-start font-medium">
                          <Link href={crawlHref(siteId, crawlId, `/resolved/${r.id}`)} className="text-cobalt-deep hover:underline">
                            {r.title ?? r.ruleId}
                          </Link>
                        </th>
                        <td className="max-w-md px-2.5 py-2.5 break-all">{r.url ? pathOf(r.url) : words(r.subject)}</td>
                        <td className="px-2.5 py-2.5"><SeverityBadge severity={r.severity} /></td>
                        <td className="px-2.5 py-2.5 pe-5">
                          {STATE_LABEL[r.state] ?? words(r.state)}
                          {r.reason && <span className="block text-xs text-ink-muted">{words(r.reason)}</span>}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
            <CursorPager label="Findings that are gone" page={pages.page} nextCursor={data.nextCursor} onNext={pages.next} onPrevious={pages.previous} total={data.total} shown={data.items.length} />
          </>
        )}
      </ZqView>
    </Card>
  );
}
