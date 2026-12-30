"use client";

import { Lightbulb, Plus } from "lucide-react";
import Link from "next/link";
import { useState, type ReactNode } from "react";
import { Button } from "@/components/ui/button";
import { Card, CardHeader } from "@/components/ui/card";
import { Drawer } from "@/components/ui/overlay";
import { ActionResult, EvidenceList } from "@/features/website/ui";
import { formatCount, formatDateTime, formatNumber } from "@/lib/format";
import {
  EVIDENCE_CLASS,
  OPPORTUNITY_KIND,
  OPPORTUNITY_STATUS,
  actionWords,
  evidenceFacts,
  many,
  opportunityLabel,
  opportunitySize,
  periodText,
  readableDates,
  ruleWords,
  type AddResult,
  type Opportunity,
  type OpportunityList,
  type OpportunityRun,
} from "@/lib/search";
import { cn } from "@/lib/utils";
import { query } from "@/lib/website";
import { OffsetPager } from "./data-table";
import { ExportMenu } from "./export-menu";
import { SearchFrame } from "./frame";
import { useAddress, useExport, useProjectPath, useProjectQuery, useSearchAction, useSteady } from "./hooks";
import { ActiveFilters, ChangeLog, Choice, Details, EmptyNote, EvidenceBadge, FILTER, Fact, Facts, Field, Notice, SearchView, StatusBadge, TextInput, ViewTabs, Welcome } from "./ui";

const PAGE = 25;
const STATUSES = ["open", "accepted", "dismissed", "resolved", "all"] as const;
type Status = (typeof STATUSES)[number];
/** An empty tab says what puts something in it. */
const EMPTY: Record<Status, { title: string; text: string }> = {
  open: { title: "Nothing left to review", text: "Look again after you add keywords, import a file or change your pages." },
  accepted: { title: "You are not working on any yet", text: "Open an opportunity and choose “Work on it” to keep it here." },
  dismissed: { title: "Nothing dismissed", text: "Opportunities you dismiss wait here. You can bring them back at any time." },
  resolved: { title: "Nothing here yet", text: "When ZoiQuest looks again and no longer finds an opportunity, it moves here." },
  all: { title: "No opportunities", text: "Look again after you add keywords, import a file or change your pages." },
};

type Skipped = { rules: string[]; reason: string }[];

