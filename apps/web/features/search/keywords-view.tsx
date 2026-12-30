"use client";

import { ListPlus, Plus, SlidersHorizontal, Tag, Trash2, Upload } from "lucide-react";
import Link from "next/link";
import { useState, type ReactNode } from "react";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardHeader } from "@/components/ui/card";
import { ActionResult, CursorPager, TextLink, useCursor } from "@/features/website/ui";
import { countryName } from "@/lib/countries";
import { formatCount, formatDate, formatNumber } from "@/lib/format";
import {
  INTENTS,
  INTENT_LABEL,
  METRIC_HELP,
  ORIGIN_LABEL,
  metricText,
  periodText,
  revisableText,
  type KeywordList,
  type KeywordPage,
  type KeywordRow,
  type KeywordSort,
  type MetricValue,
  type Page,
  type TopicDetail,
} from "@/lib/search";
import { cn } from "@/lib/utils";
import { query } from "@/lib/website";
import { DataRows, type DataColumn } from "./data-table";
import { ExportMenu } from "./export-menu";
import { SearchFrame } from "./frame";
import { useAddress, useExport, useProject, useProjectPath, useProjectQuery, useSearchAction, useSteady } from "./hooks";
import { ListChoice, useListChoice } from "./list-choice";
import { SegmentSelect, useSegments } from "./segments";
import {
  ActiveFilters,
  Choice,
  DANGER,
  EmptyNote,
  FILTER,
  FILTER_ROW,
  FILTER_SEARCH,
  Field,
  IntentBadge,
  Notice,
  OriginBadge,
  SearchBox,
  SearchView,
  Welcome,
  languageName,
} from "./ui";

const FILTERS = ["q", "intent", "listId", "origin", "mapped", "clustered", "hasMetrics", "segment", "clusterId", "topicId"] as const;
type Filter = (typeof FILTERS)[number];
/** The filters in use, as the page's address has them. */
type Filters = Partial<Record<Filter, string>>;
const YES_NO: Filter[] = ["mapped", "clustered", "hasMetrics"];
/** Shown only after "More filters". */
const MORE: Filter[] = ["origin", "mapped", "clustered", "hasMetrics", "segment"];

/** The API's form of the filters: only the ones set, with yes and no as true and false. */
function filterParams(filters: Filters): Record<string, string | boolean> {
  return Object.fromEntries(FILTERS.flatMap((key) => (filters[key] ? [[key, YES_NO.includes(key) ? filters[key] === "yes" : filters[key]]] : [])));
}

/** The orders to choose from: which way round each starts, and what it needs. */
const SORTS: { value: KeywordSort; label: string; desc: boolean; needs?: "searchConsole" | "search_volume" | "keyword_difficulty" | "cpc" }[] = [
  { value: "text", label: "A to Z", desc: false },
  { value: "newest", label: "Newest first", desc: true },
  { value: "oldest", label: "Oldest first", desc: false },
  { value: "words", label: "Fewest words", desc: false },
  { value: "volume", label: "Highest search volume", desc: true, needs: "search_volume" },
  { value: "difficulty", label: "Lowest difficulty", desc: false, needs: "keyword_difficulty" },
  { value: "cpc", label: "Highest CPC", desc: true, needs: "cpc" },
  { value: "clicks", label: "Most clicks", desc: true, needs: "searchConsole" },
  { value: "impressions", label: "Most impressions", desc: true, needs: "searchConsole" },
  { value: "position", label: "Best position", desc: false, needs: "searchConsole" },
];

export function KeywordsView() {
  const { project } = useProject();
  return (
    <SearchFrame
      title="My keywords"
      description="The keywords you follow, with what is known about each one."
      // Without keywords the page itself starts with these buttons.
      actions={
        project && project.keywordCount > 0 ? (
          <>
            <Button asChild>
              <Link href="/search/import">
                <Upload aria-hidden /> Import a file
              </Link>
            </Button>
            <Button asChild variant="primary">
              <Link href="/search/discover">
                <Plus aria-hidden /> Add keywords
              </Link>
            </Button>
          </>
        ) : undefined
      }
    >
      <Keywords />
    </SearchFrame>
  );
}

