"use client";

import { EyeOff } from "lucide-react";
import Link from "next/link";
import type { ReactNode } from "react";
import { DataRows, type DataColumn } from "@/components/data/data-table";
import { EvidenceChip, StatusBadge } from "@/components/evidence/badges";
import { EvidenceLink } from "@/components/evidence/evidence-button";
import { CopyId } from "@/components/evidence/states";
import { useConsole } from "@/components/shell/console-provider";
import { QueryView } from "@/components/shell/query-view";
import { useScopedQuery } from "@/components/shell/use-scoped-query";
import { Badge } from "@/components/ui/badge";
import { Card, CardHeader } from "@/components/ui/card";
import { WorkspaceFrame } from "@/features/workspace/workspace-frame";
import { ANSWERS_PATH, answersHref, type AnswerDetail, type AnswerSummary } from "@/lib/answers";
import { formatDateTime } from "@/lib/format";
import { cn } from "@/lib/utils";
import { ANSWER_COLUMNS } from "./answers-view";
import { answerFetcher } from "./service";

const MARKS = {
  BRAND: { label: "Your brand", className: "bg-cobalt-wash text-cobalt-deep font-semibold" },
  COMPETITOR: { label: "Competitor", className: "bg-line text-ink font-medium" },
  CLAIM: { label: "Claim checked against the brand record", className: "bg-amber-wash text-amber-deep" },
  CITATION: { label: "Citation", className: "bg-transparent font-mono text-xs text-ink-muted" },
};

/** The question is the same on every line, so the capture time leads to the answer. */
const OTHER_COLUMNS: DataColumn<AnswerSummary>[] = [
  {
    key: "captured",
    label: "Captured",
    value: (a) => a.capturedAt,
    render: (a) => (
      <Link href={`${ANSWERS_PATH}/${a.id}`} className="whitespace-nowrap text-cobalt-deep underline-offset-4 hover:underline">
        {formatDateTime(a.capturedAt)}
      </Link>
    ),
  },
  ...ANSWER_COLUMNS.filter(({ key }) => key !== "question" && key !== "captured"),
];

/** One answer: its text, what was found in it, and how it was captured. */
export function AnswerView({ id }: { id: string }) {
  const query = useScopedQuery(`answer:${id}`, answerFetcher(id));
  return (
    <WorkspaceFrame id="ai-search" page={{ title: "Answer", description: "What one AI answer said, and what was found in it.", parent: true }}>
      <QueryView query={query} label="Loading the answer">
        {({ answer }) => <Detail answer={answer} />}
      </QueryView>
    </WorkspaceFrame>
  );
}