export function OpportunitiesView() {
  const address = useAddress();
  const path = useProjectPath();
  const run = useSearchAction<OpportunityRun>();
  const exports = useExport();
  const [offset, setOffset] = useState(0);
  const status = STATUSES.find((s) => s === address.get("status")) ?? "open";
  const kind = Object.keys(OPPORTUNITY_KIND).find((k) => k === address.get("kind")) ?? "";
  const evidence = Object.keys(EVIDENCE_CLASS).find((e) => e === address.get("evidence")) ?? "";
  const filters = { status: status === "all" ? undefined : status, evidenceClass: evidence || undefined };
  const list = useSteady(useProjectQuery<OpportunityList>(`/opportunities${query({ ...filters, kind: kind || undefined, limit: PAGE, offset })}`));
  const open = address.get("opportunity");
  const show = (id: string | null) => address.set({ opportunity: id });
  const change = (next: Record<string, string | null>) => {
    address.set(next);
    setOffset(0);
  };
  const looked = Boolean(list.data?.lastRun);
  const look = (
    <Button variant="primary" disabled={run.isPending || !list.data} onClick={() => run.mutate({ path: path("/opportunities/runs") }, { onSuccess: () => setOffset(0) })}>
      <Lightbulb aria-hidden /> {run.isPending ? "Looking…" : looked ? "Look again" : "Find opportunities"}
    </Button>
  );
  return (
    <SearchFrame
      title="Opportunities"
      description="Places where a change may bring more visitors from search. Each one says what to do, why, and what it is based on."
      actions={
        <>
          {(list.data?.total ?? 0) > 0 && (
            // The file holds what the filters show.
            <ExportMenu onSave={(format) => exports.save("opportunities", format, { ...filters, opportunityKind: kind || undefined })} pending={exports.pending !== null} />
          )}
          {looked && look}
        </>
      }
    >
      <ActionResult error={run.error ?? exports.error} success={run.data && resultWords(run.data)} />
      <SearchView query={list} label="your opportunities">
        {(data) =>
          data.lastRun === null ? (
            <Welcome
              title="Find out where to start"
              text="ZoiQuest looks through your keywords, pages, imported files and Search Console figures for places where a change may bring more visitors."
              actions={look}
              parts={[
                { title: "Keywords without a page", text: "People search for them, and none of your pages is meant to answer them." },
                { title: "Close to page one", text: "Searches you are on the second page for. Needs Search Console." },
                { title: "Seen, but rarely clicked", text: "Searches where a better title may bring clicks. Needs Search Console." },
                { title: "Pages in each other's way", text: "The same keyword on several of your pages." },
              ]}
            />
          ) : (
            <>
              <Card>
                <CardHeader title="What could be better" description="The strongest evidence comes first, and the largest first within it. There is no made-up score." />
                <div className="flex flex-wrap items-center gap-2 px-5 pb-4">
                  <ViewTabs
                    label="Status"
                    value={status}
                    options={STATUSES.map((s) => ({ value: s, label: s === "all" ? "All" : OPPORTUNITY_STATUS[s], count: s === "all" ? undefined : (data.byStatus[s] ?? 0) }))}
                    onChange={(next) => change({ status: next === "open" ? null : next })}
                  />
                  <div className="flex max-w-full flex-wrap gap-2 max-sm:w-full md:ms-auto">
                    <Choice
                      aria-label="Kind"
                      value={kind}
                      onChange={(next) => change({ kind: next })}
                      empty="Any kind"
                      options={Object.entries(OPPORTUNITY_KIND).map(([value, { label }]) => ({ value, label: data.openByKind[value] ? `${label} (${formatNumber(data.openByKind[value])} to review)` : label }))}
                      className={cn(FILTER, "sm:max-w-56")}
                    />
                    <Choice
                      aria-label="Based on"
                      value={evidence}
                      onChange={(next) => change({ evidence: next })}
                      empty="Any evidence"
                      options={Object.entries(EVIDENCE_CLASS).map(([value, label]) => ({ value, label }))}
                      className={cn(FILTER, "sm:max-w-56")}
                    />
                  </div>
                </div>
                <ActiveFilters
                  filters={[
                    ...(kind ? [{ key: "kind", text: opportunityLabel(kind), onRemove: () => change({ kind: null }) }] : []),
                    ...(evidence ? [{ key: "evidence", text: EVIDENCE_CLASS[evidence], onRemove: () => change({ evidence: null }) }] : []),
                  ]}
                  onClear={() => change({ kind: null, evidence: null })}
                />
                {data.items.length === 0 ? (
                  kind || evidence ? (
                    <EmptyNote title="No opportunity matches these filters" actions={<Button size="sm" onClick={() => change({ kind: null, evidence: null })}>Clear the filters</Button>} />
                  ) : (
                    <EmptyNote title={EMPTY[status].title}>{EMPTY[status].text}</EmptyNote>
                  )
                ) : (
                  <>
                    <ul aria-label="Opportunities" aria-busy={list.stale} className={cn("divide-y divide-line border-t border-line transition-opacity", list.stale && "opacity-60")}>
                      {data.items.map((o) => (
                        <Row key={o.id} data={o} status={status === "all"} onOpen={() => show(o.id)} />
                      ))}
                    </ul>
                    <OffsetPager label="Opportunities" offset={offset} total={data.total} shown={data.items.length} size={PAGE} onChange={setOffset} />
                  </>
                )}
                <p className="border-t border-line px-5 py-3 text-xs text-ink-muted">
                  Last looked on {formatDateTime(data.lastRun.at)}. After you changed something, choose “Look again” to update this list.
                </p>
              </Card>
              <LeftOut skipped={(data.lastRun.summary.skipped as Skipped | undefined) ?? []} />
            </>
          )
        }
      </SearchView>
      {open && <OpportunityDrawer id={open} onClose={() => show(null)} />}
    </SearchFrame>
  );
}