function Keywords() {
  const address = useAddress();
  const { project } = useProject();
  const cursor = useCursor();
  const filters: Filters = Object.fromEntries(FILTERS.flatMap((key) => (address.get(key) ? [[key, address.get(key)]] : [])));
  // Until an order is chosen the API picks one: the keywords something is known about come first.
  const asked = SORTS.find((s) => s.value === address.get("sort"));
  const turned = asked ? address.get("desc") : null;
  const page = useSteady(
    useProjectQuery<KeywordPage>(
      `/keywords${query({ ...filterParams(filters), sort: asked?.value ?? "auto", desc: turned === null ? undefined : turned === "yes", cursor: cursor.cursor, limit: 25 })}`,
    ),
  );
  const order = page.data?.order ?? { sort: asked?.value ?? "text", desc: turned === null ? (asked?.desc ?? false) : turned === "yes" };
  const change = (next: Record<string, string | null | undefined>) => {
    address.set(next);
    cursor.reset();
  };
  const clear = () => change(Object.fromEntries(FILTERS.map((key) => [key, null])));
  const filtered = Object.keys(filters).length > 0;
  const none = page.data !== undefined && page.data.items.length === 0 && !filtered && cursor.page === 1;
  if (none) return <NoKeywords />;
  return (
    <>
      <Card>
        <Toolbar filters={filters} sort={order.sort} desc={order.desc} page={page.data} onChange={change} onClear={clear} />
        <SearchView query={page} part label="your keywords">
          {(data) => (
            <KeywordTable
              // Another project's keywords must not stay ticked.
              key={project?.id}
              data={data}
              filters={filters}
              sort={{ key: order.sort, down: order.desc }}
              stale={page.stale}
              onSort={(next) => change({ sort: next.key, desc: next.down ? "yes" : "no" })}
              onClear={clear}
              pager={
                <CursorPager
                  label="Keywords"
                  page={cursor.page}
                  nextCursor={data.nextCursor}
                  onNext={cursor.next}
                  onPrevious={cursor.previous}
                  total={data.total}
                  shown={data.items.length}
                />
              }
            />
          )}
        </SearchView>
      </Card>
      <VariantGroups />
    </>
  );
}

function NoKeywords() {
  return (
    <Welcome
      title="You have no keywords yet"
      text="Keywords are the words people type into a search engine. Add the ones your customers would use, and see what is known about each."
      actions={
        <>
          <Button asChild variant="primary">
            <Link href="/search/discover">
              <Plus aria-hidden /> Get keyword ideas
            </Link>
          </Button>
          <Button asChild>
            <Link href="/search/discover?mode=enter">Type or paste them</Link>
          </Button>
          <Button asChild>
            <Link href="/search/import">
              <Upload aria-hidden /> Import a file
            </Link>
          </Button>
        </>
      }
      parts={[
        { title: "What people want", text: "Whether searchers want to learn, compare or buy, so you know which page to make." },
        { title: "How many search for it", text: "Search volume, difficulty and CPC, when a file you import states them." },
        { title: "How you do for it", text: "Clicks, impressions and position, when Search Console is connected." },
        { title: "What belongs together", text: "Similar keywords in groups, as one page can often serve them all." },
      ]}
    />
  );
}

// Filters ------------------------------------------------------------------------------------------

const choices = (yes: string, no: string) => [
  { value: "yes", label: yes },
  { value: "no", label: no },
];
const YES_NO_TEXT: Record<string, { label: string; yes: string; no: string }> = {
  mapped: { label: "Page", yes: "Has a page", no: "No page yet" },
  clustered: { label: "Keyword group", yes: "In a group", no: "In no group" },
  hasMetrics: { label: "Imported figures", yes: "Has imported figures", no: "No imported figures" },
};

