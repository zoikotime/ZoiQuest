"use client";

import { Search, X } from "lucide-react";
import Link from "next/link";
import { useSearchParams } from "next/navigation";
import { useEffect, useRef, useState } from "react";
import { DataRows, Pager, type DataColumn } from "@/components/data/data-table";
import { EvidenceChip, StatusBadge } from "@/components/evidence/badges";
import { QueryView } from "@/components/shell/query-view";
import { useScopedQuery } from "@/components/shell/use-scoped-query";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardHeader } from "@/components/ui/card";
import { Select } from "@/components/ui/select";
import { WorkspaceFrame } from "@/features/workspace/workspace-frame";
import {
  ANSWER_FILTERS,
  ANSWERS_PATH,
  answersHref,
  readAnswerQuery,
  RESULT_FILTERS,
  type AnswerFilter,
  type AnswerQuery,
  type AnswersReady,
  type AnswerSummary,
} from "@/lib/answers";
import { formatDateTime, formatNumber, formatPercent } from "@/lib/format";
import { UI_STATUS } from "@/lib/status";
import { answersFetcher } from "./service";

const ALL = "all";
const UNKNOWN = "Not known";

export const ANSWER_COLUMNS: DataColumn<AnswerSummary>[] = [
  {
    key: "question",
    label: "Question",
    value: (a) => a.question.text,
    render: (a) => (
      <Link href={`${ANSWERS_PATH}/${a.id}`} className="block min-w-56 text-cobalt-deep underline-offset-4 hover:underline">
        {a.question.text}
      </Link>
    ),
  },
  {
    key: "engine",
    label: "Engine",
    value: (a) => a.engine,
    render: (a) => (
      <span className="flex items-center gap-2 whitespace-nowrap">
        {a.engine} <EvidenceChip evidenceClass={a.evidenceClass} compact />
      </span>
    ),
  },
  {
    key: "brand",
    label: "Brand",
    value: (a) => UI_STATUS[a.status].label,
    render: (a) => (
      <span className="flex flex-wrap gap-1.5">
        <StatusBadge status={a.status} />
        {a.result?.recommended && <Badge tone="info">Recommended</Badge>}
      </span>
    ),
  },
  {
    key: "cites",
    label: "Brand page cited",
    value: (a) => a.result && (a.result.citesBrand ? "Yes" : "No"),
    missing: UNKNOWN,
  },
  { key: "sources", label: "Sources cited", value: (a) => a.result && a.result.citations, missing: UNKNOWN },
  {
    key: "captured",
    label: "Captured",
    value: (a) => a.capturedAt,
    render: (a) => <span className="whitespace-nowrap">{formatDateTime(a.capturedAt)}</span>,
  },
];

const currentQuery = () => readAnswerQuery(new URLSearchParams(window.location.search));

/** Changes the list through the address, so a view can be linked to and reloaded. */
const update = (patch: Partial<AnswerQuery>) =>
  window.history.replaceState(null, "", answersHref({ ...currentQuery(), page: 1, ...patch }));
const setFilter = (key: AnswerFilter, value: string) => update({ filters: { ...currentQuery().filters, [key]: value } });

/** Every captured answer, with the filters that other pages link to. */
export function AnswersView() {
  const query = readAnswerQuery(useSearchParams());
  const result = useScopedQuery("answers", answersFetcher(query), query);
  return (
    <WorkspaceFrame
      id="ai-search"
      page={{ title: "Answers", description: "Every captured answer, and what was found in it. Figures across AI Search lead here." }}
    >
      <QueryView query={result} label="Loading answers">
        {(data) => <AnswerList data={data} query={query} />}
      </QueryView>
    </WorkspaceFrame>
  );
}