function resultWords(result: OpportunityRun) {
  const found = Object.values(result.found).reduce((a, b) => a + b, 0);
  if (found === 0) return `Done: nothing was found this time.${result.resolved > 0 ? ` ${formatNumber(result.resolved)} from before ${result.resolved === 1 ? "is" : "are"} no longer found.` : ""}`;
  return [
    `Done: ${many(found, "opportunity", "opportunities")} found, ${formatNumber(result.new)} of them new.`,
    result.reopened > 0 && `${formatNumber(result.reopened)} came back.`,
    result.resolved > 0 && `${formatNumber(result.resolved)} from before ${result.resolved === 1 ? "is" : "are"} no longer found.`,
  ]
    .filter(Boolean)
    .join(" ");
}

/** What the rules could not look at, so a short list is not mistaken for a complete one. */
function LeftOut({ skipped }: { skipped: Skipped }) {
  // This rule is only skipped when there is nothing from Search Console at all.
  const unmeasured = skipped.some((s) => s.rules.includes("page_two"));
  const groups = skipped.some((s) => s.rules.includes("unmapped_cluster") || s.rules.includes("thin_topic"));
  return (
    <Card>
      <CardHeader title="What this list leaves out" description="ZoiQuest only reports what it has evidence for." />
      <div className="space-y-3 border-t border-line px-5 py-4 text-[0.8125rem]">
        {skipped.length > 0 && (
          <ul className="space-y-2.5">
            {skipped.map((s, index) => (
              <li key={index}>
                <p className="font-medium text-ink">{s.rules.map(opportunityLabel).join(" · ")}</p>
                <p className="text-ink-soft">{readableDates(s.reason)}</p>
              </li>
            ))}
          </ul>
        )}
        {(unmeasured || groups) && (
          <p className="flex flex-wrap gap-2">
            {unmeasured && (
              <Button asChild size="sm">
                <Link href="/search/settings?tab=search-console">Connect Search Console</Link>
              </Button>
            )}
            {groups && (
              <Button asChild size="sm">
                <Link href="/search/clusters">Group your keywords</Link>
              </Button>
            )}
          </p>
        )}
        <p className="text-ink-muted">What your pages say is not judged here: ZoiQuest has not read them for this.</p>
      </div>
    </Card>
  );
}

// One opportunity in the list ----------------------------------------------------------------------

type Subject = { keywordId?: string; clusterId?: string; topicId?: string; query?: string };

/** Where an opportunity can be acted on. A search that is not tracked yet is added on the spot instead. */
function whereTo({ kind, subject }: Opportunity): { label: string; href: string } | null {
  const { keywordId, clusterId, topicId } = subject as Subject;
  switch (kind) {
    case "unmapped_keyword":
      return { label: "Choose a page", href: `/search/mapping?keyword=${keywordId}` };
    case "unmapped_cluster":
      return { label: "Choose a page", href: `/search/mapping?cluster=${clusterId}` };
    case "duplicate_mapping":
      return { label: "Choose one page", href: "/search/mapping" };
    case "thin_topic":
    case "topic_no_visibility":
      return { label: "Open the topic", href: `/search/topics?topic=${topicId}` };
    default:
      return keywordId ? { label: "Open the keyword", href: `/search/keywords/${keywordId}` } : null;
  }
}

function Act({ data, main }: { data: Opportunity; main?: boolean }) {
  const path = useProjectPath();
  const add = useSearchAction<AddResult>();
  const search = data.kind === "missing_query" ? (data.subject as Subject).query : undefined;
  const to = whereTo(data);
  if (!search) {
    return (
      to && (
        <Button asChild size="sm" variant={main ? "primary" : "secondary"}>
          <Link href={to.href}>{to.label}</Link>
        </Button>
      )
    );
  }
  if (add.data) {
    return <span role="status" className="self-center text-[0.8125rem] text-teal-deep">{add.data.added ? "Added to your keywords" : add.data.existing ? "Already in your keywords" : (add.data.invalid[0]?.reason ?? "Not added")}</span>;
  }
  return (
    <>
      <Button size="sm" variant={main ? "primary" : "secondary"} disabled={add.isPending} onClick={() => add.mutate({ path: path("/keywords"), body: { keywords: [{ text: search }], origin: "gsc" } })}>
        <Plus aria-hidden /> {add.isPending ? "Adding…" : "Add to my keywords"}
      </Button>
      {add.error && <ActionResult error={add.error} />}
    </>
  );
}