function Toolbar({
  filters,
  sort,
  desc,
  page,
  onChange,
  onClear,
}: {
  filters: Filters;
  sort: KeywordSort;
  desc: boolean;
  page: KeywordPage | undefined;
  onChange: (next: Record<string, string | null | undefined>) => void;
  onClear: () => void;
}) {
  const lists = useProjectQuery<{ items: KeywordList[] }>("/lists");
  const segments = useSegments();
  const exports = useExport();
  const topic = useProjectQuery<TopicDetail>(filters.topicId ? `/topics/${filters.topicId}` : null);
  const hidden = MORE.filter((key) => filters[key]).length;
  const [more, setMore] = useState(hidden > 0);
  const linked = page?.items.some((k) => k.searchConsole !== null) ?? false;
  const offered = SORTS.filter((s) => s.value === sort || !s.needs || (s.needs === "searchConsole" ? linked : page?.metricsAvailable.includes(s.needs)));
  const words: Record<Filter, (value: string) => string> = {
    q: (v) => `Contains “${v}”`,
    intent: (v) => `Intent: ${INTENT_LABEL[v] ?? v}`,
    listId: (v) => `List: ${lists.data?.items.find((l) => l.id === v)?.name ?? "one list"}`,
    origin: (v) => `Source: ${ORIGIN_LABEL[v] ?? v}`,
    mapped: (v) => (v === "yes" ? YES_NO_TEXT.mapped.yes : YES_NO_TEXT.mapped.no),
    clustered: (v) => (v === "yes" ? YES_NO_TEXT.clustered.yes : YES_NO_TEXT.clustered.no),
    hasMetrics: (v) => (v === "yes" ? YES_NO_TEXT.hasMetrics.yes : YES_NO_TEXT.hasMetrics.no),
    segment: (v) => `Segment: ${segments.data?.segments.find((s) => s.id === v)?.name ?? "one segment"}`,
    clusterId: (v) => `Group: ${page?.items.find((k) => k.cluster?.id === v)?.cluster?.name ?? "one group"}`,
    topicId: () => `Topic: ${topic.data?.name ?? "one topic"}`,
  };
  return (
    <>
      <div className={FILTER_ROW}>
        <SearchBox label="Search your keywords" value={filters.q ?? ""} onSearch={(q) => onChange({ q })} className={cn(FILTER_SEARCH, "sm:max-w-72")} />
        <Choice
          aria-label="Intent"
          value={filters.intent ?? ""}
          onChange={(intent) => onChange({ intent })}
          empty="Any intent"
          options={[...INTENTS, "unclassified"].map((value) => ({ value, label: INTENT_LABEL[value] }))}
          className={FILTER}
        />
        {(lists.data?.items.length ?? 0) > 0 && (
          <Choice
            aria-label="List"
            value={filters.listId ?? ""}
            onChange={(listId) => onChange({ listId })}
            empty="Any list"
            options={(lists.data?.items ?? []).map((l) => ({ value: l.id, label: l.name }))}
            className={cn(FILTER, "sm:max-w-48")}
          />
        )}
        <Button size="sm" aria-expanded={more} onClick={() => setMore(!more)}>
          <SlidersHorizontal aria-hidden /> More filters{hidden > 0 && ` (${hidden})`}
        </Button>
        <Choice
          aria-label="Sort by"
          value={sort}
          onChange={(value) => onChange({ sort: value, desc: null })}
          options={offered.map((s) => ({ value: s.value, label: s.value === sort && desc !== s.desc ? `${s.label}, reversed` : s.label }))}
          className={cn(FILTER, "sm:ms-auto")}
        />
        <ExportMenu size="sm" pending={exports.pending !== null} disabled={!page || page.total === 0} onSave={(format) => exports.save("keywords", format, filterParams(filters))} />
      </div>
      {exports.error && <div className="px-5 pb-3"><ActionResult error={exports.error} /></div>}
      {more && (
        <div className="grid gap-3 border-t border-line bg-sunken/50 px-5 py-4 sm:grid-cols-2 lg:grid-cols-3 xl:grid-cols-5" role="group" aria-label="More filters">
          <Field label="Source">
            <Choice value={filters.origin ?? ""} onChange={(origin) => onChange({ origin })} empty="Any source" options={Object.entries(ORIGIN_LABEL).map(([value, label]) => ({ value, label }))} />
          </Field>
          {YES_NO.map((key) => (
            <Field key={key} label={YES_NO_TEXT[key].label}>
              <Choice value={filters[key] ?? ""} onChange={(value) => onChange({ [key]: value })} empty="Any" options={choices(YES_NO_TEXT[key].yes, YES_NO_TEXT[key].no)} />
            </Field>
          ))}
          <SegmentSelect value={filters.segment ?? ""} onChange={(segment) => onChange({ segment })} />
        </div>
      )}
      <ActiveFilters
        filters={FILTERS.flatMap((key) => {
          const value = filters[key];
          return value ? [{ key, text: words[key](value), onRemove: () => onChange({ [key]: null }) }] : [];
        })}
        onClear={onClear}
        className={more ? "border-t border-line pt-3" : undefined}
      />
    </>
  );
}

