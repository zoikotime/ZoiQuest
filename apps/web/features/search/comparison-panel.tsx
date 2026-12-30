"use client";

import { ArrowLeftRight, Upload } from "lucide-react";
import Link from "next/link";
import { useState } from "react";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardHeader } from "@/components/ui/card";
import { ActionResult, CursorPager, TextLink } from "@/features/website/ui";
import { countryName } from "@/lib/countries";
import { formatDate, formatDateTime, formatNumber } from "@/lib/format";
import {
  COMPARISON_CHANGE,
  COMPARISON_REASON,
  METRIC_LABEL,
  changeCountsText,
  comparedText,
  sharedUnit,
  unitText,
  type ComparedFile,
  type ComparedValue,
  type ComparisonChange,
  type ComparisonRow,
  type ComparisonSummary,
  type ImportRun,
} from "@/lib/search";
import type { Tone } from "@/lib/status";
import { cn } from "@/lib/utils";
import { query } from "@/lib/website";
import { DataRows, type DataColumn } from "./data-table";
import { ExportMenu } from "./export-menu";
import { useExport, usePages, useProject, useProjectQuery, useSteady } from "./hooks";
import { Choice, Details, EmptyNote, FILTER, FILTER_ROW, FILTER_SEARCH, Field, Notice, SearchBox, SearchView, TABLE, languageName } from "./ui";

const CHANGES: ComparisonChange[] = ["increased", "decreased", "unchanged", "changed", "added", "removed", "not_comparable"];
const TONE: Partial<Record<ComparisonChange, Tone>> = { increased: "info", decreased: "info", changed: "info", not_comparable: "caution" };
const NUMBER = { maximumFractionDigits: 2 };

/** Files with search volume, difficulty, CPC, competition or intent: the only ones there is anything to compare in. */
const hasFigures = (file: ImportRun) =>
  file.status === "committed" && Object.values((file.result?.metricValues ?? {}) as Record<string, number>).some((count) => count > 0);
const fileLabel = (file: ImportRun) => `${file.fileName}${file.committedAt ? `, imported ${formatDate(file.committedAt)}` : ""}`;

/**
 * Two imported keyword files side by side: what each states for each keyword, and what changed between
 * them. Figures from different sources or in different units are never turned into a change.
 */
export function FileComparison({ imports }: { imports: ImportRun[] }) {
  const files = imports.filter(hasFigures);
  // Newest first, as the history lists them: by default the newest file is compared with the one before.
  const [base, setBase] = useState(files[1]?.id ?? "");
  const [target, setTarget] = useState(files[0]?.id ?? "");
  const options = files.map((file) => ({ value: file.id, label: fileLabel(file) }));
  return (
    <Card>
      <CardHeader
        title="Compare two keyword files"
        description="See what changed between two files you imported, such as last month's keyword export and this month's. The figures are as the files state them; ZoiQuest has not checked them."
      />
      {files.length < 2 ? (
        <EmptyNote
          title={files.length === 0 ? "No keyword file with figures yet" : "One more file is needed"}
          actions={
            <Button asChild variant="primary">
              <Link href="/search/import">
                <Upload aria-hidden /> Import a file
              </Link>
            </Button>
          }
        >
          This compares two files with search volume, difficulty, CPC or competition.{" "}
          For clicks and impressions, compare two periods on <TextLink href="/search/performance" inline>Performance</TextLink>.
        </EmptyNote>
      ) : (
        <>
          <div className="flex flex-wrap items-end gap-3 border-t border-line bg-sunken/50 px-5 py-4">
            <Field label="Base file (before)" className="min-w-0 flex-1 basis-64">
              <Choice value={base} options={options} onChange={setBase} />
            </Field>
            <Button
              onClick={() => {
                setBase(target);
                setTarget(base);
              }}
            >
              <ArrowLeftRight aria-hidden /> Swap
            </Button>
            <Field label="Compared file (after)" className="min-w-0 flex-1 basis-64">
              <Choice value={target} options={options} onChange={setTarget} />
            </Field>
          </div>
          {base === target ? <EmptyNote title="Choose two different files" /> : <Comparison key={`${base}-${target}`} base={base} target={target} />}
        </>
      )}
    </Card>
  );
}

function Comparison({ base, target }: { base: string; target: string }) {
  const summary = useProjectQuery<ComparisonSummary>(`/comparisons${query({ base, target })}`);
  return (
    <SearchView query={summary} part label="the comparison">
      {(data) =>
        data.metrics.length === 0 ? (
          <EmptyNote title="There is nothing to compare">Neither file states search volume, difficulty, CPC, competition or intent.</EmptyNote>
        ) : (
          <>
            <Summary data={data} />
            <Rows base={base} target={target} metrics={data.metrics.map((m) => m.metric)} />
          </>
        )
      }
    </SearchView>
  );
}