function Row({ data, status, onOpen }: { data: Opportunity; status: boolean; onOpen: () => void }) {
  const size = opportunitySize(data);
  return (
    <li className="flex flex-wrap items-start justify-between gap-x-6 gap-y-3 px-5 py-4">
      <div className="min-w-0 flex-1 basis-80">
        <p className="text-xs text-ink-muted">
          {opportunityLabel(data.kind)}
          {size && ` · ${size}`}
        </p>
        <button type="button" onClick={onOpen} className="mt-0.5 min-h-6 text-start font-medium text-ink underline-offset-4 wrap-anywhere hover:underline">
          {data.title}
        </button>
        <p className="mt-0.5 max-w-[75ch] text-[0.8125rem] text-ink-soft">{data.suggestedAction}</p>
        <p className="mt-2 flex flex-wrap gap-1.5">
          <EvidenceBadge evidenceClass={data.evidenceClass} />
          {status && <StatusBadge status={data.status} />}
        </p>
      </div>
      <div className="flex flex-wrap gap-2">
        <Act data={data} />
        <Button size="sm" aria-label={`Details: ${data.title}`} onClick={onOpen}>Details</Button>
      </div>
    </li>
  );
}

// One opportunity in full --------------------------------------------------------------------------

function OpportunityDrawer({ id, onClose }: { id: string; onClose: () => void }) {
  const detail = useProjectQuery<Opportunity>(`/opportunities/${id}`);
  return (
    <Drawer
      open
      onOpenChange={(open) => !open && onClose()}
      title={detail.data?.title ?? "Opportunity"}
      description={detail.data && (OPPORTUNITY_KIND[detail.data.kind]?.text ?? opportunityLabel(detail.data.kind))}
      className="max-w-2xl"
    >
      <SearchView query={detail} label="the opportunity" missing={(e) => (e.status === 404 ? { title: "Opportunity not found", reason: "It is not in the project shown." } : null)}>
        {(data) => <Body key={data.id} data={data} />}
      </SearchView>
    </Drawer>
  );
}

function Section({ title, children }: { title: string; children: ReactNode }) {
  return (
    <section>
      <h3 className="mb-1 font-medium text-ink">{title}</h3>
      {children}
    </section>
  );
}

