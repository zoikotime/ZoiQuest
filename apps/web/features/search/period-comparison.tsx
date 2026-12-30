"use client";

import { useState } from "react";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { ActionResult, CursorPager } from "@/features/website/ui";
import { formatNumber } from "@/lib/format";
import {
  PERFORMANCE_ROW,
  PERIOD_CHANGE,
  PERIOD_METRIC,
  explainedNotes,
  importFileLabel,
  leftOutText,
  many,
  movement,
  performanceName,
  periodDifference,
  periodFields,
  periodFigure,
  periodMissing,
  periodPreset,
  periodText,
  readableDates,
  type ComparedPeriod,
  type ComparisonDates,
  type Grouping,
  type PeriodChange,
  type PeriodComparison,
  type PeriodMetric,
  type PeriodRow,
} from "@/lib/search";
import type { Tone } from "@/lib/status";
import { cn } from "@/lib/utils";
import { query } from "@/lib/website";
import { DataRows, type DataColumn } from "./data-table";
import { ExportMenu } from "./export-menu";
import { useExport, usePages, useProjectQuery, useSteady } from "./hooks";
import { SegmentSelect } from "./segments";
import { Choice, Details, EmptyNote, FILTER, FILTER_ROW, FILTER_SEARCH, Field, MetricName, Move, Notice, SearchBox, SearchView, TABLE, TextInput } from "./ui";

type Source = "gsc" | "import";
type Sort = "change" | "impressions" | "key";

const NO_FILES = { base: "", target: "" };
const DEFAULT_MINIMUM = 10;
const METRICS: PeriodMetric[] = ["clicks", "impressions", "ctr", "position"];
const CHANGES: PeriodChange[] = ["increased", "decreased", "unchanged", "appeared", "disappeared", "not_comparable", "small", "unchecked"];
const DIRECTIONS = ["increased", "decreased", "unchanged", "not_comparable"] as const;
const TONE: Partial<Record<PeriodChange, Tone>> = { increased: "info", decreased: "info", not_comparable: "caution", unchecked: "caution" };
const COLUMN: Record<Grouping, string> = { query: "Search", page: "Page", country: "Country", device: "Device" };

/**
 * Two periods of one source side by side: Search Console periods of the linked property, or imported
 * performance files. Rows missing from a period are shown as missing, never as 0, and rows below the
 * stated minimum of impressions are not counted as changes.
 */
