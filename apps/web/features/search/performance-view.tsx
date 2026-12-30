"use client";

import { CalendarDays, Plus, Upload } from "lucide-react";
import Link from "next/link";
import { useState } from "react";
import { Button } from "@/components/ui/button";
import { Card, CardHeader } from "@/components/ui/card";
import { ActionResult, CursorPager, TextLink } from "@/features/website/ui";
import { formatDate, formatNumber } from "@/lib/format";
import {
  METRIC_HELP,
  PERFORMANCE_REASON,
  PERFORMANCE_ROW,
  PERIOD_METRIC,
  connectionProblem,
  explainedNotes,
  movement,
  notJudgedText,
  percent,
  performanceName,
  periodChoices,
  periodFigure,
  periodText,
  readableDates,
  summaryLine,
  trendText,
  unstatedFigures,
  type AddResult,
  type Grouping,
  type Performance as PerformanceReport,
  type PerformanceRow,
  type PerformanceSummary,
  type PeriodComparison,
  type PeriodFigures,
  type PeriodMetric,
  type PeriodRow,
} from "@/lib/search";
import { cn } from "@/lib/utils";
import { ApiError, query } from "@/lib/website";
import { ConnectionHealth } from "./connection-health";
import { DataRows, OffsetPager, type DataColumn } from "./data-table";
import { ExportMenu } from "./export-menu";
import { SearchFrame } from "./frame";
import { useAddress, useExport, usePages, useProject, useProjectPath, useProjectQuery, useSearchAction, useSteady } from "./hooks";
import { PeriodComparisonPanel } from "./period-comparison";
import { SegmentFigures, SegmentSelect, useSegments } from "./segments";
import { SummaryKpi } from "./summary-kpi";
import { TrendCard } from "./trend-chart";
import { ActiveFilters, Chips, Choice, Details, EmptyNote, Field, Folded, KpiGrid, Move, Notice, SearchBox, SearchView, TextInput, ViewTabs, Welcome } from "./ui";

type Measured = Extract<PerformanceSummary, { available: true }>;
type Changes = Record<string, string | null>;
type View = "all" | "improving" | "declining" | "new" | "gone";
type RowOrder = "change" | "impressions" | "key";

const PAGE = 50;
const METRICS: PeriodMetric[] = ["clicks", "impressions", "ctr", "position"];
const SOURCES: { value: "gsc" | "import"; label: string }[] = [
  { value: "gsc", label: "Search Console" },
  { value: "import", label: "Imported file" },
];
const VIEWS: View[] = ["all", "improving", "declining", "new", "gone"];
/** The change each view lists, by the API's name. */
const CHANGE = { improving: "increased", declining: "decreased", new: "appeared", gone: "disappeared" } as const;
const TABLE: Record<Grouping, { tab: string; title: string; column: string; about: string }> = {
  query: { tab: "Searches", title: "Your searches", column: "Search", about: "What people typed when your website was shown. Choose a column's name to sort by it." },
  page: { tab: "Pages", title: "Your pages", column: "Page", about: "The pages of your website that were shown. Choose a column's name to sort by it." },
  country: { tab: "Countries", title: "Where people search from", column: "Country", about: "The countries your website was shown in. Choose a column's name to sort by it." },
  device: { tab: "Devices", title: "What people search on", column: "Device", about: "Computers, phones and tablets. Choose a column's name to sort by it." },
};
const NO_PERIOD = { days: null, start: null, end: null };

const oneOf = <V extends string>(value: string | null, options: readonly V[]): V | null => options.find((option) => option === value) ?? null;

/** How the website does in search: the totals, their days, and which searches gain and lose. */
export function PerformanceView() {
  const { project } = useProject();
  return <Performance key={project?.id} />;
}

