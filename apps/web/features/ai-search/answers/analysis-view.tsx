"use client";

import Link from "next/link";
import type { ReactNode } from "react";
import { DataTable, type DataColumn } from "@/components/data/data-table";
import { EvidenceChip } from "@/components/evidence/badges";
import { EvidenceLink } from "@/components/evidence/evidence-button";
import { useConsole } from "@/components/shell/console-provider";
import { QueryView } from "@/components/shell/query-view";
import { useScopedQuery } from "@/components/shell/use-scoped-query";
import { Badge } from "@/components/ui/badge";
import { Card, CardHeader } from "@/components/ui/card";
import { WorkspaceFrame } from "@/features/workspace/workspace-frame";
import { answersHref, type AnalysisReady, type AnswerFilters, type CountLine } from "@/lib/answers";
import { formatDateTime, formatNumber, formatPercent } from "@/lib/format";
import { cn } from "@/lib/utils";
import { fetchAnalysis } from "./service";

/** The frame that Mentions, Citations and Questions share: one set of counts, on one basis. */
function AnalysisPage({ title, description, children }: { title: string; description: string; children: (data: AnalysisReady) => ReactNode }) {
  const query = useScopedQuery("answer-analysis", fetchAnalysis);
  return (
    <WorkspaceFrame id="ai-search" page={{ title, description }}>
      <QueryView query={query} label={`Loading ${title.toLowerCase()}`}>
        {(data) => (
          <div className="space-y-5">
            <Basis data={data} />
            {children(data)}
          </div>
        )}
      </QueryView>
    </WorkspaceFrame>
  );
}

function Basis({ data }: { data: AnalysisReady }) {
  const { scope } = useConsole();
  return (
    <div className="flex flex-col items-start gap-x-3 gap-y-1.5 text-ink-soft sm:flex-row">
      <EvidenceChip evidenceClass={data.evidenceClass} />
      <p className="sm:pt-0.5">
        Based on {formatNumber(data.answers)} complete answers from {data.engines.join(" and ")}. Incomplete answers are not counted.
        {scope.surface === "all" && " API answers are kept separate: choose Copilot API under Engine to see them."}
      </p>
    </div>
  );
}

export function MentionsView() {
  return (
    <AnalysisPage title="Mentions" description="Where and how AI answers name the brand. Select any line to read its answers.">
      {({ mention, recommendation, mentions, records }) => (
        <>
          <div className="grid gap-5 md:grid-cols-2">
            <Headline line={mention} note="These answers name the brand." />
            <Headline line={recommendation} note="These answers tell the reader to choose it. Being named is not a recommendation." />
          </div>
          <div className="grid items-start gap-5 lg:grid-cols-2">
            <Breakdown title="By engine" description="Share of each engine's answers that name the brand" lines={mentions.byEngine} />
            <Breakdown title="Brands in the same answers" description="One answer can name several, so these do not add up to 100%" lines={mentions.brands} />
            <Breakdown title="By intent" description="Share of answers that name the brand, by what the question is for" lines={mentions.byIntent} />
            <Breakdown title="Place among the names" description="Where the brand comes when an answer names it" lines={mentions.byOrder} />
            <Breakdown title="By topic" description="Share of each topic's answers that name the brand" lines={mentions.byTopic} />
            <div className="space-y-5">
              <Breakdown title="Name used" description="Which name an answer uses for the brand" lines={mentions.byName} />
              <Records records={records} />
            </div>
          </div>
        </>
      )}
    </AnalysisPage>
  );
}

export function CitationsView() {
  return (
    <AnalysisPage title="Citations" description="Which pages AI answers cite. A citation does not prove that the page shaped the answer.">
      {({ citation, citations, answers, records }) => (
        <>
          <div className="grid gap-5 md:grid-cols-2">
            <Headline line={citation} note="These answers cite a page on the brand's own site." />
            <Headline
              line={{ label: "Answers that cite any source", count: citations.withSource, of: answers, filters: null }}
              note="The rest cite nothing."
            />
          </div>
          <div className="grid items-start gap-5 lg:grid-cols-2">
            <div className="space-y-5">
              <Breakdown
                title="Sites cited"
                description="One answer can cite several, so these do not add up to 100%"
                lines={citations.sources.map((s) => ({ ...s, own: s.owner === "BRAND", hidden: s.owner === "HIDDEN" }))}
                empty="No answer in this scope cites a source."
              />
              <Records records={records} />
            </div>
            <div className="space-y-5">
              <Breakdown title="By engine" description="Share of each engine's answers that cite the brand's site" lines={citations.byEngine} />
              <Breakdown
                title="Your pages"
                description="Out of the answers that cite the brand's site"
                lines={citations.pages}
                empty="No page on the brand's site was cited in this scope."
              />
            </div>
          </div>
        </>
      )}
    </AnalysisPage>
  );
}

type QuestionRow = AnalysisReady["questions"][number];