export function PeriodComparisonPanel({ source }: { source: Source }) {
  const [grouping, setGrouping] = useState<Grouping>("query");
  const [files, setFiles] = useState(NO_FILES);
  // Null while the person has typed no dates: the comparison then chooses both periods by itself.
  const [typed, setTyped] = useState<ComparisonDates | null>(null);
  const [periods, setPeriods] = useState<ComparisonDates | null>(null);
  const [typedMinimum, setTypedMinimum] = useState(String(DEFAULT_MINIMUM));
  const [minimum, setMinimum] = useState(DEFAULT_MINIMUM);
  const [segment, setSegment] = useState("");
  const request = {
    source,
    grouping,
    base: files.base,
    target: files.target,
    ...periods,
    minImpressions: minimum,
    // Segments group searches, so only a comparison of searches can be limited to one.
    segment: grouping === "query" ? segment : "",
  };
  const summary = useSteady(useProjectQuery<PeriodComparison>(`/performance/comparison${query(request)}`));
  const data = summary.data;
  // Two sides that cannot be compared have no result, but the choices stay there to be changed.
  const known = data ?? summary.before;
  const apply = (next: ComparisonDates | null) => {
    setTyped(next);
    setPeriods(next);
  };
  // Each file with its stated source and how its rows are cut: files cut differently are not compared.
  const fileOptions = (known?.imports ?? []).map((file) => ({ value: file.id, label: importFileLabel(file) }));
  // Newest first: by default the newest file is compared with the one before, as the API chooses.
  const shownFiles = {
    base: files.base || known?.base?.file?.id || fileOptions[1]?.value || "",
    target: files.target || known?.target?.file?.id || fileOptions[0]?.value || "",
  };
  const rangeOf = (fileId: string) => (source === "gsc" ? known?.dataRange : [known?.base, known?.target].find((side) => side?.file?.id === fileId)?.fileRange);
  // Another file has days of its own, so dates typed for the one before no longer apply.
  const choose = (next: typeof files) => {
    setFiles(next);
    apply(null);
  };
  const dates = periodFields(typed, data);
  const chosen = typed !== null || files.base !== "" || files.target !== "";
  const groupings: Grouping[] = source === "gsc" ? ["query", "page", "country", "device"] : ["query", "page"];
  return (
    <>
      <form
        aria-label="Compare two periods"
        className="space-y-4 border-t border-line bg-sunken/50 px-5 py-4"
        onSubmit={(event) => {
          event.preventDefault();
          setPeriods(typed);
          const parsed = Number(typedMinimum);
          const valid = typedMinimum.trim() !== "" && Number.isInteger(parsed) && parsed >= 0;
          setMinimum(valid ? Math.min(parsed, 1_000_000) : DEFAULT_MINIMUM);
          if (!valid) setTypedMinimum(String(DEFAULT_MINIMUM));
        }}
      >
        <div className="grid gap-4 lg:grid-cols-2">
          <div className="space-y-3">
            {fileOptions.length > 1 && (
              <Field label="Base file (before)">
                <Choice value={shownFiles.base} options={fileOptions} onChange={(base) => choose({ ...shownFiles, base })} />
              </Field>
            )}
            <PeriodInputs label="Base period (before)" first={dates.baseStart} last={dates.baseEnd} range={rangeOf(shownFiles.base)} onChange={(baseStart, baseEnd) => setTyped({ ...dates, baseStart, baseEnd })} />
          </div>
          <div className="space-y-3">
            {fileOptions.length > 1 && (
              <Field label="Compared file (after)">
                <Choice value={shownFiles.target} options={fileOptions} onChange={(target) => choose({ ...shownFiles, target })} />
              </Field>
            )}
            <PeriodInputs label="Compared period (after)" first={dates.targetStart} last={dates.targetEnd} range={rangeOf(shownFiles.target)} onChange={(targetStart, targetEnd) => setTyped({ ...dates, targetStart, targetEnd })} />
          </div>
        </div>
        <div className="flex flex-wrap items-start gap-3">
          <Field label="Compare" className="w-40">
            <Choice value={grouping} onChange={(value) => setGrouping(value as Grouping)} options={groupings.map((value) => ({ value, label: capital(PERFORMANCE_ROW[value][1]) }))} />
          </Field>
          {grouping === "query" && <div className="w-52"><SegmentSelect value={segment} onChange={setSegment} /></div>}
          <Field label="Minimum impressions" hint="Rows shown fewer times in both periods are not judged." className="w-52">
            <TextInput type="number" min={0} max={1_000_000} step={1} value={typedMinimum} onChange={setTypedMinimum} />
          </Field>
        </div>
        <div className="flex flex-wrap items-center gap-2">
          <Button type="submit" variant="primary">Compare</Button>
          {source === "gsc" &&
            known?.dataRange &&
            [7, 28].map((days) => {
              const preset = periodPreset(known.dataRange!, days);
              return (
                <Button key={days} disabled={!preset} onClick={() => preset && apply(preset)}>
                  Last {days} days against the {days} before
                </Button>
              );
            })}
          {chosen && (
            <Button variant="ghost" onClick={() => choose(NO_FILES)}>
              Back to the latest periods
            </Button>
          )}
        </div>
        {data?.noImpressions && (
          <Notice tone="caution" className="flex flex-wrap items-center gap-2">
            <span>The rows state no impressions, so they cannot be checked against this minimum.</span>
            <Button
              size="sm"
              onClick={() => {
                setTypedMinimum("0");
                setMinimum(0);
              }}
            >
              Compare with no minimum
            </Button>
          </Notice>
        )}
      </form>
      <SearchView
        query={summary}
        part
        label="the comparison"
        missing={(error) => (error.status === 409 || error.status === 422 ? { title: "These periods cannot be compared", reason: readableDates(error.message) } : null)}
      >
        {(result) =>
          result.available ? (
            <div aria-busy={summary.stale} className={cn("transition-opacity", summary.stale && "opacity-60")}>
              <Summary data={result} />
              <Rows key={grouping} request={request} grouping={grouping} />
            </div>
          ) : (
            <EmptyNote title="There is nothing to compare yet">{result.message && readableDates(result.message)}</EmptyNote>
          )
        }
      </SearchView>
    </>
  );
}