function Performance() {
  const address = useAddress();
  const asked = {
    source: oneOf(address.get("source"), ["gsc", "import"]),
    importId: address.get("file"),
    days: address.get("days"),
    start: address.get("start"),
    end: address.get("end"),
  };
  const summary = useSteady(useProjectQuery<PerformanceSummary>(`/overview/performance${query(asked)}`));
  // Days without figures are the person's to change, so what was chosen stays on screen beside the reason.
  const refused = summary.error instanceof ApiError && summary.error.status === 422 ? summary.error : null;
  const known = summary.data ?? (refused ? summary.before : undefined);
  return (
    <SearchFrame
      title="Performance"
      description="How your website does in search: how often it is shown, how often people click, and at which position."
      figures
      // Without figures the page itself starts with this button.
      actions={
        known?.available ? (
          <Button asChild>
            <Link href="/search/import?kind=performance">
              <Upload aria-hidden /> Import a file
            </Link>
          </Button>
        ) : undefined
      }
    >
      {known && (known.available || known.reason !== "no_performance") && <Scope data={known} onChange={address.set} />}
      {refused ? (
        <Card role="alert">
          <EmptyNote
            line={false}
            title="There is nothing to show for this choice"
            actions={<Button onClick={() => address.set({ ...NO_PERIOD, source: null, file: null })}>Show the latest figures</Button>}
          >
            {readableDates(refused.message)}
          </EmptyNote>
        </Card>
      ) : (
        <SearchView figures query={summary} label="your performance">
          {(data) => (data.available ? <Figures summary={data} stale={summary.stale} /> : <NoFigures data={data} />)}
        </SearchView>
      )}
    </SearchFrame>
  );
}

// What is shown: the source, the file and the days ---------------------------------------------------

function Scope({ data, onChange }: { data: PerformanceSummary; onChange: (next: Changes) => void }) {
  const [choosing, setChoosing] = useState(false);
  const source = data.source ?? "gsc";
  const { options, active } = data.available ? periodChoices(data) : { options: [], active: null };
  const change = (next: Changes) => {
    setChoosing(false);
    onChange({ ...NO_PERIOD, ...next });
  };
  return (
    <Card aria-label="What is shown">
      <div className="flex flex-wrap items-center gap-x-5 gap-y-3 px-5 py-4 text-[0.8125rem]">
        <ViewTabs label="Where the figures come from" value={source} options={SOURCES} onChange={(next) => change({ source: next, file: null })} />
        {data.available && data.import && data.imports.length > 1 && (
          <label className="inline-flex max-w-full min-w-0 items-center gap-2">
            <span className="text-ink-soft">File</span>
            <Choice
              value={data.import.id}
              onChange={(file) => change({ source: "import", file })}
              options={data.imports.map((file) => ({ value: file.id, label: `${file.fileName}, imported ${formatDate(file.committedAt)}` }))}
              className="h-8 w-auto max-w-full min-w-0 text-[0.8125rem] sm:max-w-md"
            />
          </label>
        )}
        {data.available && data.dataRange.start !== data.dataRange.end && (
          <div className="flex flex-wrap items-center gap-1.5">
            <span className="me-1 text-ink-soft">Period</span>
            <Chips
              label="Period"
              value={choosing ? "" : (active ?? "")}
              options={options}
              onChange={(value) => change(value === "all" ? { start: data.dataRange.start, end: data.dataRange.end } : { days: value })}
            />
            <Button size="sm" aria-expanded={choosing} onClick={() => setChoosing(!choosing)}>
              <CalendarDays aria-hidden /> Choose dates
            </Button>
          </div>
        )}
      </div>
      {data.available && choosing && <Dates data={data} onShow={(start, end) => change({ start, end })} onClose={() => setChoosing(false)} />}
      {data.available && (
        <p className="border-t border-line px-5 py-2.5 text-xs text-ink-muted" aria-live="polite">
          {summaryLine(data)}
        </p>
      )}
    </Card>
  );
}

function Dates({ data, onShow, onClose }: { data: Measured; onShow: (start: string, end: string) => void; onClose: () => void }) {
  const [start, setStart] = useState(data.period.start);
  const [end, setEnd] = useState(data.period.end);
  const { dataRange } = data;
  const reversed = start !== "" && end !== "" && start > end;
  return (
    <form
      aria-label="Choose dates"
      className="flex flex-wrap items-end gap-3 border-t border-line bg-sunken/50 px-5 py-4"
      onSubmit={(event) => {
        event.preventDefault();
        onShow(start, end);
      }}
    >
      <Field label="First day" className="w-44">
        <TextInput type="date" required min={dataRange.start} max={dataRange.end} value={start} onChange={setStart} />
      </Field>
      <Field label="Last day" className="w-44">
        <TextInput type="date" required min={dataRange.start} max={dataRange.end} value={end} onChange={setEnd} />
      </Field>
      <Button type="submit" variant="primary" disabled={!start || !end || reversed}>Show these days</Button>
      <Button variant="ghost" onClick={onClose}>Cancel</Button>
      <p className={cn("basis-full text-xs", reversed ? "text-rose-deep" : "text-ink-muted")}>
        {reversed ? "The first day is after the last day." : `There are figures for ${periodText(dataRange.start, dataRange.end)}. They are compared with as many days just before, when there are that many.`}
      </p>
    </form>
  );
}