function questionColumns(evidenceClass: string): DataColumn<QuestionRow>[] {
  const link = (q: QuestionRow, value: number, about: string, filters: AnswerFilters = {}) =>
    value === 0 ? (
      "0"
    ) : (
      <Link
        href={answersHref({ filters: { class: evidenceClass, status: "complete", question: q.id, ...filters } })}
        aria-label={`${value} ${about}: ${q.text}`}
        className="-my-0.5 inline-flex min-h-6 min-w-6 items-center font-medium text-cobalt-deep underline-offset-4 hover:underline"
      >
        {formatNumber(value)}
      </Link>
    );
  const result = (key: keyof NonNullable<QuestionRow["result"]>, label: string, brand: string): DataColumn<QuestionRow> => ({
    key,
    label,
    value: (q) => q.result && q.result[key],
    missing: "No answer",
    render: (q) => link(q, q.result![key], label.toLowerCase(), { brand }),
  });
  return [
    { key: "text", label: "Question", value: (q) => q.text, render: (q) => <span className="block min-w-56">{q.text}</span> },
    { key: "intent", label: "Intent", value: (q) => q.intent, facet: true },
    { key: "topic", label: "Topic", value: (q) => q.topic, facet: true },
    { key: "answers", label: "Answers", value: (q) => q.answers, render: (q) => link(q, q.answers, "answers") },
    result("named", "Named", "named"),
    result("recommended", "Recommended", "recommended"),
    result("citesBrand", "Brand page cited", "cited"),
    {
      key: "last",
      label: "Last answer",
      value: (q) => q.lastAnswerAt,
      missing: "None in this scope",
      render: (q) => <span className="whitespace-nowrap">{formatDateTime(q.lastAnswerAt!)}</span>,
    },
  ];
}

export function QuestionsView() {
  return (
    <AnalysisPage title="Questions" description="What was found for each monitored question. These are not user searches, and carry no search volume.">
      {({ questions, evidenceClass }) => (
        <DataTable
          title="Monitored questions"
          description="Counts of complete answers. There are no percentages, because each question has only a few answers"
          columns={questionColumns(evidenceClass)}
          rows={questions}
          rowKey={(q) => q.id}
          note="Synthetic examples."
        />
      )}
    </AnalysisPage>
  );
}

function Headline({ line, note }: { line: Omit<CountLine, "filters"> & { filters: AnswerFilters | null }; note: string }) {
  const counts = `${formatNumber(line.count)} of ${formatNumber(line.of)} answers`;
  return (
    <Card className="p-5">
      <h2 className="text-[0.8125rem] font-medium text-ink-muted">{line.label}</h2>
      <p className="mt-1 text-3xl font-semibold tracking-tight">{formatPercent(line.count / line.of)}</p>
      {line.filters && line.count > 0 ? (
        <Link
          href={answersHref({ filters: line.filters })}
          className="mt-1 flex min-h-6 w-fit items-center text-[0.8125rem] font-medium text-cobalt-deep underline-offset-4 hover:underline"
        >
          {counts}
        </Link>
      ) : (
        <p className="mt-1 flex min-h-6 items-center text-[0.8125rem] text-ink-soft">{counts}</p>
      )}
      <p className="text-[0.8125rem] text-ink-soft">{note}</p>
    </Card>
  );
}

type BarLine = CountLine & { own?: boolean; hidden?: boolean };

/** Each line shows its counts and share, and leads to exactly those answers. */
function Breakdown({ title, description, lines, empty }: { title: string; description: string; lines: BarLine[]; empty?: string }) {
  return (
    <Card>
      <CardHeader title={title} description={description} />
      {lines.length === 0 ? (
        <p className="border-t border-line px-5 py-4 text-ink-soft">{empty}</p>
      ) : (
        <ul className="border-t border-line py-2">
          {lines.map((line) => (
            <li key={line.label}>
              {line.count > 0 ? (
                <Link href={answersHref({ filters: line.filters })} className="block px-5 py-2 hover:bg-sunken">
                  <Bar line={line} />
                </Link>
              ) : (
                <div className="px-5 py-2">
                  <Bar line={line} />
                </div>
              )}
            </li>
          ))}
        </ul>
      )}
    </Card>
  );
}

function Bar({ line }: { line: BarLine }) {
  const { label, count, of, own, hidden } = line;
  return (
    <>
      <span className="flex items-baseline justify-between gap-4 text-[0.8125rem]">
        <span className="flex min-w-0 flex-wrap items-center gap-x-2 font-medium break-words">
          {label} {own && <Badge tone="info">Yours</Badge>}
          {hidden && <Badge tone="critical">Name hidden by rights</Badge>}
        </span>
        <span className="shrink-0 text-ink-muted tabular-nums">
          {of === 0 ? (
            "No answers"
          ) : (
            <>
              {formatNumber(count)} of {formatNumber(of)}{" "}
              <span className="inline-block w-14 text-end font-semibold text-ink">{formatPercent(count / of)}</span>
            </>
          )}
        </span>
      </span>
      <span aria-hidden className="mt-1.5 block h-1.5 rounded-full bg-sunken">
        <span
          className={cn("block h-full rounded-full", own === false ? "bg-ink-muted" : "bg-cobalt")}
          style={{ width: of ? `${(count / of) * 100}%` : 0 }}
        />
      </span>
    </>
  );
}

function Records({ records }: { records: AnalysisReady["records"] }) {
  return (
    <Card>
      <CardHeader title="Evidence from these engines" description="Findings with their sources and limits" />
      <ul className="divide-y divide-line border-t border-line">
        {records.length === 0 && <li className="px-5 py-3 text-ink-soft">No evidence record matches this market and engine.</li>}
        {records.map((record) => (
          <li key={record.id} className="px-5 py-3">
            <EvidenceLink id={record.id}>{record.title}</EvidenceLink>
          </li>
        ))}
      </ul>
    </Card>
  );
}