const capital = (text: string) => text.charAt(0).toUpperCase() + text.slice(1);

function PeriodInputs({ label, first, last, range, onChange }: { label: string; first: string; last: string; range: { start: string; end: string } | null | undefined; onChange: (first: string, last: string) => void }) {
  return (
    <fieldset className="text-[0.8125rem]">
      <legend className="mb-1 font-medium text-ink">{label}</legend>
      {/* Two date fields side by side need 344 pixels: on a narrow screen "to" and the last day go to a second line. */}
      <div className="flex flex-wrap items-center gap-1.5">
        <label>
          <span className="sr-only">{label}: first day</span>
          <TextInput type="date" value={first} min={range?.start} max={range?.end} onChange={(value) => onChange(value, last)} className="w-40" />
        </label>
        <span className="flex items-center gap-1.5">
          <span className="text-ink-soft">to</span>
          <label>
            <span className="sr-only">{label}: last day</span>
            <TextInput type="date" value={last} min={range?.start} max={range?.end} onChange={(value) => onChange(first, value)} className="w-40" />
          </label>
        </span>
      </div>
      {range && <p className="mt-1 text-xs text-ink-muted">There are figures for {periodText(range.start, range.end)}.</p>}
    </fieldset>
  );
}

function periodWords(side: ComparedPeriod, source: Source) {
  const parts = [`${periodText(side.start, side.end)}, ${many(side.days, "day", "days")}`];
  if (side.file) parts.push(`${side.file.fileName}${side.file.declaredSource ? ` (${side.file.declaredSource})` : ""}`);
  if (side.daysWithData !== null && (source === "gsc" || side.daysWithData < side.days)) parts.push(`figures on ${formatNumber(side.daysWithData)} of them`);
  if (side.recentDays) parts.push(`${formatNumber(side.recentDays)} recent, Google may still revise them`);
  if (side.leftOut) parts.push(leftOutText(side.leftOut));
  return parts.join(" · ");
}

function TotalCell({ side, metric, empty }: { side: ComparedPeriod; metric: PeriodMetric; empty: string }) {
  const shown = periodFigure(metric, side.totals[metric]);
  if (shown === null) return <span className="text-ink-muted">{side.totals.rows === 0 ? empty : periodMissing(side.totals, metric, empty)}</span>;
  return shown;
}