// The table ----------------------------------------------------------------------------------------

function metricTitle(value: MetricValue) {
  const by = value.sourceLabel ?? value.fileName ?? "an imported file";
  const parts = [`Stated by ${by}`, value.sourceRow ? `row ${value.sourceRow}` : null, value.observedOn ? `for ${value.observedOn}` : null];
  const more = value.otherValues ? `. ${value.otherValues} other values exist; open the keyword to see them.` : ".";
  return `${parts.filter(Boolean).join(", ")}${more} Not checked by ZoiQuest.`;
}

/** An imported figure as its file states it, with its source on hover; the keyword's page lists them all. */
function MetricCell({ value }: { value: MetricValue }) {
  return (
    <span title={metricTitle(value)} className="whitespace-nowrap tabular-nums">
      {metricText(value)}
    </span>
  );
}

/** Which files the figures on this page come from, each once. */
function figureSources(rows: KeywordRow[]): string[] {
  const files = new Map<string, string>();
  for (const { metrics } of rows)
    for (const value of Object.values(metrics))
      files.set(value.importId, `${value.sourceLabel ? `${value.sourceLabel}, ` : ""}${value.fileName ?? "an imported file"} (imported ${formatDate(value.collectedAt)})`);
  return [...files.values()];
}

const imported = (metric: "search_volume" | "keyword_difficulty" | "cpc", key: KeywordSort, lowFirst = false): DataColumn<KeywordRow> => ({
  key,
  label: metric === "keyword_difficulty" ? "Difficulty" : METRIC_HELP[metric].label,
  help: METRIC_HELP[metric].text,
  numeric: true,
  lowFirst,
  value: (k) => (k.metrics[metric] ? metricText(k.metrics[metric]) : null),
  render: (k) => <MetricCell value={k.metrics[metric]} />,
});

const measured = (metric: "clicks" | "impressions" | "position", lowFirst = false): DataColumn<KeywordRow> => ({
  key: metric,
  label: metric === "position" ? "Position" : METRIC_HELP[metric].label,
  help: METRIC_HELP[metric].text,
  numeric: true,
  lowFirst,
  value: (k) => (k.searchConsole?.found ? k.searchConsole[metric] : null),
  render: (k) => (k.searchConsole?.found ? (metric === "position" ? k.searchConsole.position?.toFixed(1) : formatNumber(k.searchConsole[metric] ?? 0)) : null),
});

/**
 * From which width each column is shown; those not named here always are. The more figures there are, the
 * later the rest: with both a file's and Google's, a laptop has no room for the group and the source.
 */
const ROOM: Record<"none" | "some" | "both", Partial<Record<string, DataColumn<KeywordRow>["from"]>>> = {
  none: { intent: "sm", group: "md", pages: "lg", origin: "xl", newest: "2xl" },
  some: { intent: "sm", difficulty: "md", cpc: "lg", impressions: "md", position: "lg", pages: "lg", group: "wide", origin: "wide", newest: "2xl" },
  both: { clicks: "sm", intent: "md", impressions: "lg", position: "lg", pages: "xl", difficulty: "wide", cpc: "2xl", group: "3xl", origin: "3xl", newest: "3xl" },
};

