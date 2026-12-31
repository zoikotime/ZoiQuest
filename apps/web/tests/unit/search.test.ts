import { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { COUNTRIES, countryName } from "@/lib/countries";
import { findNavItem, findSection } from "@/lib/navigation";
import {
  GSC_HEALTH,
  IMPORT_FIELD_LABEL,
  IMPORT_KINDS,
  IMPORT_STATUS,
  INTENT_HELP,
  INTENTS,
  INTENT_LABEL,
  METRIC_HELP,
  OPPORTUNITY_KIND,
  REVISABLE,
  accessText,
  actionWords,
  activityText,
  comparedText,
  changeCountsText,
  sharedUnit,
  connectionProblem,
  dailyTrend,
  exactFirst,
  evidenceFacts,
  exportName,
  gscProblemText,
  importFileLabel,
  importKind,
  intentLabel,
  keywordTrend,
  leftOutText,
  measuredKeywordsText,
  measuredPeriods,
  metricSource,
  metricText,
  movement,
  nextStepWords,
  nextSyncText,
  notJudgedText,
  opportunitySize,
  percent,
  performanceName,
  periodChoices,
  periodDifference,
  periodFigure,
  periodMissing,
  periodFields,
  periodPreset,
  periodText,
  recentDaysText,
  revisableText,
  ruleWords,
  runText,
  similarityWords,
  siteCheckText,
  summaryLine,
  summarySource,
  syncText,
  trendTable,
  unstatedFigures,
  askedSyncText,
  aboutDeleted,
  explainedNotes,
  trendText,
  noTopicsText,
  readableDates,
  type ComparedValue,
  type GscHealth,
  type GscHealthState,
  type KeywordChange,
  type MetricValue,
  type NextStep,
  type PerformanceSummary,
  type PeriodFigures,
} from "@/lib/search";
import { arrangeRows, facetValues, type Column } from "@/features/search/data-table";
import { fromConsole } from "@/app/api/search/from-console";
import nextConfig from "@/next.config";
import { TimeSeries, areaPath, linePath, niceScale, placeTicks } from "@/features/search/time-series";
import { INTENT_COLOR, PARTS } from "@/features/search/segmented-bar";
import { segmentTerms } from "@/features/search/segments";
import { SearchView } from "@/features/search/ui";
import type { ZqResult } from "@/features/website/hooks";
import { api } from "@/lib/website";

const ORG = "0b5c4a8e-58a7-4c2f-9d07-6a1e8f3c2b11";
const PROJECT = "7f3e2d1c-0b9a-4c8d-8e7f-6a5b4c3d2e1f";

function metric(values: Partial<MetricValue>): MetricValue {
  return {
    metric: "search_volume",
    valueLow: null,
    valueHigh: null,
    valueText: null,
    unit: null,
    source: "import",
    sourceLabel: null,
    importId: "i1",
    fileName: "keywords.csv",
    sourceRow: 2,
    observedOn: null,
    collectedAt: "2026-12-01T00:00:00Z",
    ...values,
  };
}

describe("a value the API cannot accept", () => {
  afterEach(() => vi.unstubAllGlobals());
  const said = async (error: object) => {
    vi.stubGlobal("fetch", vi.fn(async () => new Response(JSON.stringify({ error }), { status: 422 })));
    return api.post("/x", {}).then(() => "accepted", (refusal: Error) => refusal.message);
  };
  const refused = { code: "invalid_request", message: "The request is not valid.", requestId: "req1" };
  it("is answered with the reason, not only with the request not being valid", async () => {
    expect(await said({ ...refused, details: [{ field: "", problem: "Value error, “shoes” is both a term and an exclusion." }] })).toBe("“shoes” is both a term and an exclusion.");
    const twice = [{ field: "name", problem: "Value error, Enter a name." }, { field: "siteUrl", problem: "Value error, The address must not contain spaces." }];
    expect(await said({ ...refused, details: twice })).toBe("Enter a name. The address must not contain spaces.");
  });
  it("names the value when the reason is not in our own words", async () => {
    const details = [{ field: "terms", problem: "List should have at most 50 items after validation, not 51" }];
    expect(await said({ ...refused, details })).toBe("The request is not valid. terms: List should have at most 50 items after validation, not 51.");
  });
  it("leaves every other refusal as the API words it", async () => {
    expect(await said({ code: "name_taken", message: "A list has this name already.", requestId: "req1" })).toBe("A list has this name already.");
    expect(await said({})).toBe("The ZoiQuest API did not answer as expected.");
  });
});

describe("what a page reads again after something is deleted", () => {
  const list = `/projects/${PROJECT}/lists/${ORG}`;
  it("leaves out the deleted thing, what is below it and what is filtered by it", () => {
    for (const read of [`/search${list}`, `/search${list}/history`, `/search/projects/${PROJECT}/keywords?listId=${ORG}&limit=25`]) expect(aboutDeleted(read, list), read).toBe(true);
    expect(aboutDeleted(`/search/projects/${PROJECT}/overview`, `/projects/${PROJECT}`)).toBe(true);
  });
  it("still reads the rest", () => {
    for (const read of [`/search/projects/${PROJECT}/lists`, `/search/projects/${PROJECT}/keywords?limit=25`, "/search/projects"]) expect(aboutDeleted(read, list), read).toBe(false);
    expect(aboutDeleted("/search/projects", `/projects/${PROJECT}`)).toBe(false);
  });
});

describe("Search Intelligence words and figures", () => {
  it("names audit actions in words", () => {
    expect(actionWords("search.keywords.added")).toBe("Keywords added");
    expect(actionWords("gsc.sync_requested")).toBe("Search Console sync requested");
  });

  it("says what a recorded event changed, with its names and counts", () => {
    const said = (action: string, detail: Record<string, unknown> | null = null) => activityText({ action, detail });
    expect(said("project.created", { name: "TrailCo", language: "en", country: null })).toBe("Project “TrailCo” created");
    expect(said("project.updated", { changed: ["name", "brand_terms", "gsc_property_id"] })).toBe("Project settings changed: name, brand names, Search Console property");
    expect(said("keywords.added", { added: 5, existing: 2, invalid: 0, origin: "user" })).toBe("5 keywords added, 2 were already there");
    expect(said("keywords.added", { added: 1, existing: 0, invalid: 1, origin: "discovery" })).toBe("1 keyword added from your keyword ideas, 1 could not be used");
    expect(said("keywords.added", { added: 0, existing: 3, invalid: 0, origin: "user" })).toBe("No keyword added, 3 were already there");
    expect(said("keywords.bulk.delete", { selected: 12, changed: 12 })).toBe("12 keywords deleted");
    expect(said("keywords.bulk.set_intent", { selected: 2, changed: 2, intent: "informational" })).toBe("Search intent of 2 keywords set to Informational");
    expect(said("keyword.deleted", { text: "trail socks" })).toBe("Keyword “trail socks” deleted");
    expect(said("list.updated", { name: "Shoes", previousName: "Boots" })).toBe("List “Boots” renamed to “Shoes”");
    expect(said("list.updated", { name: "Shoes", previousName: null })).toBe("List “Shoes” changed");
    expect(said("import.staged", { fileName: "a.csv", rows: 6 })).toBe("a.csv uploaded with 6 rows, waiting to be checked");
    expect(said("import.committed", { fileName: "a.csv", validRows: 6, invalidRows: 1, addedKeywords: 2 })).toBe("a.csv imported: 6 rows saved, 2 new keywords, 1 row left out");
    expect(said("import.refused", { fileName: "a.xlsx", reason: "The file has macros." })).toBe("a.xlsx refused: The file has macros.");
    expect(said("discovery.run", { seeds: 1, candidates: 140 })).toBe("140 keyword ideas found from 1 starting keyword");
    expect(said("intent.classified", { classified: 0 })).toBe("Search intent checked, with nothing new to classify");
    expect(said("intent.corrected", { from: "commercial", to: "informational" })).toBe("Search intent changed by hand from Commercial investigation to Informational");
    expect(said("clustering.completed", { keywords: 142, clusters: 4, clustered: 130 })).toBe("130 of 142 keywords sorted into 4 groups");
    expect(said("cluster.updated", { name: { from: "Shoes", to: "Trail shoes" }, locked: true })).toBe("Keyword group “Shoes” renamed to “Trail shoes”");
    expect(said("cluster.members_changed", { added: 3, removed: 1 })).toBe("3 keywords added to a keyword group and 1 taken out");
    expect(said("topic.updated", { archived: true })).toBe("Topic archived");
    expect(said("mapping.added", { url: "https://a.example/", added: 1, changed: 0 })).toBe("1 keyword mapped to https://a.example/");
    expect(said("opportunities.run", { new: 3, updated: 2, reopened: 0, resolved: 1 })).toBe("Looked for opportunities: 3 new, 1 no longer found");
    expect(said("opportunities.run", { new: 0, updated: 2, reopened: 0, resolved: 0 })).toBe("Looked for opportunities: nothing new");
    expect(said("opportunity.status_changed", { from: "open", to: "accepted", reason: null })).toBe("Opportunity moved from “To review” to “Working on it”");
    expect(said("export.created", { kind: "clusters", format: "csv", rows: 14 })).toBe("Keyword groups exported as CSV, 14 rows");
    expect(said("export.created", { kind: "performance_comparison", format: "xlsx", rows: 1 })).toBe("Comparison of two periods exported as XLSX, 1 row");
    expect(said("segment.updated", { name: "Running", previousName: "Run", changed: ["name"] })).toBe("Segment “Run” renamed to “Running”");
  });

  it("says what a task ZoiQuest ran came to, and never a result it does not have yet", () => {
    const came = (kind: string, summary: Record<string, unknown> | null, params: Record<string, unknown> = {}, status = "completed") => runText({ kind, status, summary, params });
    expect(came("discovery", { kept: 34 }, { seeds: ["trail shoes"] })).toBe("34 keyword ideas from “trail shoes”");
    expect(came("discovery", { kept: 140 }, { seeds: ["a", "b", "c", "d"] })).toBe("140 keyword ideas from “a”, “b” and 2 more");
    expect(came("clustering", { clusters: 4, clustered: 130, keywords: 142 }, { threshold: 0.6 })).toBe("130 of 142 keywords sorted into 4 groups");
    expect(came("intent", { classified: 141, manual: 1 })).toBe("141 keywords classified, 1 set by hand kept");
    expect(came("intent", { classified: 0, manual: 0 })).toBe("Nothing new to classify");
    expect(came("opportunities", { new: 3, reopened: 0, resolved: 1 })).toBe("3 new, 1 no longer found");
    expect(came("opportunities", { new: 0, reopened: 0, resolved: 0 })).toBe("Nothing new");
    expect(came("import", { validRows: 50000, addedKeywords: 48000, seconds: 21.4 })).toBe("50,000 rows saved, 48,000 new keywords");
    expect(came("clustering", {}, { keywords: 6000 }, "running")).toBe("Not finished yet");
    expect(came("clustering", {}, { keywords: 6000 }, "failed")).toBe("No result");
    expect(came("clustering", null, {}, "completed")).toBe("No result");
  });

  it("names an event without details, or one it does not know, by its action", () => {
    expect(activityText({ action: "keywords.added", detail: null })).toBe("Keywords added");
    expect(activityText({ action: "import.committed", detail: {} })).toBe("File imported");
    // Recorded before the file's name was kept with it.
    expect(activityText({ action: "import.cancelled", detail: { projectId: "p" } })).toBe("File discarded");
    expect(activityText({ action: "import.cancelled", detail: { fileName: "tool.csv" } })).toBe("tool.csv discarded; nothing from it was saved");
    expect(IMPORT_STATUS.cancelled).toBe("Discarded");
    expect(activityText({ action: "something.new_happened", detail: { count: 3 } })).toBe("Something new happened");
  });

  it("names intents, and says when a keyword is not classified", () => {
    expect(intentLabel("commercial")).toBe("Commercial investigation");
    expect(intentLabel(null)).toBe("Not classified");
  });

  it("shows a metric as the file stated it, and nothing when there is none", () => {
    expect(metricText(undefined)).toBeNull();
    expect(metricText(metric({}))).toBeNull();
    expect(metricText(metric({ valueLow: 1200, valueHigh: 1200 }))).toBe("1,200");
    expect(metricText(metric({ valueLow: 1000, valueHigh: 10000, valueText: "1K-10K" }))).toBe("1K-10K");
    expect(metricText(metric({ valueLow: 1000, valueHigh: 10000 }))).toBe("1,000–10,000");
    expect(metricText(metric({ metric: "cpc", valueLow: 1.25, valueHigh: 1.25, unit: "USD" }))).toBe("1.25 USD");
    // An amount of money has its two decimals.
    expect(metricText(metric({ metric: "cpc", valueLow: 1.2, valueHigh: 1.2, unit: "USD" }))).toBe("1.20 USD");
    expect(metricText(metric({ metric: "cpc", valueLow: 2, valueHigh: 2 }))).toBe("2.00");
    expect(metricText(metric({ metric: "keyword_difficulty", valueLow: 45.5, valueHigh: 45.5 }))).toBe("45.5");
    expect(metricText(metric({ metric: "competition", valueText: "High" }))).toBe("High");
  });

  it("keeps a measured zero, but never turns a missing rate into one", () => {
    expect(percent(null)).toBeNull();
    expect(percent(undefined)).toBeNull();
    expect(percent(0)).toBe("0.0%");
    expect(percent(0.0345)).toBe("3.5%");
  });

  it("names downloads after the project in plain characters", () => {
    expect(exportName({ name: "Trail shoes, UK" }, "keywords", "csv")).toMatch(/^zoiquest-trail-shoes-uk-keywords-\d{4}-\d{2}-\d{2}\.csv$/);
    expect(exportName({ name: "Ünïcödé" }, "report", "xlsx")).toMatch(/^zoiquest-unicode-report-/);
    expect(exportName({ name: "日本" }, "topics", "csv")).toMatch(/^zoiquest-project-topics-/);
  });

  it("puts every Search page under its own place in the Search Intelligence menu", () => {
    const at = (path: string) => [findNavItem(path)?.group, findNavItem(path)?.label, findSection(findNavItem(path), path)?.label];
    expect(at("/search")).toEqual(["Search Intelligence", "Search overview", undefined]);
    expect(at("/search/keywords")).toEqual(["Search Intelligence", "Keyword research", "My keywords"]);
    expect(at("/search/keywords/3f1c")).toEqual(["Search Intelligence", "Keyword research", "My keywords"]);
    expect(at("/search/discover")).toEqual(["Search Intelligence", "Keyword research", "Discover keywords"]);
    expect(at("/search/lists")).toEqual(["Search Intelligence", "Keyword research", "Keyword lists"]);
    expect(at("/search/intent")).toEqual(["Search Intelligence", "Keyword research", "Search intent"]);
    expect(at("/search/import")).toEqual(["Search Intelligence", "Import data", undefined]);
    expect(at("/search/performance")).toEqual(["Search Intelligence", "Performance", undefined]);
    expect(at("/search/opportunities")).toEqual(["Search Intelligence", "Opportunities", undefined]);
    expect(at("/search/clusters")).toEqual(["Search Intelligence", "Content planning", "Keyword groups"]);
    expect(at("/search/topics")).toEqual(["Search Intelligence", "Content planning", "Topics"]);
    expect(at("/search/mapping")).toEqual(["Search Intelligence", "Content planning", "Page mapping"]);
    expect(at("/search/reports")).toEqual(["Search Intelligence", "Reports", "Reports and exports"]);
    expect(at("/search/history")).toEqual(["Search Intelligence", "Reports", "History"]);
    expect(at("/search/settings")).toEqual(["Search Intelligence", "Settings", undefined]);
  });
});

describe("plain words for people new to search", () => {
  it("says which way a figure moved and whether that is better; a lower position number is", () => {
    expect(movement("clicks", 24, 60)).toEqual({ text: "+24 (+60%)", trend: "better" });
    expect(movement("clicks", -5, null)).toEqual({ text: "−5", trend: "worse" });
    expect(movement("impressions", -1200, -3.4)).toEqual({ text: "−1,200 (−3.4%)", trend: "worse" });
    expect(movement("ctr", 0.004)).toEqual({ text: "+0.4 pts", trend: "better" });
    expect(movement("position", -1.24)).toEqual({ text: "1.2 places higher", trend: "better" });
    expect(movement("position", 2)).toEqual({ text: "2.0 places lower", trend: "worse" });
  });
  it("calls a change too small to show no change, and a missing one nothing", () => {
    expect(movement("clicks", 0, 0)).toEqual({ text: "No change", trend: "same" });
    expect(movement("position", -0.04)).toEqual({ text: "No change", trend: "same" });
    expect(movement("ctr", 0.0002)).toEqual({ text: "No change", trend: "same" });
    expect(movement("clicks", null, null)).toBeNull();
    expect(movement("position", undefined)).toBeNull();
  });

  it("words every next step the API names, with where to do it, and skips one it does not know", () => {
    const codes = [
      "reconnect_search_console",
      "finish_import",
      "add_keywords",
      "add_performance",
      "review_opportunities",
      "classify_intent",
      "group_keywords",
      "regroup_keywords",
      "find_opportunities",
      "map_pages",
    ];
    for (const code of codes) {
      const words = nextStepWords({ code, count: 3, importId: "9d5b", fileName: "week.csv" });
      expect(words, code).not.toBeNull();
      expect(words!.href, code).toMatch(/^\/search/);
      // A step says what to do and why in words: no codes, no unfinished figures.
      expect(`${words!.title} ${words!.text} ${words!.action}`, code).not.toMatch(/_|undefined|null|NaN/);
    }
    expect(nextStepWords({ code: "finish_import", importId: "9d5b", fileName: "week.csv" })).toMatchObject({ href: "/search/import?import=9d5b" });
    expect(nextStepWords({ code: "review_opportunities", count: 1 })?.title).toBe("Review 1 opportunity");
    expect(nextStepWords({ code: "review_opportunities", count: 12 })?.title).toBe("Review 12 opportunities");
    expect(nextStepWords({ code: "something_new" } as NextStep)).toBeNull();
  });

  it("explains every figure and intent it shows, and names every opportunity kind", () => {
    for (const term of ["search_volume", "keyword_difficulty", "cpc", "competition", "intent", "trend", "clicks", "impressions", "ctr", "position"] as const) {
      expect(METRIC_HELP[term].label, term).toBeTruthy();
      expect(METRIC_HELP[term].text.length, term).toBeGreaterThan(30);
    }
    for (const intent of Object.keys(INTENT_LABEL)) expect(INTENT_HELP[intent]?.text, intent).toBeTruthy();
    // The kinds the API finds (app/search/opportunities.py), none of them shown as a code.
    for (const kind of ["unmapped_keyword", "unmapped_cluster", "thin_topic", "duplicate_mapping", "multiple_pages", "low_ctr", "page_two", "missing_query", "topic_no_visibility"])
      expect(OPPORTUNITY_KIND[kind]?.label, kind).toBeTruthy();
  });

  it("keeps room for headline figures while a page loads only where it has them, so a list does not jump into place", () => {
    const query = { isPending: true, error: null, data: undefined } as unknown as ZqResult<string>;
    const loading = (figures?: boolean) => renderToStaticMarkup(SearchView<string>({ query, label: "your lists", figures, children: String }));
    const bars = (html: string) => html.split("animate-pulse").length - 1;
    for (const html of [loading(), loading(true)]) expect(html).toMatch(/role="status".*Loading your lists/);
    expect(bars(loading())).toBeGreaterThan(0);
    expect(bars(loading())).toBeLessThan(bars(loading(true)) / 2);
  });

  it("lists the intents in the order of their colours, which were chosen so that neighbours in a bar stay apart", () => {
    expect(INTENTS.map((intent) => INTENT_COLOR[intent])).toEqual([...PARTS.series.slice(0, 5), PARTS.neutral]);
  });

  it("names a country by its code of two letters, or the three Search Console uses, and shows an unknown code as it is", () => {
    expect(countryName("GB")).toBe("United Kingdom");
    expect(countryName("us")).toBe("United States");
    expect(countryName("gbr")).toBe("United Kingdom");
    expect(countryName("deu")).toBe("Germany");
    expect(countryName(null)).toBeNull();
    // Search Console's code for visits it could not place.
    expect(countryName("zzz")).toBe("zzz");
    expect(COUNTRIES).toHaveLength(249);
    expect(new Set(COUNTRIES.map((c) => c.label)).size).toBe(249);
    expect(COUNTRIES[0].label).toBe("Afghanistan");
  });

  it("says how alike two keywords are in words, and that a keyword added by hand was not measured", () => {
    expect(similarityWords(0.82)).toBe("Very similar");
    expect(similarityWords(0.5)).toBe("Similar");
    expect(similarityWords(0.31)).toBe("Loosely related");
    expect(similarityWords(null)).toBe("Not measured");
  });
});

describe("the size behind an opportunity", () => {
  it("shows measured impressions, or the search volume a file states, and nothing when neither is known", () => {
    expect(opportunitySize({ impressions: 1200, evidence: {} })).toBe("Shown 1,200 times");
    expect(opportunitySize({ impressions: 1, evidence: {} })).toBe("Shown 1 time");
    // Measured figures come before a file's.
    expect(opportunitySize({ impressions: 40, evidence: { importedSearchVolume: { value: 900 } } })).toBe("Shown 40 times");
    expect(opportunitySize({ impressions: null, evidence: { importedSearchVolume: { value: 900 } } })).toBe("Search volume 900");
    expect(opportunitySize({ impressions: null, evidence: { pages: [] } })).toBeNull();
    // Search Console leaves rare searches out, so none listed is not proof of never being shown.
    expect(opportunitySize({ impressions: 0, evidence: {} })).toBeNull();
  });
});

describe("the two kinds of file an import takes", () => {
  it("tells them apart by the columns found, and says when a file has both or neither", () => {
    expect(importKind({ keyword: 0, search_volume: 1, cpc: 2 })).toBe("keywords");
    expect(importKind({ keyword: 0, clicks: 1, impressions: 2, position: 3 })).toBe("performance");
    expect(importKind({ keyword: 0, search_volume: 1, clicks: 2 })).toBe("both");
    expect(importKind({ keyword: 0 })).toBe("keywords");
    expect(importKind({})).toBeNull();
  });
  it("gives each kind an example whose columns are the template's, a value for each", () => {
    for (const kind of Object.values(IMPORT_KINDS)) {
      for (const column of kind.example.columns) expect(Object.keys(IMPORT_FIELD_LABEL), column).toContain(column);
      for (const row of kind.example.rows) expect(row).toHaveLength(kind.example.columns.length);
      expect(kind.example.columns[0]).toBe("keyword");
    }
    expect(importKind(Object.fromEntries(IMPORT_KINDS.keywords.example.columns.map((c, i) => [c, i])))).toBe("keywords");
    expect(importKind(Object.fromEntries(IMPORT_KINDS.performance.example.columns.map((c, i) => [c, i])))).toBe("performance");
  });
});

describe("the overview's performance summary in words", () => {
  type Summary = Extract<PerformanceSummary, { available: true }>;
  const summary = (values: Partial<Summary>) =>
    ({ available: true, source: "gsc", property: { id: "p", siteUrl: "https://www.example.com/" }, import: null, period: { start: "2026-11-30", end: "2026-12-27", days: 28 }, previousPeriod: null, comparison: { available: true }, ...values }) as Summary;
  it("names where the figures come from", () => {
    expect(summarySource(summary({}))).toBe("Google Search Console, https://www.example.com/");
    expect(summarySource(summary({ source: "import", import: { id: "i", fileName: "dec.csv", declaredSource: "Ahrefs" } }))).toBe("Imported file dec.csv, from Ahrefs");
    // The file is the source. That nobody named the tool it came from adds nothing here.
    expect(summarySource(summary({ source: "import", import: { id: "i", fileName: "dec.csv", declaredSource: null } }))).toBe("Imported file dec.csv");
  });
  it("names both periods when they are compared, and says why when they are not", () => {
    expect(summaryLine(summary({ previousPeriod: { start: "2026-11-02", end: "2026-11-29", days: 28 } }))).toBe(
      "Nov 30, 2026 to Dec 27, 2026, compared with Nov 2, 2026 to Nov 29, 2026. Source: Google Search Console, https://www.example.com/.",
    );
    expect(summaryLine(summary({ comparison: { available: false, reason: "one_period", message: "There are figures for one period only." } }))).toBe(
      "Nov 30, 2026 to Dec 27, 2026. Source: Google Search Console, https://www.example.com/. There are figures for one period only.",
    );
  });
  it("says which days Google may still revise", () => {
    expect(summaryLine(summary({ previousPeriod: { start: "2026-11-02", end: "2026-11-29", days: 28 }, recentDays: { days: 2, first: "2026-12-26", last: "2026-12-27" } }))).toContain(
      "Includes 2 days (Dec 26 to Dec 27) that Google may still revise.",
    );
  });
});

describe("the performance page's choices in words", () => {
  const shown = (start: string, end: string, days: number, presets: number[], source: "gsc" | "import" = "import") =>
    periodChoices({ source, presets, period: { start, end, days }, dataRange: { start: "2026-11-01", end: "2026-12-10" } });

  it("offers the lengths there are figures for and says which one is shown", () => {
    expect(shown("2026-11-27", "2026-12-10", 14, [7, 14, 28])).toEqual({
      options: [
        { value: "7", label: "7 days" },
        { value: "14", label: "14 days" },
        { value: "28", label: "28 days" },
        { value: "all", label: "Whole file" },
      ],
      active: "14",
    });
    expect(shown("2026-11-01", "2026-12-10", 40, [7, 14, 28]).active).toBe("all");
    // Search Console's whole history is no choice of its own: it can be far longer than one look.
    expect(shown("2026-11-13", "2026-12-10", 28, [7, 28], "gsc").options.map((o) => o.value)).toEqual(["7", "28"]);
  });

  it("offers a file's whole period once, when it is as long as one of the lengths", () => {
    expect(shown("2026-11-01", "2026-12-10", 40, [7, 28, 40])).toMatchObject({ active: "40", options: [{ value: "7" }, { value: "28" }, { value: "40" }] });
  });

  it("marks none of them for dates a person chose, or for a file that cannot be cut", () => {
    expect(shown("2026-11-21", "2026-11-30", 10, [7, 14, 28]).active).toBeNull();
    // As long as a choice, but not the last days.
    expect(shown("2026-11-21", "2026-11-27", 7, [7, 14, 28]).active).toBeNull();
    expect(shown("2026-11-01", "2026-12-10", 40, [])).toEqual({ options: [], active: null });
  });

  it("names countries and devices, and says when Google does not know the country", () => {
    expect(performanceName("country", "gbr")).toBe("United Kingdom");
    expect(performanceName("country", "zzz")).toBe("Unknown country");
    expect(performanceName("device", "MOBILE")).toBe("Mobile");
    expect(performanceName("query", "trail SHOES")).toBe("trail SHOES");
  });

  it("says how many rows are not judged, and why", () => {
    expect(notJudgedText({ small: 1, unchecked: 0 }, 10, "query")).toBe("1 search was shown fewer than 10 times in both periods, too little to judge.");
    expect(notJudgedText({ small: 1200, unchecked: 3 }, 10, "page")).toBe(
      "1,200 pages were shown fewer than 10 times in both periods, too little to judge. 3 pages have no impressions stated, so they are not judged.",
    );
    expect(notJudgedText({ small: 0, unchecked: 0 }, 10, "query")).toBeNull();
  });
});

describe("the upload route", () => {
  const send = async (init: { headers?: Record<string, string>; body?: BodyInit; query?: string }) => {
    const { POST } = await import("@/app/api/search/upload/route");
    return POST(
      new Request(`http://localhost:3000/api/search/upload${init.query ?? `?org=${ORG}&project=${PROJECT}`}`, {
        method: "POST",
        headers: { "content-type": "application/octet-stream", "x-zoiquest-file-name": "keywords.csv", ...init.headers },
        body: init.body ?? "keyword\ntrail shoes\n",
      }),
    );
  };
  const code = async (response: Response) => ((await response.json()) as { error: { code: string } }).error.code;

  beforeEach(() => {
    vi.resetModules();
    vi.stubEnv("ZQ_DEV_IDENTITY", "search-admin@zoiquest.test");
    vi.stubEnv("ZQ_API_URL", "http://api.test");
    vi.stubEnv("ZQ_SEARCH_UPLOAD_MAX_BYTES", "1024");
  });
  afterEach(() => {
    vi.unstubAllEnvs();
    vi.unstubAllGlobals();
  });

  it("refuses files from another site, of another type, or without a name", async () => {
    expect((await send({ headers: { origin: "https://elsewhere.example" } })).status).toBe(403);
    expect((await send({ headers: { "sec-fetch-site": "cross-site" } })).status).toBe(403);
    // A form post needs no preflight, so a type other than raw bytes is refused.
    expect((await send({ headers: { "content-type": "multipart/form-data; boundary=x" } })).status).toBe(415);
    expect((await send({ headers: { "x-zoiquest-file-name": "" } })).status).toBe(422);
    expect(await code(await send({ headers: { "x-zoiquest-file-name": "../a b" } }))).toBe("file_name_required");
  });

  it("takes a file from the console opened at 127.0.0.1 as well as at localhost", async () => {
    const fetched = vi.fn(async () => new Response(JSON.stringify({ id: "imp1" }), { status: 201, headers: { "content-type": "application/json" } }));
    vi.stubGlobal("fetch", fetched);
    for (const origin of ["http://127.0.0.1:3000", "http://localhost:3000"]) {
      expect((await send({ headers: { origin, "sec-fetch-site": "same-origin" } })).status).toBe(201);
    }
    expect((await send({ headers: { origin: "http://127.0.0.1:3001", "sec-fetch-site": "same-origin" } })).status).toBe(403);
    expect(fetched).toHaveBeenCalledTimes(2);
  });

  it("forwards only to the import of a project, named by ids", async () => {
    expect((await send({ query: `?org=${ORG}&project=../../me` })).status).toBe(404);
    expect((await send({ query: `?project=${PROJECT}` })).status).toBe(404);
  });

  it("stops reading at the limit, and refuses an empty file", async () => {
    const fetched = vi.fn();
    vi.stubGlobal("fetch", fetched);
    const large = await send({ body: "x".repeat(2048) });
    expect(large.status).toBe(413);
    expect(await code(large)).toBe("file_too_large");
    expect(await code(await send({ body: "" }))).toBe("empty_file");
    expect(fetched).not.toHaveBeenCalled();
  });

  it("says sign-in is unavailable without an identity", async () => {
    vi.stubEnv("ZQ_DEV_IDENTITY", "");
    const response = await send({});
    expect(response.status).toBe(503);
    expect(await code(response)).toBe("sign_in_unavailable");
  });

  it("passes the bytes and the name to the project's import, with the identity", async () => {
    const fetched = vi.fn(async () => new Response(JSON.stringify({ id: "imp1" }), { status: 201, headers: { "content-type": "application/json", "x-request-id": "req1" } }));
    vi.stubGlobal("fetch", fetched);
    const response = await send({ headers: { "x-zoiquest-file-name": encodeURIComponent("Keyword export (May).csv") } });
    expect(response.status).toBe(201);
    expect(response.headers.get("x-request-id")).toBe("req1");
    const [url, init] = fetched.mock.calls[0] as unknown as [string, RequestInit & { headers: Record<string, string>; body: Uint8Array }];
    expect(url).toBe(`http://api.test/v1/orgs/${ORG}/search/projects/${PROJECT}/imports`);
    expect(init.headers["X-ZoiQuest-Test-User"]).toBe("search-admin@zoiquest.test");
    expect(init.headers["X-ZoiQuest-File-Name"]).toBe("Keyword%20export%20(May).csv");
    expect(new TextDecoder().decode(init.body)).toBe("keyword\ntrail shoes\n");
  });
});

describe("the download route", () => {
  const ask = async (path: string, headers: Record<string, string> = {}) => {
    const { GET } = await import("@/app/api/search/download/[...path]/route");
    const segments = path.split("?")[0].split("/");
    return GET(new Request(`http://localhost:3000/api/search/download/${path}`, { headers }), {
      params: Promise.resolve({ path: segments }),
    });
  };
  const exportPath = `v1/orgs/${ORG}/search/projects/${PROJECT}/exports/keywords`;

  beforeEach(() => {
    vi.resetModules();
    vi.stubEnv("ZQ_DEV_IDENTITY", "search-admin@zoiquest.test");
    vi.stubEnv("ZQ_API_URL", "http://api.test");
  });
  afterEach(() => {
    vi.unstubAllEnvs();
    vi.unstubAllGlobals();
  });

  it("forwards only exports and the import template", async () => {
    const fetched = vi.fn();
    vi.stubGlobal("fetch", fetched);
    expect((await ask(`v1/orgs/${ORG}/search/projects/${PROJECT}/keywords`)).status).toBe(404);
    expect((await ask(`v1/orgs/${ORG}/search/projects/${PROJECT}/exports/..`)).status).toBe(404);
    expect((await ask(`v1/orgs/${ORG}/sites`)).status).toBe(404);
    expect((await ask("v1/me")).status).toBe(404);
    expect(fetched).not.toHaveBeenCalled();
  });

  it("forwards an export whose name has an underscore, such as the period comparison", async () => {
    const fetched = vi.fn(async () => new Response("Query\r\n", { status: 200, headers: { "content-type": "text/csv; charset=utf-8" } }));
    vi.stubGlobal("fetch", fetched);
    const path = `v1/orgs/${ORG}/search/projects/${PROJECT}/exports/performance_comparison`;
    const response = await ask(`${path}?format=csv&source=import`, { "sec-fetch-site": "same-origin" });
    expect(response.status).toBe(200);
    const [url] = fetched.mock.calls[0] as unknown as [string];
    expect(url).toBe(`http://api.test/${path}?format=csv&source=import`);
  });

  it("gives a file to the console opened at 127.0.0.1 as well as at localhost", async () => {
    vi.stubGlobal("fetch", vi.fn(async () => new Response("Keyword\r\n", { status: 200 })));
    for (const origin of ["http://127.0.0.1:3000", "http://localhost:3000"]) {
      expect((await ask(exportPath, { origin, "sec-fetch-site": "same-origin" })).status).toBe(200);
    }
    expect((await ask(exportPath, { origin: "https://127.0.0.1:3000", "sec-fetch-site": "same-origin" })).status).toBe(403);
  });

  it("refuses another site, and says sign-in is unavailable without an identity", async () => {
    expect((await ask(exportPath, { origin: "https://elsewhere.example" })).status).toBe(403);
    expect((await ask(exportPath, { "sec-fetch-site": "cross-site" })).status).toBe(403);
    vi.stubEnv("ZQ_DEV_IDENTITY", "");
    vi.resetModules(); // the route reads the identity when it is loaded
    const response = await ask(exportPath);
    expect(response.status).toBe(503);
    expect(((await response.json()) as { error: { code: string } }).error.code).toBe("sign_in_unavailable");
  });

  it("passes the file, its name and its type back, with the identity and the filters", async () => {
    const fetched = vi.fn(
      async () =>
        new Response("Keyword\r\ntrail shoes\r\n", {
          status: 200,
          headers: { "content-type": "text/csv; charset=utf-8", "content-disposition": 'attachment; filename="k.csv"', "x-request-id": "req2" },
        }),
    );
    vi.stubGlobal("fetch", fetched);
    const response = await ask(`${exportPath}?format=csv&listId=l1`, { "sec-fetch-site": "same-origin" });
    expect(response.status).toBe(200);
    expect(response.headers.get("content-disposition")).toBe('attachment; filename="k.csv"');
    expect(response.headers.get("content-type")).toBe("text/csv; charset=utf-8");
    expect(response.headers.get("x-request-id")).toBe("req2");
    expect(await response.text()).toBe("Keyword\r\ntrail shoes\r\n");
    const [url, init] = fetched.mock.calls[0] as unknown as [string, RequestInit & { headers: Record<string, string> }];
    expect(url).toBe(`http://api.test/${exportPath}?format=csv&listId=l1`);
    expect(init.headers["X-ZoiQuest-Test-User"]).toBe("search-admin@zoiquest.test");
    const template = await ask(`v1/orgs/${ORG}/search/import-template?format=xlsx`);
    expect(template.status).toBe(200);
  });

  it("says when the API does not answer in time", async () => {
    vi.stubGlobal("fetch", vi.fn(async () => Promise.reject(new DOMException("timed out", "TimeoutError"))));
    const response = await ask(exportPath);
    expect(response.status).toBe(502);
    expect(((await response.json()) as { error: { code: string } }).error.code).toBe("api_unreachable");
  });
});

describe("where a request to the file routes comes from", () => {
  const at = (url: string, headers: Record<string, string>) => new Request(url, { headers });
  const route = "http://localhost:3020/api/search/upload";

  it("accepts the console's pages under any loopback name on its port and scheme", () => {
    // Next.js gives a route its own host name (localhost), whatever address the browser used.
    for (const origin of ["http://localhost:3020", "http://127.0.0.1:3020", "http://[::1]:3020"]) {
      expect(fromConsole(at(route, { origin, "sec-fetch-site": "same-origin" }))).toBe(true);
    }
    expect(fromConsole(at("http://127.0.0.1:3020/api/search/upload", { origin: "http://localhost:3020" }))).toBe(true);
    expect(fromConsole(at("http://localhost/api/search/upload", { origin: "http://127.0.0.1" }))).toBe(true);
    expect(fromConsole(at(route, {}))).toBe(true); // a same-origin GET may send neither header
  });

  it("refuses another site, another port or scheme, and an opaque origin", () => {
    for (const origin of [
      "https://elsewhere.example",
      "http://localhost.evil.test:3020",
      "http://127.0.0.1.evil.test:3020",
      "http://127.0.0.1:3021",
      "https://127.0.0.1:3020",
      "http://localhost:3021",
      "null",
    ]) {
      expect(fromConsole(at(route, { origin })), origin).toBe(false);
    }
  });

  it("does not take a loopback name for the console when the console has another host", () => {
    expect(fromConsole(at("https://console.example/api/search/upload", { origin: "https://127.0.0.1" }))).toBe(false);
    expect(fromConsole(at("https://console.example/api/search/upload", { origin: "https://localhost" }))).toBe(false);
    expect(fromConsole(at("https://console.example/api/search/upload", { origin: "https://console.example" }))).toBe(true);
  });

  it("refuses what the browser marks as another site's, or as typed in", () => {
    for (const site of ["cross-site", "same-site", "none"]) {
      expect(fromConsole(at(route, { origin: "http://127.0.0.1:3020", "sec-fetch-site": site })), site).toBe(false);
    }
  });
});

describe("the Search Console return route", () => {
  const arrive = async (query: string) => {
    const { GET } = await import("@/app/api/search/gsc-callback/route");
    return GET(new Request(`http://localhost:3000/api/search/gsc-callback${query}`));
  };
  const STATE = "s".repeat(43);

  beforeEach(() => {
    vi.resetModules();
    vi.stubEnv("ZQ_DEV_IDENTITY", "search-admin@zoiquest.test");
    vi.stubEnv("ZQ_API_URL", "http://api.test");
  });
  afterEach(() => {
    vi.unstubAllEnvs();
    vi.unstubAllGlobals();
  });

  it("is kept out of the dev server's request log: its address carries the sign-in's code and state", () => {
    const requests = nextConfig.logging && nextConfig.logging.incomingRequests;
    const ignored = (address: string) => typeof requests === "object" && (requests.ignore ?? []).some((pattern) => pattern.test(address));
    expect(ignored(`/api/search/gsc-callback?state=${STATE}&code=4%2Fabc`)).toBe(true);
    // Every other request is still printed.
    for (const address of ["/search/settings?gsc=connected", "/api/search/upload", "/api/zq/v1/orgs/1/search/gsc"]) {
      expect(ignored(address), address).toBe(false);
    }
  });

  it("hands Google's answer to the API and returns to the page that started it", async () => {
    const fetched = vi.fn(async () => Response.json({ outcome: "connected", returnTo: "/search/performance" }));
    vi.stubGlobal("fetch", fetched);
    const response = await arrive(`?state=${STATE}&code=4%2Fabc`);
    expect(response.status).toBe(303);
    expect(response.headers.get("location")).toBe("http://localhost:3000/search/performance?gsc=connected");
    const [url, init] = fetched.mock.calls[0] as unknown as [string, RequestInit];
    expect(url).toBe("http://api.test/v1/search/gsc/callback");
    expect(JSON.parse(String(init.body))).toEqual({ state: STATE, code: "4/abc", error: null });
  });

  it("never sends the browser to another site", async () => {
    for (const returnTo of ["https://evil.example/search", "//evil.example/search", "/search/..\\evil", "/elsewhere"]) {
      vi.stubGlobal("fetch", vi.fn(async () => Response.json({ outcome: "connected", returnTo })));
      const location = (await arrive(`?state=${STATE}&code=x`)).headers.get("location") ?? "";
      expect(new URL(location).origin, returnTo).toBe("http://localhost:3000");
      expect(new URL(location).pathname, returnTo).toBe("/search/settings");
    }
  });

  it("reports refusals and missing pieces as outcomes", async () => {
    vi.stubGlobal("fetch", vi.fn(async () => Response.json({ error: { code: "forbidden" } }, { status: 403 })));
    expect((await arrive(`?state=${STATE}&code=x`)).headers.get("location")).toContain("gsc=forbidden");
    expect((await arrive("?state=short")).headers.get("location")).toContain("gsc=unknown_state");
    vi.stubEnv("ZQ_DEV_IDENTITY", "");
    vi.resetModules();
    expect((await arrive(`?state=${STATE}&error=access_denied`)).headers.get("location")).toContain("gsc=sign_in_unavailable");
  });
});

describe("comparedText", () => {
  const value = (values: Partial<ComparedValue>): ComparedValue => ({
    values: 1,
    valueLow: null,
    valueHigh: null,
    valueText: null,
    unit: null,
    sourceLabel: null,
    observedOn: null,
    sourceRow: null,
    ...values,
  });

  it("shows a file's value as stated, and nothing for a missing one", () => {
    expect(comparedText("search_volume", null)).toBeNull();
    expect(comparedText("search_volume", value({ valueLow: 0, valueHigh: 0 }))).toBe("0");
    expect(comparedText("search_volume", value({ valueLow: 1000, valueHigh: 10000, valueText: "1K-10K" }))).toBe("1K-10K");
    expect(comparedText("cpc", value({ valueLow: 1.2, valueHigh: 1.2, unit: "USD" }))).toBe("1.20 USD");
  });

  it("never picks one of several values", () => {
    expect(comparedText("search_volume", value({ values: 2 }))).toBe("2 values");
  });

  it("says how many keywords changed in which way, leaving out the ways none did", () => {
    const counts = { increased: 1200, decreased: 0, unchanged: 3, changed: 0, added: 2, removed: 0, not_comparable: 1 };
    expect(changeCountsText(counts)).toBe("1,200 increased · 3 unchanged · 2 only in the compared file · 1 not comparable");
    expect(changeCountsText({ ...counts, increased: 0, unchanged: 0, added: 0, not_comparable: 0, changed: 1 })).toBe("1 changed, no direction");
  });

  it("says a unit once where both files use it, and beside each figure where they differ", () => {
    const unit = (metric: string, base: string | null | undefined, target: string | null | undefined) =>
      sharedUnit({ metric, base: base === undefined ? null : value({ unit: base }), target: target === undefined ? null : value({ unit: target }) });
    expect(unit("search_volume", "searches/month", "searches/month")).toBe("searches a month");
    expect(unit("keyword_difficulty", "0-100", undefined)).toBe("from 0 to 100");
    expect(unit("keyword_difficulty", undefined, "0-100")).toBe("from 0 to 100");
    // A 0-1 scale beside a 0-100 one, or beside a file that states none, is never given one name.
    expect(unit("competition", "0-1", "0-100")).toBeNull();
    expect(unit("competition", "0-100", null)).toBeNull();
    expect(unit("competition", null, null)).toBeNull();
    // A price has its currency beside it already.
    expect(unit("cpc", "USD", "USD")).toBeNull();
  });
});

// Search Intelligence's own copies of the table and chart (features/search), checked as the console's
// shared ones were.
describe("comparing two periods", () => {
  const figures = (values: Partial<PeriodFigures>): PeriodFigures => ({
    rows: 3,
    clicks: 12,
    impressions: 400,
    ctr: 0.03,
    position: 4.25,
    stated: { clicks: 3, impressions: 3, position: 3 },
    ...values,
  });

  it("writes periods with their year", () => {
    expect(periodText("2026-11-01", "2026-11-30")).toBe("Nov 1, 2026 to Nov 30, 2026");
    expect(periodText("2025-12-31", "2025-12-31")).toBe("Dec 31, 2025");
  });

  it("shows figures, and nothing in place of a missing one", () => {
    expect(periodFigure("clicks", 12400)).toBe("12,400");
    expect(periodFigure("ctr", 0.04273)).toBe("4.27%");
    expect(periodFigure("position", 4.25)).toBe("4.3");
    expect(periodFigure("impressions", null)).toBeNull();
    expect(periodFigure("clicks", 0)).toBe("0");
  });

  it("signs differences; CTR in points, and position without a direction word", () => {
    expect(periodDifference("clicks", 40)).toBe("+40");
    expect(periodDifference("impressions", -1200)).toBe("−1,200");
    expect(periodDifference("ctr", 0.015)).toBe("+1.5 pts");
    expect(periodDifference("position", -1)).toBe("−1.0");
    expect(periodDifference("position", 0.04)).toBe("0.0");
    expect(periodDifference("clicks", null)).toBeNull();
  });

  it("says why a figure is missing", () => {
    expect(periodMissing(null, "clicks", "Not in this period's data")).toBe("Not in this period's data");
    expect(periodMissing(figures({ impressions: null, stated: { clicks: 3, impressions: 0, position: 3 } }), "impressions", "")).toBe("Impressions not stated");
    expect(periodMissing(figures({ clicks: null, stated: { clicks: 2, impressions: 3, position: 3 } }), "ctr", "")).toBe("Clicks stated on 2 of 3 rows");
    expect(periodMissing(figures({ impressions: 0, ctr: null, position: null }), "position", "")).toBe("No impressions to calculate it from");
  });

  it("offers equal periods only when they fit the data", () => {
    expect(periodPreset({ start: "2026-09-25", end: "2026-12-22" }, 28)).toEqual({
      baseStart: "2026-10-28",
      baseEnd: "2026-11-24",
      targetStart: "2026-11-25",
      targetEnd: "2026-12-22",
    });
    expect(periodPreset({ start: "2026-12-01", end: "2026-12-22" }, 28)).toBeNull();
    expect(periodPreset({ start: "2026-02-15", end: "2026-03-01" }, 7)).toEqual({
      baseStart: "2026-02-16",
      baseEnd: "2026-02-22",
      targetStart: "2026-02-23",
      targetEnd: "2026-03-01",
    });
  });
});

describe("imported performance files in a comparison", () => {
  it("shows the days a comparison used until the person types their own", () => {
    const used = { base: { start: "2026-11-03", end: "2026-11-17" }, target: { start: "2026-12-01", end: "2026-12-15" } };
    expect(periodFields(null, used)).toEqual({ baseStart: "2026-11-03", baseEnd: "2026-11-17", targetStart: "2026-12-01", targetEnd: "2026-12-15" });
    const typed = { baseStart: "2026-11-10", baseEnd: "", targetStart: "2026-12-01", targetEnd: "2026-12-15" };
    expect(periodFields(typed, used)).toBe(typed);
    // Nothing was compared yet, or the two could not be: the fields wait for the person.
    expect(periodFields(null, undefined)).toEqual({ baseStart: "", baseEnd: "", targetStart: "", targetEnd: "" });
    expect(periodFields(null, {})).toEqual({ baseStart: "", baseEnd: "", targetStart: "", targetEnd: "" });
  });

  it("names each file's stated source and how its rows are cut", () => {
    expect(importFileLabel({ fileName: "november.csv", declaredSource: "Search Console export", rowShape: "query_page" })).toBe(
      "november.csv (Search Console export) · by search and page",
    );
    expect(importFileLabel({ fileName: "november.csv", declaredSource: null, rowShape: "mixed" })).toBe("november.csv · pages on some rows only");
    expect(importFileLabel({ fileName: "q.csv", declaredSource: "Tool", rowShape: "query" })).toBe("q.csv (Tool) · by search");
  });

  it("names the rows a period leaves out, with their figures, never as 0", () => {
    expect(leftOutText({ rows: 1, clicks: 40, impressions: 900, start: "2026-11-01", end: "2026-11-30" })).toBe(
      "1 row covering Nov 1, 2026 to Nov 30, 2026 left out, as it crosses the period's edge: 40 clicks, 900 impressions",
    );
    expect(leftOutText({ rows: 2, clicks: null, impressions: 1200, start: "2026-10-15", end: "2026-11-14" })).toBe(
      "2 rows covering Oct 15, 2026 to Nov 14, 2026 left out, as they cross the period's edge: clicks not stated on every row, 1,200 impressions",
    );
  });
});

describe("one keyword in words", () => {
  const figures = (clicks: number, impressions: number): PeriodFigures => ({ rows: 1, clicks, impressions, ctr: clicks / impressions, position: 5, stated: { clicks: 1, impressions: 1, position: 1 } });
  const change = (values: Partial<KeywordChange>): KeywordChange => ({
    source: "import",
    property: null,
    import: { id: "i2", fileName: "december.csv", declaredSource: "Search Console export" },
    previousImport: { id: "i1", fileName: "november.csv", declaredSource: "Search Console export" },
    period: { start: "2026-12-01", end: "2026-12-31", days: 31 },
    previousPeriod: { start: "2026-11-01", end: "2026-11-30", days: 30 },
    minImpressions: 10,
    recentDays: null,
    metric: "clicks",
    change: "increased",
    current: figures(80, 2000),
    previous: figures(40, 1600),
    difference: { clicks: 40, impressions: 400, ctr: 0.015, position: -1 },
    percentChange: { clicks: 100, impressions: 25 },
    message: null,
    ...values,
  });

  it("gives a change in percent as the API states it, where 33.33 means 33.33%", () => {
    expect(movement("clicks", 29, 33.33)?.text).toBe("+29 (+33%)");
    expect(movement("impressions", -750, -19.74)?.text).toBe("−750 (−20%)");
    expect(movement("impressions", 1200, 3.41)?.text).toBe("+1,200 (+3.4%)");
    expect(movement("clicks", 2, 0.04)?.text).toBe("+2 (under 0.1%)");
    expect(movement("clicks", 500, 1250)?.text).toBe("+500 (+1,250%)");
  });
  it("says how a keyword moved, by the figure the overview judges by", () => {
    expect(keywordTrend(change({}))).toEqual({ value: "+40 (+100%)", trend: "better", text: "clicks, against the period before" });
    expect(keywordTrend(change({ change: "decreased", metric: "impressions", difference: { clicks: null, impressions: -400, ctr: null, position: null }, percentChange: { clicks: null, impressions: -20 } }))).toEqual({
      value: "−400 (−20%)",
      trend: "worse",
      text: "impressions, against the period before",
    });
    expect(keywordTrend(change({ change: "unchanged", difference: { clicks: 0, impressions: 0, ctr: 0, position: 0 }, percentChange: { clicks: 0, impressions: 0 } })).value).toBe("No change");
  });
  it("never shows a move that was not judged as one", () => {
    const none = { difference: { clicks: null, impressions: null, ctr: null, position: null }, percentChange: { clicks: null, impressions: null } };
    expect(keywordTrend(change({ change: "appeared", previous: null, ...none }))).toEqual({ value: "New", trend: null, text: "It is not in the figures of the period before." });
    expect(keywordTrend(change({ change: "disappeared", current: null, ...none })).value).toBe("Gone");
    expect(keywordTrend(change({ change: "small", ...none }))).toEqual({ value: null, trend: null, text: "Shown fewer than 10 times in both periods, which is too few to judge." });
    for (const kind of ["unchecked", "not_comparable", null] as const) expect(keywordTrend(change({ change: kind, ...none }))).toMatchObject({ value: null, trend: null });
  });
  it("says why there is no trend: nothing to compare with, or no figures at all", () => {
    expect(keywordTrend(change({ change: null, previousPeriod: null, previous: null, difference: null, percentChange: null, message: "There are figures for one period only." })).text).toBe("There are figures for one period only.");
    expect(keywordTrend(null)).toEqual({ value: null, trend: null, text: "Needs clicks or impressions from two periods." });
  });
  it("names where an imported figure comes from and what date it is for", () => {
    expect(metricSource(metric({ sourceLabel: "Ahrefs", observedOn: "2026-11-01" }))).toBe("Ahrefs, keywords.csv, for Nov 1, 2026");
    expect(metricSource(metric({}))).toBe("keywords.csv, no date stated (imported Dec 1, 2026)");
    expect(metricSource(metric({ fileName: null, sourceLabel: "Ahrefs" }))).toBe("Ahrefs, no date stated (imported Dec 1, 2026)");
  });
});

describe("an opportunity's evidence and rule in words", () => {
  it("gives the figures behind it with their names, never a missing one as 0", () => {
    expect(evidenceFacts({ searchConsole: { query: "trail shoes", impressions: 1200, clicks: 6, ctr: 0.005, position: 4.2 }, band: "4-10", bandMedianCtr: 0.031, bandQueries: 14 })).toEqual([
      { label: "Shown in search", value: "1,200 times" },
      { label: "Clicks", value: "6" },
      { label: "CTR", value: "0.5%" },
      { label: "Average position", value: "4.2" },
      { label: "CTR to expect here", value: "3.1%, the middle value of your 14 searches at positions 4-10" },
    ]);
    expect(evidenceFacts({ searchConsole: { impressions: 40, clicks: null, ctr: null, position: null } })).toEqual([{ label: "Shown in search", value: "40 times" }]);
  });
  it("says who states an imported search volume", () => {
    expect(evidenceFacts({ importedSearchVolume: { value: 12000, statedBy: "Ahrefs", observedOn: "2026-11-01", importedAt: "2026-12-01T00:00:00Z" } })).toEqual([{ label: "Search volume", value: "12,000, stated by Ahrefs for Nov 1, 2026" }]);
    expect(evidenceFacts({ importedSearchVolume: { value: 900, statedBy: null, observedOn: null, importedAt: "2026-12-01T00:00:00Z" } })).toEqual([{ label: "Search volume", value: "900, stated by an imported file" }]);
  });
  it("counts a group's and a topic's keywords", () => {
    expect(evidenceFacts({ clusterId: "c1", size: 4, keywords: ["trail shoes", "trail running shoes"], measuredImpressions: null })).toEqual([
      { label: "Keywords in the group", value: "4" },
      { label: "Such as", value: "trail shoes, trail running shoes" },
    ]);
    expect(evidenceFacts({ keywords: 12, mapped: 2, share: 0.167 })).toEqual([
      { label: "Keywords in the topic", value: "12" },
      { label: "With a page", value: "2 (17%)" },
    ]);
    expect(evidenceFacts({ keywords: 12, measuredKeywords: 0 })).toEqual([
      { label: "Keywords in the topic", value: "12" },
      { label: "Seen by Search Console", value: "None of them" },
    ]);
  });
  it("puts every rule the API has into a sentence with its own thresholds", () => {
    const rules: [Record<string, unknown>, string][] = [
      [{ rule: "unmapped_keyword", minImpressions: 50, minImportedVolume: 100 }, "shown at least 50 times"],
      [{ rule: "duplicate_mapping", minPages: 2 }, "2 or more"],
      [{ rule: "unmapped_cluster", minSize: 3 }, "at least 3 keywords"],
      [{ rule: "thin_topic", minKeywords: 5, mappedShareBelow: 0.3 }, "less than 30%"],
      [{ rule: "topic_no_visibility", minKeywords: 5 }, "at least 5 keywords"],
      [{ rule: "multiple_pages", minImpressions: 100, minShare: 0.2 }, "at least 20%"],
      [{ rule: "low_ctr", ratio: 0.5, minImpressions: 200, minBandQueries: 10 }, "less than 50%"],
      [{ rule: "page_two", positionFrom: 11, positionTo: 20, minImpressions: 50 }, "between 11 and 20"],
      [{ rule: "missing_query", minImpressions: 30 }, "shown at least 30 times"],
    ];
    expect(rules.map(([rule]) => rule.rule).sort()).toEqual(Object.keys(OPPORTUNITY_KIND).sort());
    for (const [rule, part] of rules) expect(ruleWords(rule), String(rule.rule)).toContain(part);
    expect(ruleWords({ rule: "something_new" })).toBeNull();
  });
});

describe("the Search table's sorting and filters", () => {
  const columns: Column<{ name: string; n: number | null }>[] = [
    { key: "name", label: "Name", value: (r) => r.name, facet: true },
    { key: "n", label: "N", value: (r) => r.n, missing: "Not checked" },
  ];
  const rows = [{ name: "b", n: null }, { name: "a", n: 10 }, { name: "a", n: 0 }, { name: "c", n: 9 }];
  const order = (down: boolean) => arrangeRows(rows, columns, { query: "", facets: {}, sort: { key: "n", down } }).map((r) => r.n);

  it("sorts numbers as numbers and keeps missing values last, apart from zero", () => {
    expect(order(false)).toEqual([0, 9, 10, null]);
    expect(order(true)).toEqual([10, 9, 0, null]);
    expect(rows[0].n).toBeNull();
  });
  it("finds missing values by their reason", () => {
    expect(arrangeRows(rows, columns, { query: " NOT checked ", facets: {}, sort: null })).toEqual([rows[0]]);
  });
  it("combines filters with the search", () => {
    expect(facetValues(columns[0], rows)).toEqual(["a", "b", "c"]);
    expect(arrangeRows(rows, columns, { query: "10", facets: { name: "a" }, sort: null })).toEqual([rows[1]]);
    expect(arrangeRows(rows, columns, { query: "10", facets: { name: "c" }, sort: null })).toEqual([]);
  });
});

describe("the Search time series' geometry", () => {
  it("breaks the line at a gap", () => {
    const path = linePath([1, 2, null, 3, 4], (i) => i, (v) => v);
    expect(path.match(/M/g)).toHaveLength(2);
  });
  it("covers the maximum with round steps", () => {
    for (const max of [0.58, 0.7, 1, 2180, 14_900]) {
      const { step, top } = niceScale(max);
      expect(top).toBeGreaterThanOrEqual(max);
      expect(top / step).toBeLessThanOrEqual(6);
    }
  });
  it("fills under a line without bridging a gap, and leaves a lone point to its dot", () => {
    const path = areaPath([1, 2, null, 3, null, 4, 5], (i) => i, (v) => v, 0);
    // One closed shape for days 0 and 1, one for days 5 and 6. Day 3 stands alone, so it has none.
    expect(path.match(/Z/g)).toHaveLength(2);
    expect(path).toContain("M0.0,1.0L1.0,2.0L1.0,0.0L0.0,0.0Z");
    expect(path).toContain("M5.0,4.0L6.0,5.0L6.0,0.0L5.0,0.0Z");
  });
  it("starts an axis of places at 1, the top, in whole places that cover the lowest one", () => {
    for (const max of [1, 1.4, 3.2, 8.7, 24, 96]) {
      const ticks = placeTicks(max);
      expect(ticks[0]).toBe(1);
      expect(ticks.at(-1)!).toBeGreaterThanOrEqual(max);
      expect(ticks.length).toBeLessThanOrEqual(7);
      expect(ticks.every(Number.isInteger)).toBe(true);
      expect(new Set(ticks).size).toBe(ticks.length);
    }
  });
});

describe("segments in words", () => {
  it("lists a segment's terms, then its exclusions", () => {
    expect(segmentTerms({ kind: "custom", terms: ["running", "trail running"], exclude: [] })).toBe("Contains running, trail running");
    expect(segmentTerms({ kind: "custom", terms: ["running"], exclude: ["running shorts"] })).toBe("Contains running, but not running shorts");
    expect(segmentTerms({ kind: "brand", terms: ["acme", "acme co"], exclude: [] })).toBe("Contains acme, acme co");
  });
  it("says what non-brand is rather than listing the brand terms as its own", () => {
    expect(segmentTerms({ kind: "non_brand", terms: ["acme"], exclude: [] })).toBe("Contains none of your brand names");
  });
});

describe("figures a file leaves out of some rows", () => {
  const stated = (clicks: number, impressions: number, position: number, rows: number) => ({
    clicks: null,
    impressions: null,
    ctr: null,
    position: null,
    rows,
    stated: { clicks, impressions, position },
  });
  it("names each figure not stated on every row, with how many rows state it", () => {
    expect(unstatedFigures(stated(2, 3, 3, 3))).toBe(
      "Not stated on every row: clicks (2 of 3 rows). A figure is added up only when every row states it, so these show as not available rather than as a sum that counts the empty cells as 0.",
    );
    expect(unstatedFigures(stated(48_000, 49_000, 0, 49_000))).toMatch(/^Not stated on every row: clicks \(48,000 of 49,000 rows\), positions \(0 of 49,000 rows\)\./);
  });
  it("says nothing when every row states every figure, or there is no row", () => {
    expect(unstatedFigures(stated(1, 1, 1, 1))).toBeNull();
    expect(unstatedFigures(stated(0, 0, 0, 0))).toBeNull();
  });
});

describe("the Search Console connection in words", () => {
  it("names the days Google may still revise, as a span only when they follow each other", () => {
    expect(recentDaysText(null)).toBeNull();
    expect(recentDaysText(undefined)).toBeNull();
    expect(recentDaysText({ days: 0, first: "2026-12-21", last: "2026-12-21" })).toBeNull();
    expect(recentDaysText({ days: 1, first: "2026-12-22", last: "2026-12-22" })).toBe("1 day (Dec 22)");
    expect(recentDaysText({ days: 2, first: "2026-12-21", last: "2026-12-22" })).toBe("2 days (Dec 21 to Dec 22)");
    // Two days three days apart: the day between them was read as final, so no span is claimed.
    expect(recentDaysText({ days: 2, first: "2026-12-20", last: "2026-12-22" })).toBe("2 days between Dec 20 and Dec 22");
  });
  it("says a period's figures include such days, and nothing when every day was read as final", () => {
    expect(revisableText({ days: 2, first: "2026-12-21", last: "2026-12-22" })).toBe("Includes 2 days (Dec 21 to Dec 22) that Google may still revise.");
    expect(revisableText(null)).toBeNull();
    expect(revisableText(undefined)).toBeNull();
  });
  it("gives the period behind Discovery's measured queries once for each property", () => {
    const found = (siteUrl: string, recentDays: unknown) => ({ provenance: { source: "gsc", siteUrl, impressions: 40, periodStart: "2026-09-24", periodEnd: "2026-12-22", recentDays } });
    const generated = { provenance: { source: "generated" } };
    const trail = found("sc-domain:trail.example", { days: 1, first: "2026-12-22", last: "2026-12-22" });
    expect(measuredPeriods([generated])).toEqual([]);
    expect(measuredPeriods([trail, generated, trail, found("https://other.example/", null)])).toEqual([
      "Impressions for sc-domain:trail.example are measured from Sep 24 to Dec 22. Includes 1 day (Dec 22) that Google may still revise.",
      "Impressions for https://other.example/ are measured from Sep 24 to Dec 22.",
    ]);
    // A search saved before recent days were recorded says nothing about them.
    expect(measuredPeriods([found("https://older.example/", undefined)])).toEqual(["Impressions for https://older.example/ are measured from Sep 24 to Dec 22."]);
  });
  it("gives the days a topic's keywords were seen in search, or why that is not known", () => {
    const counted = { start: "2026-11-25", end: "2026-12-22", recentDays: { days: 2, first: "2026-12-21", last: "2026-12-22" } };
    const seen = "“Seen in search” counts the keywords Google showed your website for from Nov 25 to Dec 22, as Search Console measured it.";
    expect(measuredKeywordsText({ runId: "r1", measuredAvailable: true, measuredPeriod: counted })).toBe(`${seen} Includes 2 days (Dec 21 to Dec 22) that Google may still revise.`);
    expect(measuredKeywordsText({ runId: "r1", measuredAvailable: true, measuredPeriod: { ...counted, recentDays: null } })).toBe(seen);
    const unknown = "Which topics Google shows you for is not known";
    expect(measuredKeywordsText({ runId: "r1", measuredAvailable: false, measuredPeriod: null })).toBe(`${unknown}: this project uses no Search Console property. That is not the same as none.`);
    expect(measuredKeywordsText({ runId: "r1", measuredAvailable: true, measuredPeriod: null })).toBe(`${unknown} yet: no day of Search Console has been read. That is not the same as none.`);
    expect(measuredKeywordsText({ runId: null, measuredAvailable: true, measuredPeriod: null })).toBe(`${unknown} yet. It is counted once your keywords are grouped.`);
  });
  it("warns above the figures only when they have stopped following Google", () => {
    const at = (state: keyof typeof GSC_HEALTH) => connectionProblem({ state, message: "Synced data is kept." });
    expect(at("needs_reconnect")).toBe("Needs reconnecting. Synced data is kept.");
    for (const state of ["grant_expired", "property_unavailable", "failed", "behind"] as const) expect(at(state)).toBe(`${GSC_HEALTH[state].label}. Synced data is kept.`);
    // A sync on its way, a day Google has not published and a project without Search Console are no problem.
    for (const state of ["current", "syncing", "waiting", "no_newer_figures", "not_configured", "not_connected", "not_linked", "not_synced"] as const) expect(at(state)).toBeNull();
  });
  it("says the next automatic sync is due only once its time has come, and nothing when none will run", () => {
    const next = { nextAutomaticSync: "2026-12-25T08:00:00+00:00" };
    expect(nextSyncText({ nextAutomaticSync: null })).toBeNull();
    expect(nextSyncText(next, new Date("2026-12-25T07:59:00Z"))).toBe("Dec 25, 2026, 08:00 UTC, once the next day is over in California.");
    expect(nextSyncText(next, new Date("2026-12-25T08:00:00Z"))).toBe("Due now. The worker queues it within a minute while it is running.");
  });
  it("says whether the project's website is inside its linked property, naming the property's kind", () => {
    const check = (state: GscHealth["siteCheck"]["state"], siteUrl: string | null, propertyUrl: string | null, propertyKind: GscHealth["siteCheck"]["propertyKind"]) => ({
      state,
      siteUrl,
      propertyUrl,
      propertyKind,
    });
    expect(siteCheckText(check("inside", "https://shop.example.com/", "sc-domain:example.com", "domain"))).toBe("https://shop.example.com/ is inside the Domain property sc-domain:example.com.");
    expect(siteCheckText(check("outside", "https://example.org/", "https://example.com/", "url_prefix"))).toBe(
      "https://example.org/ is not inside the URL-prefix property https://example.com/, so the property's figures do not measure this website. Change the website or link another property.",
    );
    expect(siteCheckText(check("not_set", null, "https://example.com/", "url_prefix"))).toBe("The project has no website address, so it cannot be checked against the property.");
    expect(siteCheckText(check("not_linked", "https://example.com/", null, null))).toBeNull();
  });
  it("says what a connection problem means and what to do, and shows a code it does not know as it is", () => {
    expect(gscProblemText("accessNotConfigured")).toBe("The Search Console API is not turned on in the Google Cloud project of this OAuth client. Turn it on there, wait a few minutes and try again.");
    expect(gscProblemText("invalid_client")).toBe("Google does not accept the client ID or secret in this server's environment file. Correct them there and restart the API and the worker.");
    expect(gscProblemText("invalid_grant")).toBe("Google no longer accepts the authorization: it expired or was withdrawn. Reconnect to renew it.");
    expect(gscProblemText("backendError")).toBe("Google's reason: backendError.");
    expect(gscProblemText("some_new_code")).toBe("Google's reason: some new code.");
  });
  it("says in one line what a sync read, who started it and what it still waits for", () => {
    const sync = { status: "completed", params: { trigger: "schedule", start: "2026-11-30", end: "2026-12-27" }, progress: { daysDone: 28, daysTotal: 28, rows: 84, daysWithoutFigures: 1 }, summary: { rows: 84, days: 28 }, notBefore: null };
    expect(syncText(sync)).toBe("Automatic · Nov 30 to Dec 27 · 28 of 28 days read · 84 rows · Google had no figures yet for 1 of them");
    expect(syncText({ ...sync, status: "running", params: { ...sync.params, trigger: "admin" }, progress: { daysDone: 3, daysTotal: 28, rows: 1200 }, summary: null })).toBe(
      "Started by an admin · Nov 30 to Dec 27 · 3 of 28 days read · 1,200 rows so far",
    );
    expect(syncText({ ...sync, status: "queued", progress: null, summary: null, notBefore: "2026-12-28T09:15:00+00:00" })).toBe("Automatic · Nov 30 to Dec 27 · waiting until Dec 28, 2026, 09:15 UTC");
    // An older run that did not record who started it says nothing about it.
    expect(syncText({ ...sync, params: {}, progress: null, summary: null })).toBe("");
  });
  it("tells an admin what became of the sync they asked for, not only that it was queued", () => {
    const asked = { status: "queued", progress: null, summary: null };
    expect(askedSyncText(asked)).toMatch(/^The sync is queued\./);
    expect(askedSyncText({ ...asked, status: "running", progress: { daysDone: 1, daysTotal: 5 } })).toMatch(/^The sync is queued\./);
    expect(askedSyncText({ status: "completed", progress: { daysDone: 5, daysTotal: 5 }, summary: { rows: 1075, days: 5 } })).toBe("The sync is done: 5 days read, 1,075 rows.");
    expect(askedSyncText({ status: "completed", progress: { daysDone: 1, daysTotal: 1, daysWithoutFigures: 1 }, summary: { rows: 0, days: 1 } })).toBe(
      "The sync is done: 1 day read, 0 rows. Google had no figures yet for 1 of them.",
    );
    // Why one failed is said where its website is listed.
    expect(askedSyncText({ ...asked, status: "failed" })).toBeNull();
  });
  it("writes the dates in the API's sentences as the console writes dates, and leaves names and addresses alone", () => {
    expect(readableDates("Synced through 2026-12-27, the last day already over in California.")).toBe("Synced through Dec 27, 2026, the last day already over in California.");
    expect(readableDates("2 days (2026-12-26 to 2026-12-27) were read early.")).toBe("2 days (Dec 26, 2026 to Dec 27, 2026) were read early.");
    expect(readableDates("Waiting. Next attempt at 2026-12-28T09:15:00+00:00.")).toBe("Waiting. Next attempt at Dec 28, 2026, 09:15 UTC.");
    for (const text of ["queries-2026-12-01.csv has no rows.", "2026-12-01.csv has no rows.", "https://shop.example/2026-12-01/", "2026-13-45", "No dates."]) expect(readableDates(text)).toBe(text);
  });
  it("explains the word query where the API's notes use it, as the pages call it a search", () => {
    const [help, ...notes] = explainedNotes(["Search Console leaves rare queries out of its lists.", "3 days (2026-12-25 to 2026-12-27) are recent."]);
    expect(help).toBe("A query is what someone typed into a search engine. The tables here call it a search.");
    expect(notes).toEqual(["Search Console leaves rare queries out of its lists.", "3 days (Dec 25, 2026 to Dec 27, 2026) are recent."]);
    expect(explainedNotes(["Figures are as the file states them."])).toEqual(["Figures are as the file states them."]);
  });
  it("says why there are no topics by how many groups there are to sort", () => {
    expect(noTopicsText(0)).toMatch(/^No group could be made from your keywords yet/);
    expect(noTopicsText(1)).toMatch(/^You have one keyword group, and a topic brings together at least two/);
    expect(noTopicsText(4)).toMatch(/^None of your 4 keyword groups are alike enough/);
  });
  it("says in plain words what Google lets the connected account do with a property", () => {
    expect(["siteOwner", "siteFullUser", "siteRestrictedUser", "siteUnverifiedUser"].map(accessText)).toEqual(["Owner", "Full access", "Restricted access", "Not verified"]);
    expect(accessText("siteSomethingNew")).toBe("siteSomethingNew");
  });
  it("labels every state the API gives, and shows the ones that stop syncing until someone acts as critical", () => {
    const states: GscHealthState[] = [
      "not_configured",
      "not_connected",
      "needs_reconnect",
      "grant_expired",
      "not_linked",
      "property_unavailable",
      "syncing",
      "waiting",
      "failed",
      "not_synced",
      "behind",
      "no_newer_figures",
      "current",
    ];
    expect(Object.keys(GSC_HEALTH).sort()).toEqual([...states].sort());
    expect(states.filter((s) => GSC_HEALTH[s].tone === "critical").sort()).toEqual(["failed", "grant_expired", "needs_reconnect"]);
    expect(GSC_HEALTH.current).toEqual({ label: "Synced to the latest day", tone: "positive" });
    // Google had nothing for the newest day when last asked: nobody has to act, and nothing is claimed about that day.
    expect(GSC_HEALTH.no_newer_figures).toEqual({ label: "No newer figures from Google", tone: "info" });
    // Until an OAuth client is configured, Search Console shows "Not connected", as Settings does.
    expect(GSC_HEALTH.not_configured).toEqual({ label: "Not connected", tone: "neutral" });
  });
});

describe("days Google may still revise, in the performance chart and its table", () => {
  const day = (date: string, recent: boolean | null | undefined) => ({ date, clicks: 3, impressions: 40, ctr: 0.075, position: 4.25, recent });
  it("adds a column to Search Console's table that says which days were read before they were final", () => {
    const table = trendTable({ source: "gsc", trend: [day("2026-12-20", false), day("2026-12-21", true), day("2026-12-22", undefined)] });
    expect(table.columns).toEqual(["Date", "Clicks", "Impressions", "CTR (calculated)", "Average position (calculated)", REVISABLE]);
    expect(table.rows).toEqual([
      ["Dec 20, 2026", "3", "40", "7.5%", "4.3", "No"],
      ["Dec 21, 2026", "3", "40", "7.5%", "4.3", "Yes"],
      // A day the API said nothing about is not claimed to be final.
      ["Dec 22, 2026", "3", "40", "7.5%", "4.3", "Not known"],
    ]);
  });
  it("leaves an imported file's table without the column, and shows missing figures as not available", () => {
    const table = trendTable({ source: "import", trend: [{ date: "2026-11-01", clicks: null, impressions: 1000, ctr: null, position: null, recent: null }] });
    expect(table.columns).not.toContain(REVISABLE);
    expect(table.rows).toEqual([["Nov 1, 2026", "Not available", "1,000", "Not available", "Not available"]]);
  });

  it("leaves a gap for a day without figures", () => {
    const days = dailyTrend({ source: "gsc", trend: [day("2026-12-20", false), day("2026-12-21", false), day("2026-12-24", true)] });
    expect(days.map((d) => d.date)).toEqual(["2026-12-20", "2026-12-21", "2026-12-22", "2026-12-23", "2026-12-24"]);
    expect(days[2]).toEqual({ date: "2026-12-22", clicks: null, impressions: null, ctr: null, position: null, recent: null });
    // Google leaves out the days without figures, also when no two days in a row have any.
    expect(dailyTrend({ source: "gsc", trend: [day("2026-12-20", false), day("2026-12-22", false)] }).map((d) => d.clicks)).toEqual([3, null, 3]);
    expect(dailyTrend({ source: "gsc", trend: [] })).toEqual([]);
  });
  it("keeps the dates of a file that gives one a week, with a gap for a missing week, and says that the days between have no figures", () => {
    const weeks = [day("2026-12-07", null), day("2026-12-14", null), day("2026-12-28", null)];
    const shown = dailyTrend({ source: "import", trend: weeks });
    expect(shown.map((d) => [d.date, d.clicks])).toEqual([["2026-12-07", 3], ["2026-12-14", 3], ["2026-12-21", null], ["2026-12-28", 3]]);
    // The first of each month: the steps differ, so the dates are left as they are.
    const months = [day("2026-10-01", null), day("2026-11-01", null), day("2026-12-01", null)];
    expect(dailyTrend({ source: "import", trend: months })).toEqual(months);
    expect(trendText({ source: "import", trend: weeks })).toBe("Every search together, on the 3 dates your file has figures for. The days between them have none.");
    expect(trendText({ source: "import", trend: [weeks[0], day("2026-12-08", null), weeks[1]] })).toBe("Every search together, day by day.");
    expect(trendText({ source: "gsc", trend: weeks })).toBe("Every search together, day by day.");
  });
  it("does not fill a thousand years of days for a mistyped year", () => {
    const typed = [day("1026-12-07", null), day("2026-12-08", null), day("2026-12-09", null)];
    expect(dailyTrend({ source: "import", trend: typed }) === typed).toBe(true);
    const years = [day("2016-12-08", null), day("2016-12-09", null), day("2026-12-08", null)];
    expect(dailyTrend({ source: "import", trend: years })).toHaveLength(3653);
  });

  // Rendered without a browser: the chart's markup, with made-up points.
  const series = [
    {
      id: "impressions",
      label: "Impressions",
      color: "var(--color-cobalt)",
      points: [
        { label: "Dec 20", value: 10 },
        { label: "Dec 21", value: 12 },
        { label: "Dec 22", value: 9 },
      ],
    },
  ];
  const chart = (marked?: { label: string; at: boolean[] }) => renderToStaticMarkup(createElement(TimeSeries, { series, kind: "line", format: String, ariaLabel: "Impressions by day", marked }));
  it("tints only the marked days in the chart and names the tint in its legend", () => {
    const html = chart({ label: REVISABLE, at: [false, true, true] });
    expect(html.match(/fill="var\(--color-amber-wash\)"/g)).toHaveLength(2);
    expect(html).toContain(REVISABLE);
  });
  it("draws no tint and no legend entry when no day is marked", () => {
    for (const marked of [undefined, { label: REVISABLE, at: [false, false, false] }]) {
      const html = chart(marked);
      expect(html).not.toContain("--color-amber-wash");
      expect(html).not.toContain(REVISABLE);
    }
  });
});

describe("finding a keyword to add", () => {
  it("puts the keyword typed word for word first, and keeps the order of the others", () => {
    const found = ["best trail shoes", "trail running shoes", "Trail Shoes", "trail shoes sale"].map((text) => ({ text }));
    expect(exactFirst(found, " trail shoes ").map((k) => k.text)).toEqual(["Trail Shoes", "best trail shoes", "trail running shoes", "trail shoes sale"]);
    expect(exactFirst(found, "boots")).toEqual(found);
  });
});