// Without figures ----------------------------------------------------------------------------------

function NoFigures({ data }: { data: Extract<PerformanceSummary, { available: false }> }) {
  const connect = (
    <Button asChild variant={data.source === "gsc" ? "primary" : "secondary"}>
      <Link href="/search/settings?tab=search-console">{data.health.configured ? "Connect Search Console" : "See how to connect Search Console"}</Link>
    </Button>
  );
  const importFile = (
    <Button asChild variant={data.source === "gsc" ? "secondary" : "primary"}>
      <Link href="/search/import?kind=performance">
        <Upload aria-hidden /> Import a performance file
      </Link>
    </Button>
  );
  if (data.reason === "no_performance") {
    return (
      <>
        <Welcome
          title="See how your website does in search"
          text="Import a file with your clicks and impressions, or connect Google Search Console, Google's free service for website owners. ZoiQuest only shows figures from one of the two; it never estimates them."
          actions={
            <>
              {importFile}
              {connect}
            </>
          }
          parts={METRICS.map((metric) => ({ title: PERIOD_METRIC[metric], text: METRIC_HELP[metric].text }))}
        />
        <Connection data={data} />
      </>
    );
  }
  if (data.source === "gsc") {
    return (
      <Connection data={data} reason={PERFORMANCE_REASON[data.reason]}>
        <div className="flex flex-wrap gap-2 border-t border-line px-5 py-4">
          {connect}
          {importFile}
        </div>
      </Connection>
    );
  }
  return (
    <Card>
      <EmptyNote line={false} title="No imported figures yet" actions={importFile}>
        {PERFORMANCE_REASON[data.reason] ?? data.reason} The Queries export of Search Console&apos;s performance report is one such file.
      </EmptyNote>
    </Card>
  );
}

function Connection({ data, reason, children }: { data: PerformanceSummary; reason?: string; children?: React.ReactNode }) {
  return (
    <Card>
      <CardHeader title="Google Search Console" description={reason} />
      <div className="border-t border-line px-5 py-4">
        <ConnectionHealth health={data.health} />
      </div>
      {children}
    </Card>
  );
}

// The figures --------------------------------------------------------------------------------------

/** The figures some row states. One that none does has nothing behind it, so it gets no card and no column. */
const statedMetrics = ({ stated }: PeriodFigures) => METRICS.filter((metric) => (metric === "ctr" ? stated.clicks > 0 && stated.impressions > 0 : stated[metric] > 0));

function Figures({ summary, stale }: { summary: Measured; stale: boolean }) {
  const metrics = statedMetrics(summary.totals);
  const unstated = summary.source === "import" ? unstatedFigures(summary.totals) : null;
  const scope = { source: summary.source, importId: summary.import?.id, start: summary.period.start, end: summary.period.end };
  const problem = summary.source === "gsc" ? connectionProblem(summary.health) : null;
  return (
    <>
      {problem && (
        <Notice tone="caution">
          {problem} <TextLink href="/search/settings?tab=search-console" inline>Search Console settings</TextLink>
        </Notice>
      )}
      <div aria-busy={stale} className={cn("space-y-6 transition-opacity", stale && "opacity-60")}>
        <section aria-label="Key figures" className="space-y-2">
          <KpiGrid>
            {metrics.map((metric) => (
              <SummaryKpi key={metric} summary={summary} metric={metric} />
            ))}
          </KpiGrid>
          {unstated && <p className="text-xs text-amber-deep">{unstated}</p>}
        </section>
        <TrendCard source={summary.source} trend={summary.trend} description={trendText(summary)} />
        <Rows summary={summary} metrics={metrics} />
      </div>
      <Folded title="By segment" description="Your searches split into groups, such as those with your brand's name and those without.">
        <SegmentFigures params={scope} />
      </Folded>
      <Folded title="Compare any two periods" description="Choose both periods yourself, and see every figure side by side.">
        <PeriodComparisonPanel key={summary.source} source={summary.source} />
      </Folded>
      {summary.source === "gsc" && (
        <Folded title="Where these figures come from" description="Your Google Search Console connection: the property, its last day and the next sync.">
          <div className="border-t border-line px-5 py-4">
            <ConnectionHealth health={summary.health} />
          </div>
        </Folded>
      )}
    </>
  );
}