/** The columns that have something in them: a figure no keyword has would be an empty column. */
function columnsFor(data: KeywordPage, project: { language: string; country: string | null } | null, sortedBy: string): DataColumn<KeywordRow>[] {
  const has = (metric: string) => data.metricsAvailable.includes(metric);
  const stated = [
    ...(has("search_volume") ? [imported("search_volume", "volume")] : []),
    ...(has("keyword_difficulty") ? [imported("keyword_difficulty", "difficulty", true)] : []),
    ...(has("cpc") ? [imported("cpc", "cpc")] : []),
  ];
  const found = data.items.some((k) => k.searchConsole !== null) ? [measured("clicks"), measured("impressions"), measured("position", true)] : [];
  const figures = [...stated, ...found];
  const room = { ...ROOM[figures.length === 0 ? "none" : stated.length > 0 && found.length > 0 ? "both" : "some"] };
  // A phone has room for one figure: the one the list is sorted by, which changes places with the first.
  const lead = figures.find((column) => column.key === sortedBy) ?? figures[0];
  if (lead) {
    if (lead !== figures[0]) room[figures[0].key] = room[lead.key];
    delete room[lead.key];
  }
  const columns: DataColumn<KeywordRow>[] = [
    {
      key: "text",
      label: "Keyword",
      value: (k) => k.text,
      render: (k) => {
        // Said only where it differs from the project's own, which most keywords share.
        const market = [k.country && k.country !== project?.country ? countryName(k.country) : null, k.language !== project?.language ? languageName(k.language) : null].filter(Boolean);
        return (
          <>
            <TextLink href={`/search/keywords/${k.id}`}>{k.text}</TextLink>
            {market.length > 0 && <span className="block text-xs font-normal text-ink-muted">{market.join(", ")}</span>}
          </>
        );
      },
    },
    { key: "intent", label: "Intent", help: METRIC_HELP.intent.text, sortable: false, value: (k) => k.intent ?? "", render: (k) => <IntentBadge intent={k.intent} method={k.intentMethod} /> },
    ...figures,
    {
      key: "group",
      label: "Group",
      help: "The group of similar keywords it is in.",
      sortable: false,
      value: (k) => k.cluster?.name ?? null,
      missing: "None",
      // One line: a long name is cut short, with the whole of it on hover.
      render: (k) =>
        k.cluster && (
          <Link href={`/search/clusters?cluster=${k.cluster.id}`} title={k.cluster.name} className="block max-w-36 truncate py-0.5 text-cobalt-deep underline decoration-cobalt-deep/40 underline-offset-4 hover:decoration-current">
            {k.cluster.name}
          </Link>
        ),
    },
    {
      key: "pages",
      label: "Page",
      help: "Whether you chose a page of your website that should rank for it.",
      sortable: false,
      value: (k) => k.pages || null,
      missing: "None yet",
      render: (k) => formatCount(k.pages, "pages"),
    },
    { key: "origin", label: "Source", help: "How the keyword came into your project.", sortable: false, value: (k) => ORIGIN_LABEL[k.origin], render: (k) => <OriginBadge origin={k.origin} /> },
    { key: "newest", label: "Added", numeric: true, value: (k) => k.createdAt, render: (k) => formatDate(k.createdAt) },
  ];
  return columns.map((column) => ({ ...column, from: room[column.key] }));
}

function KeywordTable({
  data,
  filters,
  sort,
  stale,
  onSort,
  onClear,
  pager,
}: {
  data: KeywordPage;
  filters: Filters;
  sort: { key: string; down: boolean };
  stale: boolean;
  onSort: (sort: { key: string; down: boolean }) => void;
  onClear: () => void;
  pager: ReactNode;
}) {
  const { project } = useProject();
  const [chosen, setChosen] = useState<Set<string>>(new Set());
  const [everything, setEverything] = useState(false);
  const [done, setDone] = useState<string | null>(null);
  const allOnPage = data.items.length > 0 && data.items.every((k) => chosen.has(k.id));
  const total = data.total ?? 0;
  const none = () => {
    setChosen(new Set());
    setEverything(false);
  };
  // "Every keyword that matches" belongs to the filters it was chosen with: others start over.
  const scope = JSON.stringify(filterParams(filters));
  const [scoped, setScoped] = useState(scope);
  if (scope !== scoped) {
    setScoped(scope);
    none();
  }
  const synced = data.items.find((k) => k.searchConsole)?.searchConsole; // the same period for every keyword
  const sources = figureSources(data.items);
  const columns = columnsFor(data, project, sort.key);
  const gaps = columns.some((column) => column.numeric && data.items.some((k) => column.value(k) === null));
  const others = data.items.some((k) => Object.values(k.metrics).some((value) => value.otherValues));
  return (
    <div aria-busy={stale} className={cn("transition-opacity", stale && "opacity-60")}>
      <DataRows
        title="Keywords"
        columns={columns}
        rows={data.items}
        rowKey={(k) => k.id}
        // "Oldest first" is the order of the Added column too.
        sort={sort.key === "oldest" ? { ...sort, key: "newest" } : sort}
        onSort={onSort}
        select={{
          allLabel: "Choose every keyword on this page",
          label: (k) => `Choose ${k.text}`,
          chosen: (k) => everything || chosen.has(k.id),
          onChange: (rows, on) => {
            setDone(null);
            setEverything(false);
            setChosen((current) => {
              const next = new Set(current);
              for (const k of rows) {
                if (on) next.add(k.id);
                else next.delete(k.id);
              }
              return next;
            });
          },
        }}
      >
        {data.items.length === 0 && (
          <>
            <p className="font-medium text-ink">No keyword matches</p>
            <p className="mt-1">Remove a filter to see more of them.</p>
            <Button size="sm" className="mt-3" onClick={onClear}>Clear all filters</Button>
          </>
        )}
      </DataRows>
      {chosen.size === 0 && !everything && done && (
        <div className="border-t border-line px-5 py-3"><ActionResult error={null} success={done} /></div>
      )}
      {(chosen.size > 0 || everything) && (
        <BulkBar
          count={everything ? total : chosen.size}
          selection={everything ? { filter: filterParams(filters) } : { keywordIds: [...chosen] }}
          listFilter={filters.listId ?? null}
          onNone={none}
          done={done}
          onDone={setDone}
          extra={
            allOnPage && !everything && total > data.items.length ? (
              <Button size="sm" variant="ghost" onClick={() => setEverything(true)}>
                Choose all {formatNumber(total)}
              </Button>
            ) : null
          }
        />
      )}
      {pager}
      <div className="space-y-1 border-t border-line px-5 py-3 text-xs text-ink-muted">
        <p>
          <span aria-live="polite">{formatCount(total, "keywords")}{Object.keys(filters).length > 0 && " match"}</span>. Tick keywords to add them to a list, set their intent or delete them.
        </p>
        {gaps && <p>A dash (—) means the figure is not available: no file or connected source has it. It is never counted as 0.</p>}
        {sources.length > 0 && <p>Search volume, difficulty and CPC are as your files state them: {sources.join("; ")}. ZoiQuest has not checked them.</p>}
        {others && <p>Some of them have figures from more than one file. The newest is shown; open a keyword to see them all.</p>}
        {synced && (
          <p>
            Clicks, impressions and position are measured by Google Search Console, {periodText(synced.periodStart, synced.periodEnd)}. {revisableText(synced.recentDays)}
          </p>
        )}
      </div>
    </div>
  );
}