function AnswerList({ data, query }: { data: AnswersReady; query: AnswerQuery }) {
  const { total, page, pageSize, choices, active, missing } = data;
  const selected = (key: AnswerFilter) =>
    choices.find((c) => c.key === key)?.options.find((o) => o.value === query.filters[key])?.value;
  // Filters that came from a link and have no control of their own.
  const chips = active.filter((f) => !selected(f.key));
  const filtered = Object.keys(query.filters).length > 0 || query.search !== "";
  const lost = missing.unavailable + missing.blocked;
  return (
    <Card>
      <CardHeader title="Captured answers" description="Synthetic examples, in the scope set above">
        <Select
          label="Sort"
          value={query.sort}
          options={[{ value: "newest", label: "Newest first" }, { value: "oldest", label: "Oldest first" }]}
          onChange={(sort) => update({ sort: sort as AnswerQuery["sort"] })}
          className="h-8"
        />
        <SearchBox value={query.search} />
      </CardHeader>
      <div role="group" aria-label="Answer filters" className="flex flex-wrap items-center gap-2 px-5 pb-3">
        {choices.map(({ key, options }) => (
          <Select
            key={key}
            label={ANSWER_FILTERS[key]}
            value={selected(key) ?? ALL}
            options={[{ value: ALL, label: "All" }, ...options]}
            onChange={(value) => setFilter(key, value === ALL ? "" : value)}
            className="h-8 max-w-full"
          />
        ))}
        {chips.map(({ key, label, value }) => (
          <span key={key} className="inline-flex min-h-8 max-w-full items-center gap-1.5 rounded-md bg-cobalt-wash ps-2.5 text-[0.8125rem] text-cobalt-deep">
            <span className="min-w-0">
              {label}: <span className="font-medium break-words">{value}</span>
            </span>
            <button
              type="button"
              aria-label={`Remove filter ${label}: ${value}`}
              onClick={() => setFilter(key, "")}
              className="flex size-8 shrink-0 items-center justify-center rounded-md hover:bg-cobalt-mid/40"
            >
              <X className="size-3.5" aria-hidden />
            </button>
          </span>
        ))}
        {filtered && (
          <Button size="sm" variant="ghost" onClick={() => update({ filters: {}, search: "" })}>
            Clear all
          </Button>
        )}
      </div>
      <Result data={data} filters={query.filters} />
      <DataRows title="Captured answers" columns={ANSWER_COLUMNS} rows={data.rows} rowKey={(a) => a.id}>
        {total === 0 && <p>{filtered ? "No answers match these filters in this scope." : "No answers were captured in this scope."}</p>}
      </DataRows>
      <div className="flex flex-wrap items-center justify-between gap-x-6 gap-y-2 border-t border-line px-5 py-3 text-xs text-ink-muted">
        <p>
          {lost > 0
            ? `${formatNumber(lost)} more answers were planned in this scope but never captured: ${formatNumber(missing.unavailable)} unavailable, ${formatNumber(missing.blocked)} blocked by rights.`
            : "Every planned answer in this scope was captured."}
        </p>
        <Pager title="Captured answers" page={page} pages={Math.ceil(total / pageSize)} onPage={(next) => update({ page: next })} />
      </div>
    </Card>
  );
}

/** The number found and, where it is meaningful, the rate it stands for. */
function Result({ data: { total, rate }, filters }: { data: AnswersReady; filters: AnswerQuery["filters"] }) {
  const mixed = !rate && !filters.class && filters.status !== "incomplete" && total > 0 && RESULT_FILTERS.some((key) => filters[key]);
  return (
    <div className="flex flex-wrap items-center gap-x-3 gap-y-1 border-t border-line px-5 py-3">
      <p aria-live="polite" className="font-semibold">
        {formatNumber(total)} {total === 1 ? "answer" : "answers"}
      </p>
      {rate && (
        <div className="flex flex-wrap items-center gap-2 text-ink-soft">
          <p>
            {formatPercent(rate.numerator / rate.denominator)} of {formatNumber(rate.denominator)} complete answers
          </p>
          <EvidenceChip evidenceClass={rate.evidenceClass} />
        </div>
      )}
      {mixed && <p className="text-ink-soft">No rate is shown, because F1 and F2 answers are never combined. Choose one class to see it.</p>}
    </div>
  );
}

/** Waits for a pause in typing. A change made elsewhere, such as "Clear all", replaces the text. */
function SearchBox({ value }: { value: string }) {
  const [text, setText] = useState(value);
  const [seen, setSeen] = useState(value);
  const [sent, setSent] = useState(value);
  const timer = useRef<ReturnType<typeof setTimeout>>(undefined);
  useEffect(() => () => clearTimeout(timer.current), []);
  if (value !== seen) {
    setSeen(value);
    if (value !== sent) setText(value);
  }
  return (
    <label className="relative block">
      <span className="sr-only">Search questions and answer IDs</span>
      <Search className="pointer-events-none absolute start-2.5 top-2 size-4 text-ink-muted" aria-hidden />
      <input
        type="search"
        value={text}
        onChange={(event) => {
          const next = event.target.value;
          setText(next);
          clearTimeout(timer.current);
          timer.current = setTimeout(() => {
            setSent(next);
            update({ search: next });
          }, 300);
        }}
        placeholder="Search questions"
        className="h-8 w-48 rounded-md border border-line-strong bg-surface ps-8 pe-2 text-[0.8125rem] placeholder:text-ink-muted"
      />
    </label>
  );
}