// The searches, pages, countries and devices ---------------------------------------------------------

/** A page of rows with every filter the export takes too, so a file holds exactly what is on screen. */
function Rows({ summary, metrics }: { summary: Measured; metrics: PeriodMetric[] }) {
  const address = useAddress();
  const exports = useExport();
  const segments = useSegments();
  const { metric, period, previousPeriod } = summary;
  const file = summary.imports.find((f) => f.id === summary.import?.id);
  const groupings: Grouping[] = summary.source === "gsc" ? ["query", "page", "country", "device"] : file && file.rowShape !== "query" ? ["query", "page"] : ["query"];
  const by = oneOf(address.get("by"), groupings) ?? "query";
  const compared = summary.comparison.available && metric !== null;
  const view = (compared && oneOf(address.get("view"), VIEWS)) || "all";
  const q = address.get("q") ?? "";
  const segment = by === "query" ? (address.get("segment") ?? "") : "";
  const [one, more] = PERFORMANCE_ROW[by];

  const request = {
    source: summary.source,
    grouping: by,
    base: summary.previousImport?.id,
    target: summary.import?.id,
    baseStart: previousPeriod?.start,
    baseEnd: previousPeriod?.end,
    targetStart: period.start,
    targetEnd: period.end,
    minImpressions: summary.minImpressions,
    segment,
  };
  // The summary has counted every search. Pages, countries, devices and segments are counted when shown.
  const counted = useProjectQuery<PeriodComparison>(compared && (by !== "query" || segment) ? `/performance/comparison${query(request)}` : null);
  const counts = !compared ? null : by === "query" && !segment ? summary.counts : countsOf(counted.data, metric);
  const count = (key: "improving" | "declining" | "appeared" | "disappeared") => (q || !counts ? undefined : counts[key]);

  const sort = oneOf(address.get("sort"), ["clicks", "impressions", "ctr", "position", "key"]) ?? metric ?? metrics[0] ?? "impressions";
  const down = address.get("desc") === null ? sort !== "position" && sort !== "key" : address.get("desc") === "yes";
  const order: RowOrder = oneOf(address.get("order"), ["change", "impressions", "key"]) ?? "change";
  const all = { source: summary.source, importId: summary.import?.id, start: period.start, end: period.end, grouping: by, q, segment, sort, descending: down };
  const changed = { ...request, metric, change: view === "all" ? undefined : CHANGE[view], q, sort: order };
  const clear = () => address.set({ q: null, segment: null });
  const filters = [
    ...(q ? [{ key: "q", text: `Contains “${q}”`, onRemove: () => address.set({ q: null }) }] : []),
    ...(segment ? [{ key: "segment", text: `Segment: ${segments.data?.segments.find((s) => s.id === segment)?.name ?? "one segment"}`, onRemove: () => address.set({ segment: null }) }] : []),
  ];
  const shared = { by, metrics, filtered: filters.length > 0, onClear: clear };
  return (
    <Card>
      <CardHeader title={TABLE[by].title} description={view === "all" ? TABLE[by].about : VIEW_HELP[view](more, metric ?? "clicks")}>
        {groupings.length > 1 && (
          <ViewTabs label="Rows shown" value={by} options={groupings.map((value) => ({ value, label: TABLE[value].tab }))} onChange={(value) => address.set({ by: value === "query" ? null : value, q: null, segment: null })} />
        )}
        <ExportMenu
          size="sm"
          pending={exports.pending !== null}
          onSave={(format) => (view === "all" ? exports.save("performance", format, all) : exports.save("performance_comparison", format, changed))}
        />
      </CardHeader>
      {exports.error && <div className="px-5 pb-3"><ActionResult error={exports.error} /></div>}
      <div className="flex flex-wrap items-center gap-x-4 gap-y-2.5 px-5 pb-4">
        {compared && (
          <Chips
            label="Change"
            value={view}
            options={[
              { value: "all", label: "All" },
              { value: "improving", label: "Getting better", count: count("improving") },
              { value: "declining", label: "Getting worse", count: count("declining") },
              { value: "new", label: "New", count: count("appeared") },
              { value: "gone", label: "Gone", count: count("disappeared") },
            ]}
            onChange={(value) => address.set({ view: value === "all" ? null : value })}
          />
        )}
        <div className="flex min-w-0 flex-1 flex-wrap items-center gap-2 sm:justify-end">
          {(by === "query" || by === "page") && <SearchBox key={by} label={`Find a ${one}`} value={q} onSearch={(text) => address.set({ q: text })} className="min-w-44 flex-1 sm:max-w-64" />}
          {by === "query" && (segments.data?.segments.length ?? 0) > 0 && <SegmentSelect inline value={segment} onChange={(value) => address.set({ segment: value })} />}
          {(view === "improving" || view === "declining") && (
            <Choice
              aria-label="Sort by"
              value={order}
              onChange={(value) => address.set({ order: value === "change" ? null : value })}
              options={[
                { value: "change", label: "Largest change" },
                { value: "impressions", label: "Most impressions" },
                { value: "key", label: "A to Z" },
              ]}
              className="h-8 w-auto text-[0.8125rem]"
            />
          )}
        </div>
      </div>
      <ActiveFilters filters={filters} onClear={clear} />
      {view === "all" ? (
        <AllRows {...shared} request={all} before={previousPeriod !== null && summary.source === "gsc"} />
      ) : (
        <ChangedRows {...shared} request={changed} view={view} metric={metric!} gsc={summary.source === "gsc"} />
      )}
      {compared && counts && (
        <p className="border-t border-line px-5 py-3 text-xs text-ink-muted">
          Better and worse are judged by {metric}, against the period before. {notJudgedText(counts, summary.minImpressions, by)} A change is not proof of a trend.
        </p>
      )}
      {!compared && !summary.comparison.available && <p className="border-t border-line px-5 py-3 text-xs text-ink-muted">{readableDates(summary.comparison.message)}</p>}
    </Card>
  );
}