function Summary({ data }: { data: PeriodComparison }) {
  const base = data.base!;
  const target = data.target!;
  const counts = data.counts!;
  const [, more] = PERFORMANCE_ROW[data.grouping];
  // A segment without a search in a period has no figures there: not available, never 0.
  const empty = data.segment ? `No ${data.segment.name} search in this period` : "No figures in this period";
  return (
    <div className="space-y-4 border-t border-line py-4 text-[0.8125rem]">
      <div className="space-y-3 px-5">
        {data.segment && (
          <p>
            Only the searches of the <span className="font-medium">{data.segment.name}</span> segment.
          </p>
        )}
        <dl className="grid gap-x-6 gap-y-2 md:grid-cols-2">
          <div>
            <dt className="font-medium text-ink">Before</dt>
            <dd className="text-ink-soft">{periodWords(base, data.source)}</dd>
          </div>
          <div>
            <dt className="font-medium text-ink">After</dt>
            <dd className="text-ink-soft">{periodWords(target, data.source)}</dd>
          </div>
        </dl>
        {(data.cautions ?? []).map((note) => (
          <Notice key={note} tone="caution">{readableDates(note)}</Notice>
        ))}
      </div>
      <div className={cn(TABLE.region, "border-b")} role="region" aria-label="Totals of the two periods" tabIndex={0}>
        <table className={TABLE.table}>
          <caption className="sr-only">Totals of the two periods, and the calculated differences</caption>
          <thead className={TABLE.head}>
            <tr>
              <th scope="col" className={TABLE.th}>All together</th>
              <th scope="col" className={cn(TABLE.th, "text-end max-sm:hidden")}>Before</th>
              <th scope="col" className={cn(TABLE.th, "text-end")}>After</th>
              <th scope="col" className={cn(TABLE.th, "text-end")}>Difference</th>
            </tr>
          </thead>
          <tbody>
            {METRICS.map((metric) => (
              <tr key={metric} className={TABLE.row}>
                <th scope="row" className={cn(TABLE.td, "font-medium text-ink")}><MetricName term={metric}>{PERIOD_METRIC[metric]}</MetricName></th>
                <td className={cn(TABLE.td, TABLE.number, "max-sm:hidden")}><TotalCell side={base} metric={metric} empty={empty} /></td>
                <td className={cn(TABLE.td, TABLE.number)}>
                  <TotalCell side={target} metric={metric} empty={empty} />
                  <span className="block text-xs text-ink-muted sm:hidden">Before: <TotalCell side={base} metric={metric} empty="none" /></span>
                </td>
                <td className={cn(TABLE.td, TABLE.number)}>
                  <Move value={movement(metric, data.difference?.[metric], metric === "clicks" || metric === "impressions" ? data.percentChange?.[metric] : null)} className="justify-end" />
                  {periodDifference(metric, data.difference?.[metric]) === null && <span className="text-ink-muted">Not known</span>}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      <div className="space-y-3 px-5">
        <dl className="flex flex-wrap gap-x-8 gap-y-2">
          {(
            [
              [`${capital(more)} in both`, counts.inBoth],
              ["New", counts.appeared],
              ["Gone", counts.disappeared],
              ["Too few impressions to judge", counts.small],
              ["Impressions not stated", counts.unchecked],
            ] as const
          ).map(([label, value]) => (
            <div key={label}>
              <dt className="text-xs text-ink-muted">{label}</dt>
              <dd className="text-base font-semibold text-ink">{formatNumber(value)}</dd>
            </div>
          ))}
        </dl>
        <Details summary="How many went up and down, by figure">
          <div className="overflow-x-auto rounded-md border border-line" role="region" aria-label="Changes by figure" tabIndex={0}>
            <table className={TABLE.table}>
              <caption className="sr-only">{capital(more)} in both periods, by figure and direction of change</caption>
              <thead className={TABLE.head}>
                <tr>
                  <th scope="col" className={TABLE.th}>{capital(more)} in both periods</th>
                  {DIRECTIONS.map((direction) => (
                    <th key={direction} scope="col" className={cn(TABLE.th, "text-end")}>{PERIOD_CHANGE[direction]}</th>
                  ))}
                </tr>
              </thead>
              <tbody>
                {METRICS.map((metric) => (
                  <tr key={metric} className={TABLE.row}>
                    <th scope="row" className={cn(TABLE.td, "font-medium text-ink")}>{PERIOD_METRIC[metric]}</th>
                    {DIRECTIONS.map((direction) => (
                      <td key={direction} className={cn(TABLE.td, TABLE.number)}>{formatNumber(counts.byMetric[metric][direction])}</td>
                    ))}
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </Details>
        <Details summary="How the periods are compared">
          <ul className="list-disc space-y-1 ps-5 text-ink-soft">
            <li>{data.threshold}</li>
            <li>
              Totals are {data.totalsBasis}
              {data.property ? ` (${data.property.siteUrl})` : ""}. {data.method}
            </li>
            {explainedNotes(data.limitations ?? []).map((note) => (
              <li key={note}>{note}</li>
            ))}
          </ul>
        </Details>
      </div>
    </div>
  );
}

function Rows({ request, grouping }: { request: Record<string, string | number>; grouping: Grouping }) {
  const [metric, setMetric] = useState<PeriodMetric>("clicks");
  const [change, setChange] = useState("");
  const [q, setQ] = useState("");
  const [sort, setSort] = useState<Sort>("change");
  const exports = useExport();
  const filters = { ...request, metric, change, q, sort };
  const pages = usePages(JSON.stringify(filters));
  const list = useSteady(useProjectQuery<{ items: PeriodRow[]; nextCursor: string | null }>(`/performance/comparison/rows${query({ ...filters, cursor: pages.cursor, limit: 50 })}`));
  const [one, more] = PERFORMANCE_ROW[grouping];
  const context: PeriodMetric = metric === "impressions" ? "clicks" : "impressions";
  const side = (name: "base" | "target", label: string): DataColumn<PeriodRow> => ({
    key: name,
    label,
    numeric: true,
    // On a phone the figure before is said under the one after it.
    from: name === "base" ? "sm" : undefined,
    value: (row) => row[name]?.[metric] ?? "missing",
    render: (row) => {
      const shown = periodFigure(metric, row[name]?.[metric]);
      const beside = periodFigure(context, row[name]?.[context]);
      return (
        <>
          {shown ?? <span className="text-ink-muted">{periodMissing(row[name], metric, "Not in this period")}</span>}
          {shown !== null && beside !== null && <span className="block text-xs text-ink-muted">{`${beside} ${context}`}</span>}
          {name === "target" && <span className="block text-xs text-ink-muted sm:hidden">Before: {periodFigure(metric, row.base?.[metric]) ?? "none"}</span>}
        </>
      );
    },
  });
  const columns: DataColumn<PeriodRow>[] = [
    { key: "key", label: COLUMN[grouping], value: (row) => row.label, render: (row) => <span className={grouping === "page" ? "break-all" : "wrap-anywhere"}>{performanceName(grouping, row.label)}</span> },
    side("base", `${PERIOD_METRIC[metric]} before`),
    side("target", `${PERIOD_METRIC[metric]} after`),
    {
      key: "difference",
      label: "Difference",
      numeric: true,
      value: (row) => row.difference[metric] ?? "missing",
      render: (row) =>
        row.difference[metric] === null ? (
          <span className="text-ink-muted">
            Not calculated
            <span className="block text-xs md:hidden">{PERIOD_CHANGE[row.change]}</span>
          </span>
        ) : (
          <Move value={movement(metric, row.difference[metric], metric === "clicks" || metric === "impressions" ? row.percentChange[metric] : null)} className="justify-end" />
        ),
    },
    { key: "change", label: "Change", from: "md", value: (row) => PERIOD_CHANGE[row.change], render: (row) => <Badge tone={TONE[row.change] ?? "neutral"}>{PERIOD_CHANGE[row.change]}</Badge> },
  ];
  return (
    <div className="border-t border-line">
      <div className={FILTER_ROW}>
        <Choice aria-label="Figure" value={metric} onChange={(value) => setMetric(value as PeriodMetric)} options={METRICS.map((m) => ({ value: m, label: PERIOD_METRIC[m] }))} className={FILTER} />
        <Choice aria-label="Change" value={change} onChange={setChange} empty="Any change" options={CHANGES.map((c) => ({ value: c, label: PERIOD_CHANGE[c] }))} className={FILTER} />
        {(grouping === "query" || grouping === "page") && <SearchBox label={`Find a compared ${one}`} placeholder={`Find a ${one}`} value={q} onSearch={setQ} className={cn(FILTER_SEARCH, "sm:max-w-64")} />}
        <Choice
          aria-label="Sort the comparison by"
          value={sort}
          onChange={(value) => setSort(value as Sort)}
          options={[
            { value: "change", label: "Largest change" },
            { value: "impressions", label: "Most impressions" },
            { value: "key", label: "A to Z" },
          ]}
          className={cn(FILTER, "sm:ms-auto")}
        />
        <ExportMenu size="sm" about="the comparison" pending={exports.pending !== null} onSave={(format) => exports.save("performance_comparison", format, filters)} />
      </div>
      {exports.error && <div className="px-5 pb-3"><ActionResult error={exports.error} /></div>}
      <SearchView query={list} part label="the compared rows">
        {(data) =>
          data.items.length === 0 ? (
            <EmptyNote title={`No ${more} match these filters`} />
          ) : (
            <div aria-busy={list.stale} className={cn("transition-opacity", list.stale && "opacity-60")}>
              <DataRows title="Compared rows" columns={columns} rows={data.items} rowKey={(row) => row.key} />
              <CursorPager label="Compared rows" page={pages.page} nextCursor={data.nextCursor} onNext={pages.next} onPrevious={pages.previous} total={null} shown={data.items.length} />
            </div>
          )
        }
      </SearchView>
    </div>
  );
}