// Actions on several keywords ----------------------------------------------------------------------

type Panel = "list" | "intent" | "delete";

/** What can be done with the chosen keywords, or with every keyword the filters match. It stays in view while the list scrolls. */
function BulkBar({
  count,
  selection,
  listFilter,
  onNone,
  done,
  onDone,
  extra,
}: {
  count: number;
  selection: Record<string, unknown>;
  listFilter: string | null;
  onNone: () => void;
  /** What the last action did. The page keeps it, as this bar closes once nothing is chosen. */
  done: string | null;
  onDone: (words: string | null) => void;
  extra: ReactNode;
}) {
  const path = useProjectPath();
  const bulk = useSearchAction<{ selected: number; changed: number }>();
  const list = useListChoice();
  const [panel, setPanel] = useState<Panel | null>(null);
  const [intent, setIntent] = useState("informational");
  const busy = bulk.isPending || list.pending;
  const run = (action: string, words: (changed: number) => string, more: Record<string, unknown> = {}) => {
    onDone(null);
    bulk.mutate(
      { path: path("/keywords/bulk"), body: { action, ...selection, ...more } },
      {
        onSuccess: (result) => {
          onDone(words(result.changed));
          setPanel(null);
          if (action === "delete") onNone();
        },
      },
    );
  };
  const target = list.items.find((l) => l.id === (list.id || listFilter));
  const addToList = async () => {
    let listId: string | null;
    try {
      listId = await list.resolve();
    } catch {
      return; // The panel shows why.
    }
    if (listId) run("add_to_list", (n) => `${formatCount(n, "keywords")} added to the list.`, { listId });
  };
  const open = (next: Panel) => {
    onDone(null);
    bulk.reset();
    setPanel(panel === next ? null : next);
  };
  return (
    <div role="region" aria-label="Chosen keywords" className="sticky bottom-0 z-20 space-y-3 border-t border-line-strong bg-surface px-5 py-3 text-[0.8125rem] shadow-float">
      <div className="flex flex-wrap items-center gap-2">
        <span className="me-1 font-medium text-ink" aria-live="polite">{formatNumber(count)} chosen</span>
        {extra}
        <Button size="sm" aria-expanded={panel === "list"} onClick={() => open("list")}>
          <ListPlus aria-hidden /> Add to a list
        </Button>
        <Button size="sm" aria-expanded={panel === "intent"} onClick={() => open("intent")}>
          <Tag aria-hidden /> Set intent
        </Button>
        <Button size="sm" aria-expanded={panel === "delete"} onClick={() => open("delete")}>
          <Trash2 aria-hidden /> Delete
        </Button>
        <Button size="sm" variant="ghost" className="ms-auto" onClick={onNone}>Choose none</Button>
      </div>
      {panel === "list" && (
        <div className="flex flex-wrap items-end gap-2">
          <ListChoice choice={list} label="List" empty="Choose a list" />
          <Button size="sm" variant="primary" className="h-9" disabled={busy || !list.id || !list.ready} onClick={() => void addToList()}>
            Add {formatNumber(count)}
          </Button>
          {target && (
            <Button size="sm" className="h-9" disabled={busy} onClick={() => run("remove_from_list", (n) => `${formatCount(n, "keywords")} taken off “${target.name}”.`, { listId: target.id })}>
              Take off “{target.name}”
            </Button>
          )}
        </div>
      )}
      {panel === "intent" && (
        <div className="flex flex-wrap items-end gap-2">
          <Field label="What the searcher wants" className="w-56">
            <Choice value={intent} onChange={setIntent} options={INTENTS.map((value) => ({ value, label: INTENT_LABEL[value] }))} />
          </Field>
          <Button size="sm" variant="primary" className="h-9" disabled={busy} onClick={() => run("set_intent", (n) => `Intent of ${formatCount(n, "keywords")} set.`, { intent })}>
            Set it for {formatNumber(count)}
          </Button>
          <Button size="sm" className="h-9" disabled={busy} onClick={() => run("classify_intent", (n) => `Intent of ${formatCount(n, "keywords")} worked out by the rules.`)}>
            Let ZoiQuest work it out
          </Button>
          <Button size="sm" className="h-9" disabled={busy} onClick={() => run("clear_manual_intent", (n) => `Intent of ${formatCount(n, "keywords")} is back to what the rules say.`)}>
            Undo what was set by hand
          </Button>
        </div>
      )}
      {panel === "delete" && (
        <div className="space-y-2">
          <Notice tone="caution">This deletes the keywords with their imported figures and their places in lists, groups and page mappings. It cannot be undone.</Notice>
          <div className="flex flex-wrap gap-2">
            <Button size="sm" disabled={busy} className={DANGER} onClick={() => run("delete", (n) => `${formatCount(n, "keywords")} deleted.`)}>
              Delete {formatCount(count, "keywords")}
            </Button>
            <Button size="sm" variant="ghost" onClick={() => setPanel(null)}>Keep them</Button>
          </div>
        </div>
      )}
      <ActionResult error={list.error ?? bulk.error} success={done} />
    </div>
  );
}