const VIEW_HELP: Record<Exclude<View, "all">, (more: string, metric: string) => string> = {
  improving: (more, metric) => `The ${more} with more ${metric} than in the period before.`,
  declining: (more, metric) => `The ${more} with fewer ${metric} than in the period before.`,
  new: (more) => `The ${more} in this period's figures that were not in the earlier ones.`,
  gone: (more) => `The ${more} in the earlier figures that are not in this period's.`,
};

function countsOf(data: PeriodComparison | undefined, metric: "clicks" | "impressions") {
  if (!data?.counts) return null;
  const { byMetric, appeared, disappeared, small, unchecked } = data.counts;
  return { improving: byMetric[metric].increased, declining: byMetric[metric].decreased, appeared, disappeared, small, unchecked };
}

interface Shared {
  by: Grouping;
  metrics: PeriodMetric[];
  request: Record<string, string | number | boolean | null | undefined>;
  filtered: boolean;
  onClear: () => void;
}

function Name({ by, text, keywordId }: { by: Grouping; text: string; keywordId: string | null }) {
  if (keywordId) return <TextLink href={`/search/keywords/${keywordId}`}>{text}</TextLink>;
  return <span className={by === "page" ? "break-all" : "wrap-anywhere"}>{performanceName(by, text)}</span>;
}

/** Follows a search that is not one of the project's keywords yet. */
function Follow({ text }: { text: string }) {
  const path = useProjectPath();
  const add = useSearchAction<AddResult>();
  const refused = add.error?.message ?? add.data?.invalid[0]?.reason;
  if (refused) return <span role="alert" className="text-xs text-rose-deep">{refused}</span>;
  return (
    <Button size="sm" variant="ghost" disabled={add.isPending} aria-label={`Add “${text}” to my keywords`} onClick={() => add.mutate({ path: path("/keywords"), body: { keywords: [{ text }], origin: "gsc" } })}>
      <Plus aria-hidden /> {add.isPending ? "Adding…" : "Add"}
    </Button>
  );
}