function Detail({ answer }: { answer: AnswerDetail }) {
  const { summary, citations, mentions, claims, records, others } = answer;
  const { scope, catalog } = useConsole();
  const market = catalog.markets.find((m) => m.value === scope.market)!.label;
  const outside = answer.market !== market;
  const complete = summary.result !== null;
  const facts = [
    { term: "Engine", value: summary.engine },
    { term: "Captured", value: formatDateTime(summary.capturedAt) },
    { term: "Market", value: answer.market },
    { term: "Language", value: answer.language },
    { term: "Intent", value: answer.intent },
    { term: "Topic", value: answer.topic },
    ...answer.capture,
  ];
  return (
    <div className="grid items-start gap-5 xl:grid-cols-3">
      <div className="min-w-0 space-y-5 xl:col-span-2">
        <Card className="p-5">
          <p className="text-[0.8125rem] text-ink-muted">Question</p>
          <h2 lang={answer.locale} className="text-lg leading-7 font-semibold text-balance">{summary.question.text}</h2>
          <div className="mt-2.5 flex flex-wrap items-center gap-2">
            <StatusBadge status={summary.status} />
            {summary.result?.recommended && <Badge tone="info">Recommended</Badge>}
            <EvidenceChip evidenceClass={summary.evidenceClass} />
            <CopyId id={summary.id} />
          </div>
          {outside && (
            <p className="mt-3 rounded-md border border-line-strong bg-sunken px-3 py-2 text-ink-soft">
              This answer is from {answer.market}. The page is set to {market}.
            </p>
          )}
          <div className="mt-5 border-t border-line pt-4">
            <h3 className="font-semibold">Captured text</h3>
            {complete ? (
              <CapturedText answer={answer} />
            ) : (
              <p className="mt-1 text-ink-soft">
                The capture is incomplete, so its text is not shown or analysed. What it lacks is unknown, not absent.
              </p>
            )}
          </div>
        </Card>

        {complete && (
          <div className="grid items-start gap-5 md:grid-cols-2">
            <ListCard title="Names mentioned" description="In the order they appear" empty="No monitored brand or competitor is named.">
              {mentions.map((m) => (
                <Numbered key={m.order} n={m.order}>
                  <p className="flex flex-wrap items-center gap-2 font-medium">
                    {m.name} {m.own && <Badge tone="info">Your brand</Badge>}
                  </p>
                  <p className="text-[0.8125rem] text-ink-soft">{m.context}</p>
                </Numbered>
              ))}
            </ListCard>
            <ListCard title="Sources cited" description="A citation does not prove that the source shaped the answer" empty="This answer cites no source.">
              {citations.map((c) => (
                <Numbered key={c.n} n={c.n}>
                  {c.access === "HIDDEN" ? (
                    <>
                      <Badge tone="critical"><EyeOff aria-hidden /> Hidden</Badge>
                      <p className="mt-1 text-[0.8125rem] text-ink-soft">{c.reason}</p>
                    </>
                  ) : (
                    <>
                      <p className="flex flex-wrap items-center gap-2 font-medium">
                        {c.title} {c.own && <Badge tone="info">Your site</Badge>}
                      </p>
                      <p className="text-[0.8125rem] break-words text-ink-soft">{c.domain}{c.path}</p>
                    </>
                  )}
                </Numbered>
              ))}
            </ListCard>
          </div>
        )}

        {claims.length > 0 && (
          <ListCard title="Claims checked">
            {claims.map((claim) => (
              <li key={claim.text} className="px-5 py-3">
                <p className="font-medium">{claim.text}</p>
                <p className="mt-1 flex flex-wrap items-center gap-2 text-ink-soft">
                  <Badge tone={claim.agrees ? "positive" : "caution"}>{claim.agrees ? "Agrees" : "Conflict"}</Badge>
                  {claim.verdict}.
                </p>
              </li>
            ))}
          </ListCard>
        )}

        <Card>
          <CardHeader title="Other answers to this question" description="The closest in time, from any engine">
            {!outside && (
              <Link
                href={answersHref({ filters: { question: summary.question.id } })}
                className="inline-flex min-h-8 items-center text-[0.8125rem] font-medium text-cobalt-deep hover:underline"
              >
                See all in this scope
              </Link>
            )}
          </CardHeader>
          <DataRows title="Other answers to this question" columns={OTHER_COLUMNS} rows={others} rowKey={(a) => a.id}>
            {others.length === 0 && <p>There are no other answers to this question.</p>}
          </DataRows>
        </Card>
      </div>

      <div className="min-w-0 space-y-5">
        <ListCard title="Evidence built from this answer" empty="No evidence record uses this answer.">
          {records.map((record) => (
            <li key={record.id} className="px-5 py-3">
              <EvidenceLink id={record.id}>{record.title}</EvidenceLink>
            </li>
          ))}
        </ListCard>
        <Card>
          <CardHeader title="How it was captured" />
          <dl className="divide-y divide-line border-t border-line">
            {facts.map(({ term, value }) => (
              <div key={term} className="flex justify-between gap-6 px-5 py-2.5 text-[0.8125rem]">
                <dt className="text-ink-muted">{term}</dt>
                <dd className="min-w-0 text-end font-medium break-words">{value}</dd>
              </div>
            ))}
          </dl>
        </Card>
        <ListCard title="Limits">
          {answer.limits.map((limit) => (
            <li key={limit} className="px-5 py-3 text-ink-soft">{limit}</li>
          ))}
        </ListCard>
      </div>
    </div>
  );
}

function CapturedText({ answer: { segments, locale } }: { answer: AnswerDetail }) {
  const used = (Object.keys(MARKS) as (keyof typeof MARKS)[]).filter((mark) => segments.some((s) => s.mark === mark));
  return (
    <>
      <p lang={locale} className="mt-2 max-w-[70ch] text-base leading-7">
        {segments.map(({ text, mark }, i) =>
          mark ? (
            <mark key={i} className={cn("rounded px-1 py-0.5", MARKS[mark].className)}>{text}</mark>
          ) : (
            <span key={i}>{text}</span>
          ),
        )}
      </p>
      {used.length > 0 && (
        <ul aria-label="What the marks mean" className="mt-4 flex flex-wrap gap-x-4 gap-y-2 text-xs text-ink-soft">
          {used.map((mark) => (
            <li key={mark} className="flex items-center gap-1.5">
              <span aria-hidden className={cn("rounded px-1", MARKS[mark].className)}>{mark === "CITATION" ? "[1]" : "Aa"}</span>
              {MARKS[mark].label}
            </li>
          ))}
        </ul>
      )}
    </>
  );
}

function Numbered({ n, children }: { n: number; children: ReactNode }) {
  return (
    <li className="flex gap-3 px-5 py-3">
      <span className="w-4 shrink-0 text-end text-ink-muted">{n}</span>
      <div className="min-w-0">{children}</div>
    </li>
  );
}

function ListCard({ title, description, empty, children }: { title: string; description?: string; empty?: string; children: ReactNode[] }) {
  return (
    <Card>
      <CardHeader title={title} description={description} />
      {children.length > 0 ? (
        <ul className="divide-y divide-line border-t border-line">{children}</ul>
      ) : (
        <p className="border-t border-line px-5 py-4 text-ink-soft">{empty}</p>
      )}
    </Card>
  );
}