const about = (file: ComparedFile) => `${file.fileName}${file.source ? ` (${file.source})` : ""}${file.committedAt ? `, imported ${formatDateTime(file.committedAt)}` : ""}`;
/** What a reader must know before trusting a change, rather than after. */
const isWarning = (note: string) => note.includes("different sources") || note.includes("does not say") || note.includes("after the compared file");

function Summary({ data }: { data: ComparisonSummary }) {
  // Only the kinds of change there are: the others would be columns of zeros.
  const changes = CHANGES.filter((change) => data.metrics.some((m) => m.counts[change] > 0));
  // Where there is no room for a column for each kind, a figure's row says its counts in words.
  const [column, words] = changes.length > 3 ? ["max-xl:hidden", "xl:hidden"] : ["max-sm:hidden", "sm:hidden"];
  return (
    <div className="space-y-4 border-t border-line py-4 text-[0.8125rem]">
      <div className="space-y-3 px-5">
        <dl className="flex flex-wrap gap-x-8 gap-y-2">
          {(
            [
              ["Keywords in both files", data.keywords.inBoth],
              ["Only in the base file", data.keywords.onlyInBase],
              ["Only in the compared file", data.keywords.onlyInTarget],
            ] as const
          ).map(([label, value]) => (
            <div key={label}>
              <dt className="text-xs text-ink-muted">{label}</dt>
              <dd className="text-base font-semibold text-ink">{formatNumber(value)}</dd>
            </div>
          ))}
        </dl>
        {data.limitations.filter(isWarning).map((note) => (
          <Notice key={note} tone="caution">{note}</Notice>
        ))}
      </div>
      <div className={cn(TABLE.region, "border-b")} role="region" aria-label="Changes by figure" tabIndex={0}>
        <table className={TABLE.table}>
          <caption className="sr-only">How many keywords changed in which way, by figure</caption>
          <thead className={TABLE.head}>
            <tr>
              <th scope="col" className={TABLE.th}>Figure</th>
              {changes.map((change) => (
                <th key={change} scope="col" className={cn(TABLE.th, "text-end", column)}>{COMPARISON_CHANGE[change]}</th>
              ))}
            </tr>
          </thead>
          <tbody>
            {data.metrics.map((m) => (
              <tr key={m.metric} className={TABLE.row}>
                <th scope="row" className={cn(TABLE.td, "font-medium text-ink")}>
                  {METRIC_LABEL[m.metric] ?? m.metric}
                  <span className={cn("block text-xs font-normal text-ink-soft", words)}>{changeCountsText(m.counts)}</span>
                </th>
                {changes.map((change) => (
                  <td key={change} className={cn(TABLE.td, TABLE.number, column)}>{formatNumber(m.counts[change])}</td>
                ))}
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      <div className="space-y-3 px-5">
        {data.notComparable.length > 0 && (
          <ul className="space-y-1 text-ink-soft">
            {data.notComparable.map((r) => (
              <li key={r.reason}>
                <span className="font-medium text-ink">{formatNumber(r.count)} not comparable:</span> {r.explanation}
              </li>
            ))}
          </ul>
        )}
        <Details summary="How the files are compared">
          <ul className="list-disc space-y-1 ps-5 text-ink-soft">
            <li>Base file: {about(data.base)}.</li>
            <li>Compared file: {about(data.target)}.</li>
            <li>{data.method}</li>
            {data.limitations.filter((note) => !isWarning(note)).map((note) => (
              <li key={note}>{note}</li>
            ))}
          </ul>
        </Details>
      </div>
    </div>
  );
}

/** A figure as its file states it, with where the file has it from. Its unit is said here only where the files' units differ. */
function Stated({ row, value }: { row: ComparisonRow; value: ComparedValue | null }) {
  if (!value) return <span className="text-ink-muted">Not in this file</span>;
  const from = [value.sourceLabel, value.observedOn && `for ${formatDate(value.observedOn)}`].filter(Boolean).join(", ");
  return (
    <span title={value.sourceRow ? `Row ${value.sourceRow} of the file` : undefined}>
      {comparedText(row.metric, value)}
      {value.unit && row.metric !== "cpc" && !sharedUnit(row) && <span className="block text-xs text-ink-muted">{unitText(value.unit)}</span>}
      {from && <span className="block text-xs text-ink-muted">{from}</span>}
    </span>
  );
}

function Difference({ row }: { row: ComparisonRow }) {
  if (row.difference === null)
    return (
      <span className="text-ink-muted">
        Not calculated
        {row.reason && <span className="block text-xs lg:hidden">{COMPARISON_REASON[row.reason] ?? row.reason}</span>}
      </span>
    );
  const sign = row.difference > 0 ? "+" : row.difference < 0 ? "−" : "";
  return (
    <span>
      {`${sign}${Math.abs(row.difference).toLocaleString("en-US", NUMBER)}`}
      {row.percentChange !== null && row.difference !== 0 && <span className="block text-xs text-ink-muted">{`${sign}${Math.abs(row.percentChange).toLocaleString("en-US", NUMBER)}%`}</span>}
    </span>
  );
}

function Rows({ base, target, metrics }: { base: string; target: string; metrics: string[] }) {
  const { project } = useProject();
  const [metric, setMetric] = useState("");
  const [change, setChange] = useState("");
  const [q, setQ] = useState("");
  const [sort, setSort] = useState("change");
  const exports = useExport();
  const filters = { base, target, metric, change, q, sort };
  const pages = usePages(JSON.stringify(filters));
  const list = useSteady(useProjectQuery<{ items: ComparisonRow[]; nextCursor: string | null }>(`/comparisons/rows${query({ ...filters, cursor: pages.cursor, limit: 50 })}`));
  const columns: DataColumn<ComparisonRow>[] = [
    {
      key: "keyword",
      label: "Keyword",
      value: (row) => row.keyword,
      render: (row) => {
        const market = [row.country && row.country !== project?.country ? countryName(row.country) : null, row.language !== project?.language ? languageName(row.language) : null].filter(Boolean);
        return (
          <>
            <TextLink href={`/search/keywords/${row.keywordId}`}>{row.keyword}</TextLink>
            {market.length > 0 && <span className="block text-xs font-normal text-ink-muted">{market.join(", ")}</span>}
            <span className="block text-xs font-normal text-ink-soft sm:hidden">{[METRIC_LABEL[row.metric] ?? row.metric, sharedUnit(row)].filter(Boolean).join(", ")}</span>
          </>
        );
      },
    },
    {
      key: "metric",
      label: "Figure",
      from: "sm",
      value: (row) => METRIC_LABEL[row.metric] ?? row.metric,
      render: (row) => (
        <>
          {METRIC_LABEL[row.metric] ?? row.metric}
          <span className="block text-xs text-ink-muted">{sharedUnit(row)}</span>
        </>
      ),
    },
    // Before, Figure and Change have no column of their own on a phone: they are said in the cells beside them.
    { key: "base", label: "Before", numeric: true, from: "sm", value: (row) => comparedText(row.metric, row.base) ?? "missing", render: (row) => <Stated row={row} value={row.base} /> },
    {
      key: "target",
      label: "After",
      numeric: true,
      value: (row) => comparedText(row.metric, row.target) ?? "missing",
      render: (row) => (
        <>
          <Stated row={row} value={row.target} />
          <span className="block text-xs text-ink-muted sm:hidden">Before: {comparedText(row.metric, row.base) ?? "not in the file"}</span>
        </>
      ),
    },
    { key: "difference", label: "Difference", numeric: true, help: "Calculated by ZoiQuest from the two files' figures, when both state one number from the same source and in the same unit.", value: (row) => row.difference ?? "missing", render: (row) => <Difference row={row} /> },
    {
      key: "change",
      label: "Change",
      from: "lg",
      value: (row) => COMPARISON_CHANGE[row.change],
      render: (row) => (
        <>
          <Badge tone={TONE[row.change] ?? "neutral"}>{COMPARISON_CHANGE[row.change]}</Badge>
          {row.reason && <span className="mt-1 block text-xs text-ink-muted">{COMPARISON_REASON[row.reason] ?? row.reason}</span>}
        </>
      ),
    },
  ];
  return (
    <div className="border-t border-line">
      <div className={FILTER_ROW}>
        <SearchBox label="Find a compared keyword" placeholder="Find a keyword" value={q} onSearch={setQ} className={cn(FILTER_SEARCH, "sm:max-w-64")} />
        {metrics.length > 1 && <Choice aria-label="Figure" value={metric} onChange={setMetric} empty="Any figure" options={metrics.map((m) => ({ value: m, label: METRIC_LABEL[m] ?? m }))} className={FILTER} />}
        <Choice aria-label="Change" value={change} onChange={setChange} empty="Any change" options={CHANGES.map((c) => ({ value: c, label: COMPARISON_CHANGE[c] }))} className={FILTER} />
        <Choice
          aria-label="Sort the comparison by"
          value={sort}
          onChange={setSort}
          options={[
            { value: "change", label: "Largest change" },
            { value: "keyword", label: "A to Z" },
          ]}
          className={cn(FILTER, "sm:ms-auto")}
        />
        <ExportMenu size="sm" about="the comparison" pending={exports.pending !== null} onSave={(format) => exports.save("comparison", format, filters)} />
      </div>
      {exports.error && <div className="px-5 pb-3"><ActionResult error={exports.error} /></div>}
      <SearchView query={list} part label="the compared keywords">
        {(data) =>
          data.items.length === 0 ? (
            <EmptyNote title="No keywords match these filters" />
          ) : (
            <div aria-busy={list.stale} className={cn("transition-opacity", list.stale && "opacity-60")}>
              <DataRows title="Compared keywords" columns={columns} rows={data.items} rowKey={(row) => `${row.keywordId}-${row.metric}`} />
              <CursorPager label="Compared keywords" page={pages.page} nextCursor={data.nextCursor} onNext={pages.next} onPrevious={pages.previous} total={null} shown={data.items.length} />
            </div>
          )
        }
      </SearchView>
    </div>
  );
}