/** Offered only while some row is not followed: a column that says yes on every row says nothing. */
function followColumn<Row extends { keywordId: string | null }>(by: Grouping, rows: Row[], text: (row: Row) => string): DataColumn<Row>[] {
  if (by !== "query" || rows.every((row) => row.keywordId)) return [];
  return [
    {
      key: "follow",
      label: "My keywords",
      help: "Add a search to your keywords to follow it, sort it into lists and choose a page for it.",
      sortable: false,
      from: "sm",
      value: (row) => (row.keywordId ? "Added" : "Add"),
      render: (row) => (row.keywordId ? <span className="text-ink-muted">Added</span> : <Follow text={text(row)} />),
    },
  ];
}

const MISSING: Record<PeriodMetric, string> = { clicks: "Not stated", impressions: "Not stated", ctr: "Not known", position: "Not known" };
const NARROW: Record<PeriodMetric, DataColumn<unknown>["from"]> = { clicks: undefined, impressions: undefined, ctr: "md", position: "sm" };

/** Every row of the period, in the order of any figure. */
function AllRows({ by, metrics, request, filtered, onClear, before }: Shared & { before: boolean }) {
  const address = useAddress();
  const key = JSON.stringify(request);
  const [at, setAt] = useState({ key, offset: 0 });
  const offset = at.key === key ? at.offset : 0;
  const report = useSteady(useProjectQuery<PerformanceReport>(`/performance${query({ ...request, limit: PAGE, offset })}`));
  const [one, more] = PERFORMANCE_ROW[by];
  return (
    <SearchView query={report} part label={`your ${more}`}>
      {(data) => {
        const rows = data.rows ?? [];
        const columns: DataColumn<PerformanceRow>[] = [
          { key: "key", label: TABLE[by].column, value: (row) => performanceName(by, row.key), render: (row) => <Name by={by} text={row.key} keywordId={row.keywordId} /> },
          ...metrics.map(
            (metric): DataColumn<PerformanceRow> => ({
              key: metric,
              label: metric === "position" ? "Position" : PERIOD_METRIC[metric],
              help: METRIC_HELP[metric].text,
              numeric: true,
              lowFirst: metric === "position",
              missing: MISSING[metric],
              from: NARROW[metric],
              value: (row) => row[metric],
              render: (row) => periodFigure(metric, row[metric]),
            }),
          ),
          ...(before
            ? [{ key: "before", label: "Impressions before", help: "Impressions in the period before.", numeric: true, sortable: false, from: "xl", missing: "Not seen", value: (row) => row.previous?.impressions ?? null } satisfies DataColumn<PerformanceRow>]
            : []),
          ...followColumn(by, rows, (row) => row.key),
        ];
        return (
          <div aria-busy={report.stale} className={cn("transition-opacity", report.stale && "opacity-60")}>
            {rows.length === 0 && !filtered ? (
              <EmptyNote title={`No ${more} in this period`} />
            ) : (
              <DataRows
                title={TABLE[by].title}
                columns={columns}
                rows={rows}
                rowKey={(row) => row.key}
                sort={{ key: String(request.sort), down: Boolean(request.descending) }}
                onSort={(next) => address.set({ sort: next.key, desc: next.down ? "yes" : "no" })}
              >
                {rows.length === 0 && <NoMatch one={one} onClear={onClear} />}
              </DataRows>
            )}
            <OffsetPager label={TABLE[by].title} offset={offset} total={data.totalRows ?? 0} shown={rows.length} size={PAGE} onChange={(next) => setAt({ key, offset: next })} />
            {(data.notes ?? []).length > 0 && (
              <div className="border-t border-line px-5 py-3">
                <Details summary="About these figures">
                  <ul className="list-disc space-y-1 ps-5 text-ink-soft">
                    {data.totalsBasis && <li>The figures at the top are the {data.totalsBasis}. CTR and position are calculated from them.</li>}
                    {explainedNotes(data.notes!).map((note) => (
                      <li key={note}>{note}</li>
                    ))}
                  </ul>
                </Details>
              </div>
            )}
          </div>
        );
      }}
    </SearchView>
  );
}

