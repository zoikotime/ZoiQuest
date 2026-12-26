"use client";

import { Search } from "lucide-react";
import Link from "next/link";
import { usePathname, useRouter, useSearchParams } from "next/navigation";
import { useState } from "react";
import { Card, CardHeader } from "@/components/ui/card";
import { Select } from "@/components/ui/select";
import { formatDate } from "@/lib/format";
import { cn } from "@/lib/utils";
import {
  GROUP_LABEL,
  SEVERITIES,
  fixesText,
  pathOf,
  query,
  subjectText,
  words,
  type FindingList,
  type Recommendation,
  type ResolutionList,
} from "@/lib/website";
import { Opportunities } from "./analysis-view";
import { CHECKS_MISSING, CrawlFrame, crawlHref } from "./crawl-frame";
import { useZq } from "./hooks";
import { RecommendationCard, SeverityFilter } from "./recommendations";
import { CursorPager, Dash, SeverityBadge, ZqView, inputClass, useCursor } from "./ui";

const VIEWS = [
  { id: "recommendations", label: "What to fix" },
  { id: "findings", label: "Every issue" },
  { id: "resolved", label: "Gone since the last crawl" },
] as const;
type View = (typeof VIEWS)[number]["id"];

export function IssuesView({ siteId, crawlId }: { siteId: string; crawlId: string }) {
  const params = useSearchParams();
  const router = useRouter();
  const pathname = usePathname();
  const view = (VIEWS.find((v) => v.id === params.get("view"))?.id ?? "recommendations") as View;
  const setView = (next: View) => router.replace(`${pathname}?view=${next}`, { scroll: false });
  return (
    <CrawlFrame siteId={siteId} crawlId={crawlId} title="Issues">
      {() => (
        <>
          <div role="tablist" aria-label="Issue lists" className="inline-flex w-fit flex-wrap gap-1 rounded-lg bg-sunken p-1">
            {VIEWS.map((v) => (
              <button
                key={v.id}
                type="button"
                role="tab"
                aria-selected={view === v.id}
                onClick={() => setView(v.id)}
                className={cn(
                  "rounded-md px-3 py-1.5 text-sm font-medium",
                  view === v.id ? "bg-surface text-ink shadow-card" : "text-ink-soft hover:text-ink",
                )}
              >
                {v.label}
              </button>
            ))}
          </div>
          {view === "recommendations" && (
            <>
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

function Recommendations({ siteId, crawlId }: { siteId: string; crawlId: string }) {
  const [severity, setSeverity] = useState(ALL);
  const list = useZq<{ total: number; items: Recommendation[] }>(`/crawls/${crawlId}/recommendations`);
  return (
    <Card>
      <ZqView query={list} label="the recommendations" missing={CHECKS_MISSING}>
        {(data) => {
          const counts: Record<string, number> = { all: data.items.length };
          for (const r of data.items) counts[r.severity] = (counts[r.severity] ?? 0) + 1;
          const shown = severity === ALL ? data.items : data.items.filter((r) => r.severity === severity);
          return (
            <>
              <CardHeader title={fixesText(data.items)} description="Most important first. Each says what to do and where.">
                {data.items.length > 0 && <SeverityFilter value={severity} counts={counts} onChange={setSeverity} />}
              </CardHeader>
              {shown.length === 0 ? (
                <p className="border-t border-line px-5 py-8 text-center text-ink-soft">
                  {data.items.length === 0 ? "No issues were found on the pages checked." : "No issue of this severity."}
                </p>
              ) : (
                <ol className="divide-y divide-line border-t border-line">
                  {shown.map((r) => (
                    <li key={r.ruleId}>
                      <RecommendationCard siteId={siteId} crawlId={crawlId} r={r} />
                    </li>
                  ))}
                </ol>
              )}
            </>
          );
        }}
      </ZqView>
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
      <CardHeader title="Every issue" description="Each issue on each page, 50 at a time.">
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
          Showing one type of issue.
          <button type="button" className="text-cobalt-deep underline" onClick={() => filter(() => setRule(null))}>
            Show every type
          </button>
        </p>
      )}
      <ZqView query={list} label="the findings" missing={CHECKS_MISSING}>
        {(data) => (
          <>
            {data.items.length === 0 ? (
              <p className="border-t border-line px-5 py-8 text-center text-ink-soft">No issue matches these filters.</p>
            ) : (
              <div className="overflow-x-auto border-t border-line" role="region" aria-label="Findings" tabIndex={0}>
                <table className="w-full text-[0.8125rem]">
                  <thead className="bg-sunken text-ink-soft">
                    <tr>
                      <th scope="col" className="h-9 px-2.5 ps-5 text-start font-medium">Issue</th>
                      <th scope="col" className="px-2.5 text-start font-medium">Page</th>
                      <th scope="col" className="px-2.5 text-start font-medium">Severity</th>
                      {data.items.some((f) => f.change) && <th scope="col" className="px-2.5 text-start font-medium">Since the last crawl</th>}
                      <th scope="col" className="px-2.5 pe-5 text-start font-medium">First seen</th>
                    </tr>
                  </thead>
                  <tbody>
                    {data.items.map((f) => (
                      <tr key={f.id} className="border-t border-line align-top hover:bg-sunken/60">
                        <th scope="row" className="px-2.5 py-2.5 ps-5 text-start font-medium">
                          <Link href={crawlHref(siteId, crawlId, `/issues/${f.id}`)} className="text-cobalt-deep hover:underline">
                            {f.title ?? words(f.ruleId.split(".").pop())}
                          </Link>
                          {f.kind === "warning" && <span className="block text-xs font-normal text-ink-muted">Likely issue: check before changing</span>}
                        </th>
                        <td className="max-w-md px-2.5 py-2.5 break-all">{f.url ? pathOf(f.url) : subjectText(f.subject)}</td>
                        <td className="px-2.5 py-2.5"><SeverityBadge severity={f.severity} /></td>
                        {data.items.some((x) => x.change) && <td className="px-2.5 py-2.5">{f.change ? CHANGE_LABEL[f.change] ?? words(f.change) : <Dash label="Not compared" />}</td>}
                        <td className="px-2.5 py-2.5 pe-5 whitespace-nowrap">{f.firstSeen.at ? formatDate(f.firstSeen.at) : <Dash />}</td>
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
  resolved: "Fixed: checked again and passed",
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
        title="Gone since the last crawl"
        description="Issues the last crawl found that this one did not, and why. Only an issue checked again and passed counts as fixed."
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
              <p className="border-t border-line px-5 py-8 text-center text-ink-soft">This is the site&apos;s first crawl, so there is nothing to compare with.</p>
            ) : data.items.length === 0 ? (
              <p className="border-t border-line px-5 py-8 text-center text-ink-soft">No issue of the last crawl is gone{state === ALL ? "" : " for this reason"}.</p>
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
                            {r.title ?? words(r.ruleId.split(".").pop())}
                          </Link>
                        </th>
                        <td className="max-w-md px-2.5 py-2.5 break-all">{r.url ? pathOf(r.url) : subjectText(r.subject)}</td>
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