// Near duplicates ----------------------------------------------------------------------------------

/** Keywords with the same words in another order or form, read only when asked for. */
function VariantGroups() {
  const [open, setOpen] = useState(false);
  const groups = useProjectQuery<Page<{ variantKey: string; count: number; keywords: KeywordRow[] }>>(open ? "/keywords/duplicates?limit=50" : null);
  return (
    <Card>
      <CardHeader title="Nearly the same keywords" description="They differ only in word order, plurals or small words such as “for” or “the”. Often one page serves them all.">
        <Button size="sm" onClick={() => setOpen(!open)} aria-expanded={open}>
          {open ? "Hide them" : "Show them"}
        </Button>
      </CardHeader>
      {open && (
        <SearchView part query={groups} label="nearly the same keywords">
          {(data) =>
            data.items.length === 0 ? (
              <EmptyNote title="There are none">Every keyword in this project has words of its own.</EmptyNote>
            ) : (
              <ul className="divide-y divide-line border-t border-line">
                {data.items.map((g) => (
                  <li key={g.variantKey} className="flex flex-wrap items-center gap-x-3 gap-y-1 px-5 py-2.5 text-[0.8125rem]">
                    <Badge>{formatNumber(g.count)} alike</Badge>
                    {g.keywords.map((k) => <TextLink key={k.id} href={`/search/keywords/${k.id}`}>{k.text}</TextLink>)}
                  </li>
                ))}
              </ul>
            )
          }
        </SearchView>
      )}
    </Card>
  );
}