function NoMatch({ one, onClear }: { one: string; onClear: () => void }) {
  return (
    <>
      <p>No {one} matches these filters.</p>
      <Button size="sm" className="mt-3" onClick={onClear}>Clear filters</Button>
    </>
  );
}

const NONE: Record<Exclude<View, "all">, (more: string, metric: string) => string> = {
  improving: (more, metric) => `No ${more} gained ${metric}`,
  declining: (more, metric) => `No ${more} lost ${metric}`,
  new: (more) => `No new ${more}`,
  gone: (more) => `No ${more} are gone`,
};

/** The rows that changed one way since the period before. */
function ChangedRows({ by, metrics, request, filtered, onClear, view, metric, gsc }: Shared & { view: Exclude<View, "all">; metric: "clicks" | "impressions"; gsc: boolean }) {
  const pages = usePages(JSON.stringify(request));
  const list = useSteady(useProjectQuery<{ items: PeriodRow[]; nextCursor: string | null }>(`/performance/comparison/rows${query({ ...request, cursor: pages.cursor, limit: PAGE })}`));
  const [one, more] = PERFORMANCE_ROW[by];
  return (
    <SearchView query={list} part label={`the changed ${more}`}>
      {(data) => {
        const columns = [...changeColumns(by, view, metric, metrics), ...followColumn(by, data.items, (row) => row.label)];
        return (
          <div aria-busy={list.stale} className={cn("transition-opacity", list.stale && "opacity-60")}>
            {data.items.length === 0 && !filtered ? (
              <EmptyNote title={NONE[view](more, metric)} />
            ) : (
              <DataRows title={TABLE[by].title} columns={columns} rows={data.items} rowKey={(row) => row.key}>
                {data.items.length === 0 && <NoMatch one={one} onClear={onClear} />}
              </DataRows>
            )}
            <CursorPager label={TABLE[by].title} page={pages.page} nextCursor={data.nextCursor} onNext={pages.next} onPrevious={pages.previous} total={null} shown={data.items.length} />
            {gsc && (view === "new" || view === "gone") && (
              <p className="border-t border-line px-5 py-3 text-xs text-ink-muted">
                Google leaves rare {by === "query" ? "searches" : "rows"} out of its lists. One that is missing from a period may still have been shown a few times.
              </p>
            )}
          </div>
        );
      }}
    </SearchView>
  );
}

function changeColumns(by: Grouping, view: Exclude<View, "all">, metric: "clicks" | "impressions", metrics: PeriodMetric[]): DataColumn<PeriodRow>[] {
  const name: DataColumn<PeriodRow> = { key: "key", label: TABLE[by].column, value: (row) => performanceName(by, row.label), render: (row) => <Name by={by} text={row.label} keywordId={row.keywordId} /> };
  const figure = (m: PeriodMetric, side: "base" | "target", more: Partial<DataColumn<PeriodRow>> = {}): DataColumn<PeriodRow> => ({
    key: `${side}-${m}`,
    label: `${m === "position" ? "Position" : PERIOD_METRIC[m]}${side === "base" ? " before" : ""}`,
    help: side === "target" ? METRIC_HELP[m].text : undefined,
    numeric: true,
    missing: MISSING[m],
    from: NARROW[m],
    value: (row) => row[side]?.[m] ?? null,
    render: (row) => periodFigure(m, row[side]?.[m]),
    ...more,
  });
  // One side only: what the row had in the period it is in.
  if (view === "new" || view === "gone") return [name, ...metrics.map((m) => figure(m, view === "new" ? "target" : "base"))];
  return [
    name,
    figure(metric, "target"),
    figure(metric, "base", { from: "sm" }),
    {
      key: "change",
      label: "Change",
      numeric: true,
      value: (row) => row.difference[metric],
      render: (row) => <Move value={movement(metric, row.difference[metric], row.percentChange[metric])} className="justify-end" />,
    },
    ...metrics
      .filter((m) => m !== metric)
      .map((m) =>
        figure(m, "target", {
          from: m === "ctr" ? "xl" : "lg",
          render: (row) => (
            <>
              {m === "ctr" ? percent(row.target?.ctr) : m === "position" ? row.target?.position?.toFixed(1) : formatNumber(row.target?.[m] ?? 0)}
              <Move value={movement(m, row.difference[m])} className="ms-2 text-xs" />
            </>
          ),
        }),
      ),
  ];
}