function Body({ data }: { data: Opportunity }) {
  const { keywordId, clusterId, topicId } = data.subject as Subject;
  const facts = evidenceFacts(data.evidence);
  const pages = data.evidence.pages as { url?: string; role?: string; page?: string; impressions?: number; clicks?: number }[] | undefined;
  const rule = ruleWords(data.calculation);
  const more = [
    keywordId && { label: "See the keyword", href: `/search/keywords/${keywordId}` },
    clusterId && { label: "See the group", href: `/search/clusters?cluster=${clusterId}` },
    topicId && { label: "See the topic", href: `/search/topics?topic=${topicId}` },
  ].filter((link) => link && link.href !== whereTo(data)?.href) as { label: string; href: string }[];
  return (
    <div className="space-y-5 text-[0.8125rem]">
      <p className="flex flex-wrap gap-1.5">
        <StatusBadge status={data.status} />
        <EvidenceBadge evidenceClass={data.evidenceClass} />
      </p>
      <Section title="What to do">
        <p className="text-ink-soft">{data.suggestedAction}</p>
        <div className="mt-2.5 flex flex-wrap items-center gap-2">
          <Act data={data} main />
          {more.map((link) => (
            <Button key={link.href} asChild size="sm">
              <Link href={link.href}>{link.label}</Link>
            </Button>
          ))}
        </div>
      </Section>
      <Section title="Why it matters">
        <p className="text-ink-soft">{readableDates(data.reason)}</p>
      </Section>
      <Section title="The evidence">
        <div className="space-y-3">
          {facts.length > 0 && (
            <Facts>
              {facts.map((fact) => (
                <Fact key={fact.label} label={fact.label}>{fact.value}</Fact>
              ))}
            </Facts>
          )}
          {pages && pages.length > 0 && (
            <ul className="divide-y divide-line rounded-md border border-line">
              {pages.map((p) => (
                <li key={p.url ?? p.page} className="flex flex-wrap justify-between gap-x-4 px-3 py-1.5">
                  <span className="min-w-0 flex-1 basis-60 break-all">{p.url ?? p.page}</span>
                  <span className="text-ink-muted">
                    {p.role ? (p.role === "primary" ? "Main keyword of the page" : "Supporting keyword") : `Shown ${many(p.impressions ?? 0, "time", "times")}, ${formatCount(p.clicks ?? 0, "clicks")}`}
                  </span>
                </li>
              ))}
            </ul>
          )}
          <p className="text-ink-muted">
            Source: {readableDates(data.sources.join(", "))}
            {data.periodStart && data.periodEnd && `, ${periodText(data.periodStart, data.periodEnd)}`}.
          </p>
        </div>
      </Section>
      <Section title="Keep in mind">
        <p className="text-ink-soft">{readableDates(data.limitations)}</p>
      </Section>
      <Decision data={data} />
      <Details summary="How ZoiQuest found it">
        {rule ? <p className="text-ink-soft">{rule}</p> : <EvidenceList evidence={data.calculation} />}
        <p className="mt-2 text-ink-muted">
          First found {formatDateTime(data.firstSeenAt)}, last found {formatDateTime(data.lastSeenAt)}.
        </p>
      </Details>
      <Details summary="History">
        <ChangeLog
          items={data.history ?? []}
          words={(item) => {
            const to = item.detail?.to ? OPPORTUNITY_STATUS[String(item.detail.to)] : null;
            return `${to ? `Moved to “${to}”` : actionWords(item.action)}${item.detail?.reason ? `: ${String(item.detail.reason)}` : ""}`;
          }}
        />
      </Details>
    </div>
  );
}

/** Whether to act on it. A person's decision stays when ZoiQuest looks again. */
function Decision({ data }: { data: Opportunity }) {
  const path = useProjectPath();
  const status = useSearchAction();
  const [reason, setReason] = useState("");
  const change = (next: string) => status.mutate({ path: path(`/opportunities/${data.id}/status`), body: { status: next, reason: reason.trim() || null } }, { onSuccess: () => setReason("") });
  const words: Record<Opportunity["status"], string> = {
    open: "You have not decided yet.",
    accepted: "You are working on it.",
    dismissed: "You dismissed it. It stays dismissed when ZoiQuest looks again.",
    resolved: "The last look no longer found it. If it is found again, it comes back to review.",
  };
  return (
    <section className="space-y-3 rounded-md border border-line p-4">
      <div>
        <h3 className="font-medium text-ink">Your decision</h3>
        <p className="text-ink-soft">
          {words[data.status]}
          {data.statusReason && data.status !== "resolved" && ` Note: ${data.statusReason}`}
        </p>
      </div>
      <Field label="Note (optional)">
        <TextInput value={reason} onChange={setReason} maxLength={300} placeholder="Why you decided so" />
      </Field>
      <div className="flex flex-wrap gap-2">
        {data.status !== "accepted" && <Button size="sm" disabled={status.isPending} onClick={() => change("accepted")}>Work on it</Button>}
        {data.status !== "dismissed" && <Button size="sm" disabled={status.isPending} onClick={() => change("dismissed")}>Dismiss it</Button>}
        {data.status !== "open" && <Button size="sm" disabled={status.isPending} onClick={() => change("open")}>Move back to review</Button>}
      </div>
      <ActionResult error={status.error} success={status.data ? "Saved." : null} />
      {data.status === "resolved" && data.statusReason && <Notice>{readableDates(data.statusReason)}</Notice>}
    </section>
  );
}
