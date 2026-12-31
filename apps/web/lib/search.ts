/**
 * Search Intelligence: the shapes the ZoiQuest API returns for research projects, and the words the
 * console shows for its codes. Every figure comes from the API. A value the API leaves out or sends as
 * null is shown as missing, never as 0. The API client itself is the console's one client, in
 * lib/website.ts; only the file upload and downloads below need requests of their own.
 */
import { countryName } from "./countries";
import { formatChange, formatDate, formatDateTime, formatNumber } from "./format";
import type { Tone } from "./status";
import type { Waiting } from "./waiting";
import { ApiError, refusalText, type Refusal } from "./website";

export type Intent = "informational" | "navigational" | "commercial" | "transactional" | "unknown" | "ambiguous";
/** In the order every page lists them: from wanting to know to wanting to buy, then a named site, then what the rules leave open. */
export const INTENTS: Intent[] = ["informational", "commercial", "transactional", "navigational", "ambiguous", "unknown"];
/** Whether the intent of any of these keywords was looked at. Before that there is nothing to count. */
export const anyClassified = (counts: Record<string, number>) => INTENTS.some((intent) => (counts[intent] ?? 0) > 0);
export const INTENT_LABEL: Record<string, string> = {
  informational: "Informational",
  navigational: "Navigational",
  commercial: "Commercial investigation",
  transactional: "Transactional",
  unknown: "Unknown",
  ambiguous: "Ambiguous",
  unclassified: "Not classified",
};

/** What a searcher with each intent wants, and the kind of page that answers it. */
export const INTENT_HELP: Record<string, { text: string; page?: string; example?: string }> = {
  informational: { text: "Wants to learn or understand something.", page: "A guide, how-to or answer", example: "how to clean trail shoes" },
  navigational: { text: "Looks for one particular brand, site or page.", page: "Your home, brand or login page", example: "trailco returns" },
  commercial: { text: "Compares the choices before deciding.", page: "A comparison, review or buying guide", example: "best trail running shoes" },
  transactional: { text: "Is ready to buy, book or sign up.", page: "A product, category or sign-up page", example: "buy trail running shoes" },
  ambiguous: { text: "The words fit more than one intent about equally, so a person should decide." },
  unknown: { text: "No rule matched the words. Set the intent yourself if you know it." },
  unclassified: { text: "Not looked at yet." },
};

export type Origin = "user" | "generated" | "import" | "gsc";
export const ORIGIN_LABEL: Record<string, string> = {
  user: "Entered",
  generated: "Generated",
  import: "Imported",
  gsc: "Search Console",
};
export const ORIGIN_HINT: Record<string, string> = {
  user: "Typed in by a person.",
  generated: "Made by ZoiQuest's patterns from a seed. Not evidence of search demand.",
  import: "From a file the organization imported. Its figures are as the file states them.",
  gsc: "A query Search Console measured for the linked property.",
};

/** The ways Discover finds keywords: a short name, and what each one does. */
export const METHOD_LABEL: Record<string, string> = {
  seed: "Your words",
  related: "Related, from your own data",
  modifiers: "Common add-on words",
  questions: "Questions",
  word_order: "Same words, another order",
  context: "Your brand and website",
};
export const METHOD_HELP: Record<string, string> = {
  related: "Keywords already in your organization's projects, imported files or Search Console that share words with yours.",
  modifiers: "Your words with common additions, such as best, cheap, reviews or near me.",
  questions: "Your words as questions, such as how to choose, what is or where to buy.",
  word_order: "The same words in another order.",
  context: "Your words together with the project's brand names and website name.",
};

export const METRIC_LABEL: Record<string, string> = {
  search_volume: "Search volume",
  keyword_difficulty: "Keyword difficulty",
  cpc: "CPC",
  competition: "Competition",
  intent_label: "Intent stated by the file",
};

/** The figures of Search Intelligence in plain English, for people new to search. */
export type MetricTerm = "search_volume" | "keyword_difficulty" | "cpc" | "competition" | "intent" | "trend" | "clicks" | "impressions" | "ctr" | "position";
export const METRIC_HELP: Record<MetricTerm, { label: string; text: string }> = {
  search_volume: { label: "Search volume", text: "How many searches the keyword gets over the period its source states, usually an average month. Higher means more people look for it." },
  keyword_difficulty: { label: "Keyword difficulty", text: "An estimate of how hard it may be to rank for the keyword, usually from 0 (easy) to 100 (hard). Every tool has its own method, so compare scores from one source only." },
  cpc: { label: "CPC", text: "Cost per click: about what an advertiser pays for one click on an ad for this keyword. A higher price often means the visitors are worth more." },
  competition: { label: "Competition", text: "How many advertisers bid on the keyword, as its source states it. It is about ads, not about how hard it is to rank without paying." },
  intent: { label: "Search intent", text: "What the searcher is trying to do: learn something, find a site, compare choices or buy. It tells you which kind of page to make." },
  trend: { label: "Trend", text: "How the figures change over time: whether interest in the keyword, or your results for it, grow or shrink." },
  clicks: { label: "Clicks", text: "How many times someone clicked a search result and came to your website." },
  impressions: { label: "Impressions", text: "How many times your website was shown in search results, whether or not anyone clicked it." },
  ctr: { label: "CTR", text: "Click-through rate: clicks divided by impressions. 2% means 2 clicks for every 100 times you were shown." },
  position: { label: "Average position", text: "Your average place in the search results. 1 is the top, so a lower number is better. The first page usually holds places 1 to 10." },
};

/** What each kind of opportunity is called, and what it means. The API gives the evidence and what to do. */
export const OPPORTUNITY_KIND: Record<string, { label: string; text: string }> = {
  unmapped_keyword: { label: "Keyword without a page", text: "A file or Search Console says people search for it, but none of your pages is chosen for it yet." },
  unmapped_cluster: { label: "Keyword group without a page", text: "A whole group of similar keywords has no page yet. One page could serve them all." },
  thin_topic: { label: "Topic with few pages", text: "Most of the topic's keywords have no page yet." },
  duplicate_mapping: { label: "Same keyword on several pages", text: "Your own pages may compete with each other for this keyword." },
  multiple_pages: { label: "Several pages rank for one search", text: "Google shows more than one of your pages for the same search." },
  low_ctr: { label: "Seen, but rarely clicked", text: "You are shown for this search, but fewer people click than for your other searches at similar places." },
  page_two: { label: "Close to page one", text: "You rank on the second page of results. A better page could reach the first." },
  missing_query: { label: "Search you don't track yet", text: "Your website is shown for this search, but it is not among your keywords." },
  topic_no_visibility: { label: "Topic you are rarely seen for", text: "Search Console lists none of the topic's keywords for your website. It leaves out rare searches." },
};
export const opportunityLabel = (kind: string) => OPPORTUNITY_KIND[kind]?.label ?? kind.replace(/_/g, " ");

export const EVIDENCE_CLASS: Record<string, string> = {
  measured: "Measured by Search Console",
  imported: "Stated by an imported file",
  mapping: "From your page mapping",
};
export const OPPORTUNITY_STATUS: Record<string, string> = {
  open: "To review",
  accepted: "Working on it",
  dismissed: "Dismissed",
  resolved: "No longer found",
};

export const RUN_STATUS: Record<string, string> = {
  queued: "Waiting",
  running: "Running",
  completed: "Completed",
  failed: "Failed",
  cancelled: "Cancelled",
};

export const IMPORT_STATUS: Record<string, string> = {
  reading: "Being read",
  staged: "Waiting for review",
  importing: "Being imported",
  committed: "Imported",
  cancelled: "Discarded",
  expired: "Expired",
  failed: "Refused",
};

export const IMPORT_FIELD_LABEL: Record<string, string> = {
  keyword: "Keyword",
  search_volume: "Search volume",
  keyword_difficulty: "Keyword difficulty",
  cpc: "CPC",
  competition: "Competition",
  intent: "Intent label",
  country: "Country",
  language: "Language",
  source: "Source",
  date: "Date",
  clicks: "Clicks",
  impressions: "Impressions",
  ctr: "CTR",
  position: "Average position",
  page: "Page",
};

export const GSC_STATUS: Record<string, string> = {
  not_connected: "Not connected",
  pending: "Waiting for Google sign-in",
  active: "Connected",
  needs_reconnect: "Needs reconnecting",
  disconnected: "Disconnected",
  failed: "Connection failed",
};

/** Why the performance report has no data for a source. */
export const PERFORMANCE_REASON: Record<string, string> = {
  not_linked: "Search Console is not connected to this project yet, so there are no measured figures.",
  no_data: "Search Console is connected, but none of its days has been read yet. The first figures arrive with the first sync.",
  no_import: "None of this project's imported files has clicks, impressions, CTR or position.",
};

export interface Project {
  id: string;
  name: string;
  language: string;
  country: string | null;
  category: string | null;
  brandTerms: string[];
  siteUrl: string | null;
  siteUrlChecked: boolean;
  gscPropertyId: string | null;
  createdAt: string;
  updatedAt: string | null;
  keywordCount: number;
}

export interface Activity {
  id?: number;
  action: string;
  outcome?: string;
  at: string;
  by: string | null;
  targetType?: string | null;
  targetId?: string | null;
  detail: Record<string, unknown> | null;
}

/** What would help the project next, as the API works it out from the project's state. */
export interface NextStep {
  code: string;
  count?: number;
  importId?: string;
  fileName?: string;
}

export interface Overview {
  project: Project;
  /** The most useful first. */
  nextSteps: NextStep[];
  keywords: { total: number; byOrigin: Record<string, number>; withImportedMetrics: number };
  intent: { byIntent: Record<string, number>; manual: number; unsupportedLanguage: number };
  clusters: { runId: string; at: string | null; threshold: number; clusters: number; clustered: number; unclustered: number } | null;
  topClusters: { id: string; name: string; size: number; mappedKeywords: number }[];
  topics: { generated: number; manual: number };
  topicCoverage: Topic[];
  mapping: { mappedKeywords: number; unmappedKeywords: number; pages: number };
  lists: number;
  imports: { committed: number; lastAt: string | null };
  searchConsole: GscSummary;
  opportunities: {
    open: number;
    byKind: Record<string, number>;
    recent: { id: string; kind: string; title: string; evidenceClass: string; lastSeenAt: string }[];
  };
  recentActivity: Activity[];
  /** The latest changes to the project: its activity without downloads, unsaved ideas and files not imported. */
  recentChanges: Activity[];
  generatedAt: string;
  freshnessDays: number;
}

export interface GscSummary {
  configured: boolean;
  status: string;
  connectedAt: string | null;
  lastErrorCode: string | null;
  properties: number;
  selectedProperties: number;
  linkedProperty: { id: string; siteUrl: string; syncedFrom: string | null; syncedThrough: string | null } | null;
  measuredKeywords: number | null;
  totals: Figures | null;
  /** Brand queries' share of the clicks of the queries Search Console lists; null without brand terms or data. */
  brandShare?: { brandClicks: number; listedClicks: number; share: number | null; periodStart: string; periodEnd: string; matching: string } | null;
  /** The state of the project's Search Console data. */
  health: GscHealth;
}

export interface Figures {
  clicks: number | null;
  impressions: number | null;
  ctr: number | null;
  position: number | null;
}

export interface MetricValue {
  metric: string;
  valueLow: number | null;
  valueHigh: number | null;
  valueText: string | null;
  unit: string | null;
  source: "import";
  sourceLabel: string | null;
  importId: string;
  fileName: string | null;
  sourceRow: number | null;
  observedOn: string | null;
  collectedAt: string;
  otherValues?: number;
}

export type GscEntry =
  | (Figures & { found: true; periodStart: string; periodEnd: string; recentDays: RecentDays | null; source: "gsc" })
  | { found: false; periodStart: string; periodEnd: string; recentDays: RecentDays | null; source: "gsc" };

export interface Keyword {
  id: string;
  text: string;
  normalized: string;
  variantKey: string;
  country: string | null;
  language: string;
  wordCount: number;
  charCount: number;
  origin: Origin;
  originDetail: Record<string, unknown> | null;
  intent: Intent | null;
  intentMethod: "rules" | "manual" | null;
  intentMargin: number | null;
  createdAt: string;
}

export interface KeywordRow extends Keyword {
  metrics: Record<string, MetricValue>;
  pages: number;
  lists: number;
  cluster: { id: string; name: string } | null;
  /** Null when no Search Console property is linked to the project. */
  searchConsole: GscEntry | null;
}

export interface Page<T> {
  items: T[];
  nextCursor: string | null;
  total: number | null;
}

/** The keyword typed word for word before longer ones that contain it. The others keep their order. */
export function exactFirst<K extends { text: string }>(found: K[], typed: string): K[] {
  const wanted = typed.trim().toLowerCase();
  const exact = (keyword: K) => keyword.text.toLowerCase() === wanted;
  return [...found.filter(exact), ...found.filter((keyword) => !exact(keyword))];
}

export type FigureName = "search_volume" | "keyword_difficulty" | "cpc" | "competition";
/** Keywords can be ordered by these; a keyword without the figure comes last either way. */
export type KeywordSort = "text" | "newest" | "oldest" | "words" | "volume" | "difficulty" | "cpc" | "clicks" | "impressions" | "position";
export interface KeywordPage extends Page<KeywordRow> {
  /** The order the keywords are in, which the API picks when none is chosen. */
  order: { sort: KeywordSort; desc: boolean };
  /** The imported metrics any keyword of the project has. The others would be empty columns. */
  metricsAvailable: string[];
}

export interface IntentDetail {
  intent: Intent | null;
  method: "rules" | "manual" | null;
  ruleset: number | null;
  margin: number | null;
  rulesIntent: Intent | null;
  matched: { rule: string; words: string; intent: string; weight: number }[];
  scores: Record<string, number>;
  candidates: string[] | null;
  reason: string | null;
  note: string | null;
  setBy: string | null;
  setAt: string | null;
  supported: boolean;
}

/** How one keyword did in the two periods the overview compares, judged by the overview's rules. */
export interface KeywordChange {
  source: "gsc" | "import";
  property: { id: string; siteUrl: string } | null;
  import: { id: string; fileName: string; declaredSource: string | null } | null;
  previousImport: { id: string; fileName: string; declaredSource: string | null } | null;
  period: { start: string; end: string; days: number };
  previousPeriod: { start: string; end: string; days: number } | null;
  minImpressions: number;
  recentDays: RecentDays | null;
  /** What it is judged by; null when neither clicks nor impressions are stated. */
  metric: "clicks" | "impressions" | null;
  /** Null when neither period's figures have the keyword, or when nothing is compared. */
  change: PeriodChange | null;
  current: StatedFigures | null;
  previous: StatedFigures | null;
  difference: Record<PeriodMetric, number | null> | null;
  percentChange: { clicks: number | null; impressions: number | null } | null;
  /** Why nothing is compared. */
  message: string | null;
}

export interface KeywordDetail {
  keyword: Keyword;
  createdBy: string | null;
  intent: IntentDetail;
  metrics: MetricValue[];
  lists: { id: string; name: string }[];
  cluster: {
    id: string;
    name: string;
    runId: string;
    size: number;
    similarityToLead: number | null;
    assigned: string;
    lead: { id: string; text: string } | null;
    topic: { id: string; name: string } | null;
  } | null;
  mappings: { id: string; url: string; role: "primary" | "secondary"; note: string | null; createdAt: string; removedAt: string | null; removalReason: string | null; active: boolean }[];
  performance: {
    /** Null when the project has no clicks or impressions at all. */
    change: KeywordChange | null;
    searchConsole: {
      siteUrl: string;
      periodStart: string;
      periodEnd: string;
      /** The days of the period Google may still revise. */
      recentDays: RecentDays | null;
      found: boolean;
      totals: Figures;
      /** recent: a day read before Google called its figures final. */
      daily: (Figures & { date: string; recent: boolean })[];
      pages: (Figures & { page: string })[];
    } | null;
    searchConsoleLinked: boolean;
    imported: (Figures & { importId: string; fileName: string; declaredSource: string | null; periodStart: string | null; periodEnd: string | null; rows: number })[];
  };
  variants: { id: string; text: string }[];
  similar: { id: string; text: string; similarity: number }[];
  history: Activity[];
  segments: KeywordSegment[];
}

// Segments ----------------------------------------------------------------------------------------

export type SegmentKind = "brand" | "non_brand" | "custom";

export interface Segment {
  id: string;
  name: string;
  kind: SegmentKind;
  terms: string[];
  exclude: string[];
  createdAt: string | null;
  updatedAt: string | null;
  /** How many of the project's keywords the segment holds. */
  keywords?: number;
}

export interface SegmentList {
  matching: string;
  rules: string;
  today: string;
  brandTerms: string[];
  brandTermsSet: boolean;
  noBrandTerms: string | null;
  segments: Segment[];
  limits: { segments: number; terms: number; exclude: number; termCharacters: number; nameCharacters: number };
}

export interface KeywordSegment {
  id: string;
  name: string;
  kind: SegmentKind;
  inside: boolean;
  /** The term that matched, also when an exclusion then took the keyword out. */
  term: string | null;
  excludedBy: string | null;
}

/** Summed figures: a figure is null unless every row states it. */
export interface StatedFigures extends Figures {
  rows: number;
  stated: { clicks: number; impressions: number; position: number };
}

const UNSTATED_WORD = { clicks: "clicks", impressions: "impressions", position: "positions" } as const;

/** The figures a file's rows do not all state, which are therefore not added up: null when every row states every figure. */
export function unstatedFigures(figures: StatedFigures): string | null {
  if (!figures.rows) return null;
  const partial = (["clicks", "impressions", "position"] as const).filter((f) => figures.stated[f] < figures.rows);
  if (partial.length === 0) return null;
  const listed = partial.map((f) => `${UNSTATED_WORD[f]} (${formatNumber(figures.stated[f])} of ${formatNumber(figures.rows)} rows)`).join(", ");
  return `Not stated on every row: ${listed}. A figure is added up only when every row states it, so these show as not available rather than as a sum that counts the empty cells as 0.`;
}

export interface SegmentPerformance {
  source: "gsc" | "import";
  property: { id: string; siteUrl: string } | null;
  import: { id: string; fileName: string; declaredSource: string | null } | null;
  available: boolean;
  reason?: string;
  matching: string;
  rules: string;
  brandTermsSet: boolean;
  dataRange?: { start: string; end: string };
  period?: { start: string; end: string };
  /** figures is null when no query of the period is in the segment. */
  segments: (Segment & { queries: number; figures: StatedFigures | null })[];
  listed?: { queries: number; figures: StatedFigures };
  totals?: StatedFigures | null;
  /** Search Console's queries it does not list one by one: its totals less its listed queries. */
  unlisted?: { figures: Figures } | null;
  notes: string[];
  imports: { id: string; fileName: string; declaredSource: string | null; committedAt: string; rowShape: RowShape }[];
}

export const SEGMENT_KIND: Record<SegmentKind, string> = {
  brand: "From your brand names",
  non_brand: "Without them",
  custom: "Your segment",
};

export interface KeywordList {
  id: string;
  name: string;
  description: string | null;
  keywordCount: number;
  createdAt: string;
  updatedAt: string | null;
}
export interface KeywordListDetail extends KeywordList {
  createdBy: string | null;
  intents: Record<string, number>;
  history: Activity[];
}

export interface Candidate {
  text: string;
  normalized: string;
  method: string;
  seed: string | null;
  origin: Origin;
  similarity: number | null;
  provenance: Record<string, unknown>;
  inProject: boolean;
  keywordId: string | null;
  variantOf: { id: string; text: string } | null;
}
export interface Discovery {
  runId: string;
  at: string;
  params: { seeds: string[]; language: string; country: string | null; methods: string[]; category: string | null; brand: string | null; website: string | null };
  found: number;
  kept: number;
  byMethod: Record<string, number>;
  /** Methods that have no patterns for the project's language, such as questions outside English. */
  unsupportedMethods: string[];
  invalidSeeds: { text: string; reason: string }[];
  candidates: Candidate[];
  limit: number;
}
export interface DiscoverySummary {
  runId: string;
  at: string;
  seeds: string[];
  methods: string[];
  kept: number;
  byMethod: Record<string, number>;
}

export interface AddResult {
  added: number;
  existing: number;
  invalid: { text: string; reason: string }[];
  addedToList: number;
  keywordIds: string[];
}

export type Cell = string | number | boolean | null | { formula: string } | { error: string } | { tooLong: number };

export interface ImportRun {
  id: string;
  fileName: string;
  fileFormat: "csv" | "xlsx";
  byteSize: number;
  sha256: string;
  encoding: string | null;
  delimiter: string | null;
  sheetName: string | null;
  status: "reading" | "staged" | "importing" | "committed" | "cancelled" | "expired" | "failed";
  /** Null until the file has been read. */
  rowCount: number | null;
  header: string[];
  suggestedMapping: Record<string, number>;
  columnMapping: Record<string, number> | null;
  declaredSource: string | null;
  periodStart: string | null;
  periodEnd: string | null;
  result: Record<string, unknown> | null;
  error: string | null;
  createdAt: string;
  expiresAt: string | null;
  committedAt: string | null;
  sample?: Cell[][];
  warnings?: string[];
  invalidRows?: InvalidRow[];
  /** Imports of this project that already hold a file with exactly the same content. */
  sameFile?: { id: string; fileName: string; committedAt: string | null }[];
  /** While the worker reads or imports a large file: its waiting or running task. */
  run?: FileRun | null;
}
/** The worker's task for a file, with what it waits for while it waits. */
export interface FileRun extends Partial<Waiting> {
  id: string;
  status: "queued" | "running";
  attempts: number;
  queuedAt: string;
  startedAt: string | null;
  note: string | null;
}
/** Whether the worker is at the file now, so its state changes by itself. */
export const inBackground = ({ status }: { status: string }) => status === "reading" || status === "importing";
export interface InvalidRow {
  row: number;
  field: string | null;
  reason: string;
}
export interface ImportCheck {
  rows: number;
  validRows: number;
  invalidRows: number;
  duplicateRows: number;
  keywordsInFile: number;
  existingKeywords: number;
  newKeywords: number;
  metricValues: Record<string, number>;
  performanceRows: number;
  warnings: string[];
  invalid: InvalidRow[];
}
/** The answer for a large file until the worker has checked it: the same request asked again gives the result. */
export interface CheckUnderWay {
  checking: true;
  run: FileRun;
}
export const isChecking = (answer: ImportCheck | CheckUnderWay | undefined): answer is CheckUnderWay => answer !== undefined && "checking" in answer;

export interface Run extends Partial<Waiting> {
  id: string;
  kind: string;
  status: string;
  algorithm: string | null;
  params: Record<string, unknown>;
  summary: Record<string, unknown> | null;
  progress?: Record<string, unknown>;
  error: string | null;
  requestedBy?: string | null;
  createdAt: string;
  startedAt?: string | null;
  finishedAt: string | null;
}

export interface ClusterRunSummary {
  keywords: number;
  clusters: number;
  clustered: number;
  unclustered: number;
  carriedLocked: number;
  largest: number;
  median: number;
  languages: Record<string, number>;
  stability: { previousRunId: string; clustersLargelyUnchanged: number; clusters: number } | null;
  seconds: number;
}

export interface ClusterRow {
  id: string;
  name: string;
  nameOrigin: "generated" | "manual";
  size: number;
  mappedKeywords: number;
  locked: boolean;
  leadKeywordId: string | null;
  topic: { id: string; name: string } | null;
  sample: { id: string; text: string; similarity: number | null }[];
}
export interface ClusterList {
  run: Run | null;
  latestRunId: string | null;
  activeRun: Run | null;
  editable: boolean;
  items: ClusterRow[];
  total: number;
}
export interface ClusterDetail {
  id: string;
  name: string;
  nameOrigin: "generated" | "manual";
  size: number;
  locked: boolean;
  runId: string;
  threshold: number;
  algorithm: string;
  editable: boolean;
  leadKeywordId: string | null;
  topic: { id: string; name: string } | null;
  members: { keywordId: string; text: string; similarity: number | null; assigned: "algorithm" | "manual"; isLead: boolean; intent: string | null; mapped: boolean }[];
  history: Activity[];
}

export interface Topic {
  id: string;
  name: string;
  origin: "generated" | "manual";
  locked: boolean;
  parentId: string | null;
  archivedAt: string | null;
  createdAt: string;
  /** For a main topic, its subtopics' figures are included. */
  clusters: number;
  keywords: number;
  mappedKeywords: number;
  /** Null when no Search Console property is linked: not measured, which is not zero. */
  measuredKeywords: number | null;
}
export interface TopicTree {
  runId: string | null;
  threshold: number;
  items: (Topic & { subtopics: Topic[] })[];
  /** Null before the first clustering run. */
  clustersWithoutTopic: number | null;
  archived: Topic[];
  measuredAvailable: boolean;
  /** The days the measured keywords were counted over. Null when none were counted. */
  measuredPeriod: { start: string; end: string; recentDays: RecentDays | null } | null;
}
export interface TopicDetail extends Topic {
  parent: { id: string; name: string } | null;
  subtopics: Topic[];
  clusterList: { id: string; name: string; size: number; topicId: string; locked: boolean }[];
  related: { id: string; name: string; overlap: number }[];
  topTerms: { term: string; keywords: number }[];
  history: Activity[];
}

export interface Mapping {
  id: string;
  keywordId: string;
  keyword: string;
  url: string;
  urlHash: string;
  role: "primary" | "secondary";
  note: string | null;
  createdAt: string;
  removedAt: string | null;
  removalReason: string | null;
  checked: boolean;
  by?: string | null;
}
export interface MappedPage {
  url: string;
  urlHash: string;
  keywords: number;
  primary: Mapping | null;
  mappings: Mapping[];
  duplicateTargeting: number;
  lastChangedAt: string;
  checked: boolean;
}
export interface MappingResult {
  url: string;
  urlHash: string;
  added: number;
  changed: number;
  unchanged: number;
  demotedKeywordId: string | null;
  duplicateTargeting: { keywordId: string; text: string; otherPages: { url: string; role: string }[] }[];
}
export interface Conflict {
  keywordId: string;
  text: string;
  pages: { url: string; role: string; mappingId: string }[];
  primaryOnSeveral: boolean;
}

export interface Opportunity {
  id: string;
  kind: string;
  title: string;
  reason: string;
  subject: Record<string, unknown>;
  evidence: Record<string, unknown>;
  sources: string[];
  periodStart: string | null;
  periodEnd: string | null;
  calculation: Record<string, unknown>;
  limitations: string;
  suggestedAction: string;
  evidenceClass: "measured" | "imported" | "mapping";
  impressions: number | null;
  status: "open" | "accepted" | "dismissed" | "resolved";
  statusReason: string | null;
  statusChangedAt: string | null;
  firstSeenAt: string;
  lastSeenAt: string;
  history?: Activity[];
}
export interface OpportunityList {
  items: Opportunity[];
  total: number;
  byStatus: Record<string, number>;
  openByKind: Record<string, number>;
  lastRun: { id: string; at: string; summary: Record<string, unknown> } | null;
  ruleset: number;
}
export interface OpportunityRun {
  runId: string;
  found: Record<string, number>;
  new: number;
  updated: number;
  reopened: number;
  resolved: number;
  skipped: { rules: string[]; reason: string }[];
}

export interface PerformanceRow extends Figures {
  key: string;
  /** The project's keyword this query is, or null when it is not one of them (or the row is not a query). */
  keywordId: string | null;
  previous: Figures | null;
}

/** A query in the overview's performance summary. previous is null when it was not in the earlier period. */
export interface SummaryRow {
  label: string;
  keywordId: string | null;
  current: StatedFigures;
  previous: StatedFigures | null;
  difference: Record<PeriodMetric, number | null> | null;
  percentChange: { clicks: number | null; impressions: number | null } | null;
}

/** The latest period the project has performance figures for, against the one before when they can be compared. */
export type PerformanceSummary =
  | { available: false; reason: string; source: "gsc" | "import" | null; imports: PerformanceFile[]; health: GscHealth }
  | {
      available: true;
      imports: PerformanceFile[];
      health: GscHealth;
      /** The days the source has figures for. */
      dataRange: { start: string; end: string };
      /** The period lengths to offer, in days: none for a file whose rows cover many days each. */
      presets: number[];
      source: "gsc" | "import";
      property: { id: string; siteUrl: string } | null;
      import: { id: string; fileName: string; declaredSource: string | null } | null;
      previousImport: { id: string; fileName: string; declaredSource: string | null } | null;
      period: { start: string; end: string; days: number };
      previousPeriod: { start: string; end: string; days: number } | null;
      minImpressions: number;
      totals: StatedFigures;
      previousTotals: StatedFigures | null;
      difference: Record<PeriodMetric, number | null> | null;
      percentChange: { clicks: number | null; impressions: number | null } | null;
      /** What "better" and "worse" are judged by: clicks, or impressions when no clicks are stated. */
      metric: "clicks" | "impressions" | null;
      trend: (Figures & { date: string; recent?: boolean | null })[];
      recentDays: RecentDays | null;
      /** small: too few impressions in both periods. unchecked: impressions not stated. Neither is judged. */
      counts: { improving: number; declining: number; appeared: number; disappeared: number; small: number; unchecked: number } | null;
      top: SummaryRow[];
      improving: SummaryRow[];
      declining: SummaryRow[];
      comparison: { available: true } | { available: false; reason: string; message: string };
    };
/** An imported file with clicks, impressions, CTR or position. */
export interface PerformanceFile {
  id: string;
  fileName: string;
  declaredSource: string | null;
  committedAt: string;
  rowShape: RowShape;
}
export type Grouping = "query" | "page" | "country" | "device";
export interface Performance {
  source: "gsc" | "import";
  grouping: Grouping;
  property: { id: string; siteUrl: string } | null;
  import: { id: string; fileName: string; declaredSource: string | null } | null;
  available: boolean;
  reason?: string;
  dataRange?: { start: string; end: string };
  period?: { start: string; end: string };
  previousPeriod?: { start: string; end: string } | null;
  totals?: StatedFigures;
  previousTotals?: StatedFigures | null;
  totalsBasis?: string;
  /** recent: a Search Console day read before Google called its figures final; null for a file. */
  trend?: (Figures & { date: string; recent?: boolean | null })[];
  /** The days of the period Google may still revise (Search Console only). */
  recentDays?: RecentDays | null;
  /** The project's Search Console connection, when the source is Search Console. */
  health?: GscHealth;
  rowsAvailable?: boolean;
  rows?: PerformanceRow[];
  totalRows?: number;
  calculated?: string[];
  notes?: string[];
  /** The segment the query table is limited to. */
  segment?: Segment | null;
  imports: PerformanceFile[];
}

export interface GscProperty {
  id: string;
  siteUrl: string;
  permissionLevel: string;
  selected: boolean;
  available: boolean;
  kind: PropertyKind;
  /** Synced by the worker once a day, by itself. */
  autoSync: boolean;
  /** The last Search Console day an automatic sync was queued for, or found already read. */
  autoSyncDay: string | null;
  syncedFrom: string | null;
  syncedThrough: string | null;
  rows: number;
  linkedProjects: number;
}
export interface GscSync extends Partial<Waiting> {
  id: string;
  propertyId: string;
  status: string;
  params: Record<string, unknown>;
  /** Days without figures: recent ones Google had nothing for yet. They do not count as synced. */
  progress: { next?: string; daysDone?: number; daysTotal?: number; rows?: number; daysWithoutFigures?: number } | null;
  summary: { rows?: number; days?: number } | null;
  error: string | null;
  createdAt: string;
  startedAt: string | null;
  finishedAt: string | null;
  notBefore: string | null;
}
export interface GscOverview {
  configured: boolean;
  isAdmin: boolean;
  scope: string;
  redirectUri: string | null;
  connection: {
    id: string;
    status: string;
    connectedAt: string | null;
    disconnectedAt: string | null;
    scope: string | null;
    lastErrorCode: string | null;
    lastErrorAt: string | null;
    pending: boolean;
  } | null;
  properties: GscProperty[];
  syncs: GscSync[];
  limits: { initialDays: number; resyncDays: number; rowsPerDay: number; retentionDays: number };
  /** expectedThrough: the last day over in California; nextDayAt: when the next one is. */
  schedule: { expectedThrough: string; nextDayAt: string; maxWaitMinutes: number };
}

export type PropertyKind = "domain" | "url_prefix";
export const PROPERTY_KIND: Record<PropertyKind, string> = { domain: "Domain property", url_prefix: "URL-prefix property" };

export interface RecentDays {
  days: number;
  first: string;
  last: string;
}

/** Why the last call to Google failed: its own code, or one of ZoiQuest's, in words an admin can act on. */
const GSC_PROBLEM: Record<string, string> = {
  accessNotConfigured: "The Search Console API is not turned on in the Google Cloud project of this OAuth client. Turn it on there, wait a few minutes and try again.",
  invalid_client: "Google does not accept the client ID or secret in this server's environment file. Correct them there and restart the API and the worker.",
  invalid_grant: "Google no longer accepts the authorization: it expired or was withdrawn. Reconnect to renew it.",
  access_denied: "The sign-in was cancelled at Google.",
  expired: "The sign-in took too long and expired. Start it again.",
  scope_missing: "Read access to Search Console was not granted. Connect again and allow it on Google's page.",
  no_refresh_token: "Google did not return a lasting authorization. Remove ZoiQuest's access in your Google account and connect again.",
  token_unreadable: "The stored authorization cannot be read with this server's token key. Reconnect to store a new one.",
  unexpected_answer: "Google's answer had a row without its clicks or impressions, so the sync stopped and nothing was filled in.",
  network: "Google could not be reached. Try again later.",
};
export function gscProblemText(code: string): string {
  return GSC_PROBLEM[code] ?? `Google's reason: ${code.replace(/_/g, " ")}.`;
}

const GSC_ACCESS: Record<string, string> = {
  siteOwner: "Owner",
  siteFullUser: "Full access",
  siteRestrictedUser: "Restricted access",
  siteUnverifiedUser: "Not verified",
};
/** What Google lets the connected account do with a property; a level it adds later is shown as it is. */
export const accessText = (level: string) => GSC_ACCESS[level] ?? level;

/** One sync in a line: who started it, its days, how far it read and what it waits for. */
export function syncText({ status, params, progress, summary, notBefore }: Pick<GscSync, "status" | "params" | "progress" | "summary" | "notBefore">): string {
  const rows = (n: number) => `${formatNumber(n)} ${n === 1 ? "row" : "rows"}`;
  return [
    params.trigger === "schedule" ? "Automatic" : params.trigger === "admin" ? "Started by an admin" : null,
    params.start && params.end ? `${formatDate(String(params.start))} to ${formatDate(String(params.end))}` : null,
    progress?.daysTotal ? `${formatNumber(progress.daysDone ?? 0)} of ${formatNumber(progress.daysTotal)} days read` : null,
    summary?.rows !== undefined ? rows(summary.rows) : progress?.rows !== undefined ? `${rows(progress.rows)} so far` : null,
    progress?.daysWithoutFigures ? `Google had no figures yet for ${formatNumber(progress.daysWithoutFigures)} of them` : null,
    notBefore && status === "queued" ? `waiting until ${formatDateTime(notBefore)}` : null,
  ]
    .filter(Boolean)
    .join(" · ");
}

export const SYNC_ASKED = "The sync is queued. The background worker reads Google day by day, and this page follows it.";
/**
 * What became of the sync an admin asked for here, as this page follows it. Null for one that failed:
 * its website's own line says why.
 */
export function askedSyncText({ status, progress, summary }: Pick<GscSync, "status" | "progress" | "summary">): string | null {
  if (status === "queued" || status === "running") return SYNC_ASKED;
  if (status !== "completed") return null;
  const read = `The sync is done: ${many(progress?.daysDone ?? summary?.days ?? 0, "day", "days")} read, ${many(summary?.rows ?? 0, "row", "rows")}.`;
  return progress?.daysWithoutFigures ? `${read} Google had no figures yet for ${formatNumber(progress.daysWithoutFigures)} of them.` : read;
}

export type GscHealthState =
  | "not_configured"
  | "not_connected"
  | "needs_reconnect"
  | "grant_expired"
  | "not_linked"
  | "property_unavailable"
  | "syncing"
  | "waiting"
  | "failed"
  | "not_synced"
  | "behind"
  | "no_newer_figures"
  | "current";

/** The state of a project's Search Console data, as the overview and the performance report give it. */
export interface GscHealth {
  state: GscHealthState;
  message: string;
  configured: boolean;
  connection: { status: string; connectedAt: string | null; lastErrorCode: string | null; lastErrorAt: string | null; grantExpiresAt: string | null } | null;
  property: {
    id: string;
    siteUrl: string;
    kind: PropertyKind;
    permissionLevel: string;
    available: boolean;
    selected: boolean;
    autoSync: boolean;
    syncedFrom: string | null;
    syncedThrough: string | null;
  } | null;
  /** The last day already over in California, which a current property is synced through. */
  expectedThrough: string;
  daysBehind: number | null;
  recentDays: RecentDays | null;
  activeSync: GscSync | null;
  lastCompletedAt: string | null;
  lastFailure: { at: string; error: string | null } | null;
  nextAutomaticSync: string | null;
  maxWaitMinutes: number;
  siteCheck: { state: "not_linked" | "not_set" | "inside" | "outside"; siteUrl: string | null; propertyUrl: string | null; propertyKind: PropertyKind | null };
}

export const GSC_HEALTH: Record<GscHealthState, { label: string; tone: Tone }> = {
  not_configured: { label: "Not connected", tone: "neutral" },
  not_connected: { label: "Not connected", tone: "neutral" },
  needs_reconnect: { label: "Needs reconnecting", tone: "critical" },
  grant_expired: { label: "Authorization expired", tone: "critical" },
  not_linked: { label: "No property linked", tone: "neutral" },
  property_unavailable: { label: "Property unavailable", tone: "caution" },
  syncing: { label: "Syncing", tone: "info" },
  waiting: { label: "Sync waiting", tone: "info" },
  failed: { label: "Last sync failed", tone: "critical" },
  not_synced: { label: "Not synced yet", tone: "neutral" },
  behind: { label: "Days not synced", tone: "caution" },
  no_newer_figures: { label: "No newer figures from Google", tone: "info" },
  current: { label: "Synced to the latest day", tone: "positive" },
};

/** "2 days (Dec 21 to Dec 22)": the days Google may still revise; null when there are none. */
export function recentDaysText(recent: RecentDays | null | undefined): string | null {
  if (!recent || recent.days < 1) return null;
  if (recent.days === 1) return `1 day (${formatDate(recent.first)})`;
  const span = Math.round((Date.parse(recent.last) - Date.parse(recent.first)) / 86_400_000) + 1;
  return span === recent.days
    ? `${recent.days} days (${formatDate(recent.first)} to ${formatDate(recent.last)})`
    : `${recent.days} days between ${formatDate(recent.first)} and ${formatDate(recent.last)}`;
}

/** Added to a Search Console period's figures when they include days Google may still revise; null when none are. */
export function revisableText(recent: RecentDays | null | undefined): string | null {
  const days = recentDaysText(recent);
  return days && `Includes ${days} that Google may still revise.`;
}

/** Below the topics: the days their keywords were seen in search, or why that is not known. */
export function measuredKeywordsText({ runId, measuredAvailable, measuredPeriod }: Pick<TopicTree, "runId" | "measuredAvailable" | "measuredPeriod">): string {
  if (measuredPeriod) {
    const seen = `“Seen in search” counts the keywords Google showed your website for from ${formatDate(measuredPeriod.start)} to ${formatDate(measuredPeriod.end)}, as Search Console measured it.`;
    return [seen, revisableText(measuredPeriod.recentDays)].filter(Boolean).join(" ");
  }
  const unknown = "Which topics Google shows you for is not known";
  if (!measuredAvailable) return `${unknown}: this project uses no Search Console property. That is not the same as none.`;
  if (runId === null) return `${unknown} yet. It is counted once your keywords are grouped.`;
  return `${unknown} yet: no day of Search Console has been read. That is not the same as none.`;
}

/** Why Search Console's figures have stopped following Google, to say above them; null while they do follow it. */
export function connectionProblem({ state, message }: Pick<GscHealth, "state" | "message">): string | null {
  const { label, tone } = GSC_HEALTH[state];
  return tone === "critical" || tone === "caution" ? `${label}. ${message}` : null;
}

/** The period behind the queries Discovery found in Search Console, a sentence for each property. */
export function measuredPeriods(candidates: Pick<Candidate, "provenance">[]): string[] {
  const periods = new Map<unknown, string>();
  for (const { provenance: p } of candidates) {
    if (p.source !== "gsc" || periods.has(p.siteUrl)) continue;
    const measured = `Impressions for ${p.siteUrl} are measured from ${formatDate(String(p.periodStart))} to ${formatDate(String(p.periodEnd))}.`;
    periods.set(p.siteUrl, [measured, revisableText(p.recentDays as RecentDays | null | undefined)].filter(Boolean).join(" "));
  }
  return [...periods.values()];
}

/** How a Search Console day read before Google called its figures final is marked. */
export const REVISABLE = "Google may still revise";

type TrendDay = Figures & { date: string; recent?: boolean | null };

/** Whether a read is about something just deleted, given its address: the thing itself, what is below it, or a list filtered by it. */
export const aboutDeleted = (read: string, deleted: string) => read.includes(deleted.slice(deleted.lastIndexOf("/") + 1));

/** The longest a trend is filled up to, some ten years of days: a longer one has a mistyped year in it. */
const LONGEST_TREND = 4000;

interface Trend {
  source: "gsc" | "import";
  trend: TrendDay[];
}

/** How many days apart a trend's dates are: every day for Search Console, and as the closest two in a file that gives, say, one a week. */
function trendStep({ source, trend }: Trend): number {
  const steps = trend.slice(1).map((d, i) => Math.round((Date.parse(d.date) - Date.parse(trend[i].date)) / 86_400_000));
  return source === "gsc" || steps.length === 0 ? 1 : Math.min(...steps);
}

/**
 * A trend with every date of its step in it: a day without figures, or a missing week of a file that gives
 * one date a week, is a gap in the chart, not a shorter axis. Dates that keep no step, such as the first of
 * each month, are left as they are.
 */
export function dailyTrend({ source, trend }: Trend): TrendDay[] {
  const step = trendStep({ source, trend });
  const byDate = new Map(trend.map((d) => [d.date, d]));
  const days: TrendDay[] = [];
  const last = trend.at(-1)?.date ?? "";
  for (let date = trend[0]?.date ?? "-"; date <= last && days.length <= LONGEST_TREND; date = shiftDay(date, step))
    days.push(byDate.get(date) ?? { date, clicks: null, impressions: null, ctr: null, position: null, recent: null });
  return days.filter((d) => byDate.has(d.date)).length === trend.length ? days : trend;
}

/** What the points of a trend are: a file may have figures for some dates only, which a line would hide. */
export const trendText = (shown: Trend) =>
  trendStep(shown) === 1
    ? "Every search together, day by day."
    : `Every search together, on the ${formatNumber(shown.trend.length)} dates your file has figures for. The days between them have none.`;

/**
 * The table behind a performance chart, a row a day. For Search Console, each day also says whether
 * Google may still revise it; a day the API says nothing about is "Not known", never "No".
 */
export function trendTable(data: Pick<Performance, "source" | "trend">): { columns: string[]; rows: string[][] } {
  const gsc = data.source === "gsc";
  const count = (value: number | null) => (value === null ? "Not available" : formatNumber(value));
  return {
    columns: ["Date", "Clicks", "Impressions", "CTR (calculated)", "Average position (calculated)", ...(gsc ? [REVISABLE] : [])],
    rows: (data.trend ?? []).map((d) => {
      const figures = [periodText(d.date, d.date), count(d.clicks), count(d.impressions), percent(d.ctr) ?? "Not available", d.position === null ? "Not available" : d.position.toFixed(1)];
      return gsc ? [...figures, d.recent === true ? "Yes" : d.recent === false ? "No" : "Not known"] : figures;
    }),
  };
}

/** When the next automatic sync is due, in words; null when none will run. */
export function nextSyncText(health: Pick<GscHealth, "nextAutomaticSync">, now: Date = new Date()): string | null {
  if (!health.nextAutomaticSync) return null;
  if (Date.parse(health.nextAutomaticSync) <= now.getTime()) return "Due now. The worker queues it within a minute while it is running.";
  return `${formatDateTime(health.nextAutomaticSync)}, once the next day is over in California.`;
}

/** Whether the project's website is inside its linked property, in words; null without a property. */
export function siteCheckText(check: GscHealth["siteCheck"]): string | null {
  const kind = check.propertyKind ? PROPERTY_KIND[check.propertyKind] : "property";
  if (check.state === "inside") return `${check.siteUrl} is inside the ${kind} ${check.propertyUrl}.`;
  if (check.state === "outside")
    return `${check.siteUrl} is not inside the ${kind} ${check.propertyUrl}, so the property's figures do not measure this website. Change the website or link another property.`;
  if (check.state === "not_set") return "The project has no website address, so it cannot be checked against the property.";
  return null;
}

export interface SearchSettings {
  isAdmin: boolean;
  imports: {
    maxBytes: number;
    maxRows: number;
    maxColumns: number;
    stagedHours: number;
    inlineMaxRows: number;
    xlsxMaxCells: number;
    formats: string[];
    fields: { field: string; accepts: string }[];
  };
  keywords: { perProject: number; perRequest: number };
  discovery: { maxCandidates: number; methods: string[] };
  intent: { ruleset: number; algorithm: string; languages: string[]; ambiguousBelow: number };
  clustering: { algorithm: string; maxKeywords: number; inlineMax: number; defaultThreshold: number; thresholdRange: [number, number]; runsKept: number };
  exports: { maxRows: number; kinds: string[] };
  searchConsole: { configured: boolean; scope: string };
}

export type ComparisonChange = "added" | "removed" | "increased" | "decreased" | "unchanged" | "changed" | "not_comparable";

export interface ComparedFile {
  id: string;
  fileName: string;
  declaredSource: string | null;
  /** Where its figures come from: what its rows or its import say, or null when neither does. */
  source: string | null;
  committedAt: string | null;
  periodStart: string | null;
  periodEnd: string | null;
  rowCount: number | null;
}

export interface ComparisonSummary {
  base: ComparedFile;
  target: ComparedFile;
  metrics: { metric: string; counts: Record<ComparisonChange, number> }[];
  keywords: { inBoth: number; onlyInBase: number; onlyInTarget: number };
  notComparable: { reason: string; count: number; explanation: string }[];
  limitations: string[];
  method: string;
}

/** What one file states for a keyword and metric. With several values, none of them is shown as the value. */
export interface ComparedValue {
  values: number;
  valueLow: number | null;
  valueHigh: number | null;
  valueText: string | null;
  unit: string | null;
  sourceLabel: string | null;
  observedOn: string | null;
  sourceRow: number | null;
}

export interface ComparisonRow {
  keywordId: string;
  keyword: string;
  country: string | null;
  language: string;
  metric: string;
  change: ComparisonChange;
  reason: "several_values" | "unit" | "source" | null;
  base: ComparedValue | null;
  target: ComparedValue | null;
  /** Calculated by ZoiQuest from two stated numbers; null when it cannot be. */
  difference: number | null;
  percentChange: number | null;
}

export const COMPARISON_CHANGE: Record<ComparisonChange, string> = {
  increased: "Increased",
  decreased: "Decreased",
  unchanged: "Unchanged",
  changed: "Changed, no direction",
  added: "Only in the compared file",
  removed: "Only in the base file",
  not_comparable: "Not comparable",
};

/** How many keywords changed in which way, in words: "6 increased · 2 unchanged". Ways none did are left out. */
export const changeCountsText = (counts: Record<ComparisonChange, number>) =>
  (Object.keys(COMPARISON_CHANGE) as ComparisonChange[])
    .filter((change) => counts[change] > 0)
    .map((change) => `${formatNumber(counts[change])} ${COMPARISON_CHANGE[change].toLowerCase()}`)
    .join(" · ");

export const COMPARISON_REASON: Record<string, string> = {
  several_values: "A file states several values",
  unit: "Different units",
  source: "Different sources",
};

const UNIT_TEXT: Record<string, string> = { "searches/month": "searches a month", "0-100": "from 0 to 100", "0-1": "from 0 to 1" };
/** What a figure counts, or the scale a score is on. */
export const unitText = (unit: string) => UNIT_TEXT[unit] ?? unit;

/** The unit both files use for a figure, to say once. Null where they differ, and for a price, which has its currency beside it. */
export function sharedUnit({ metric, base, target }: Pick<ComparisonRow, "metric" | "base" | "target">): string | null {
  const [unit, other = unit] = [base, target].flatMap((side) => (side ? [side.unit] : []));
  return unit && unit === other && metric !== "cpc" ? unitText(unit) : null;
}

/** A compared value as its file stated it, or why it is not shown. */
export function comparedText(metric: string, value: ComparedValue | null): string | null {
  if (!value) return null;
  if (value.values > 1) return `${value.values} values`;
  return metricText({ metric, valueLow: value.valueLow, valueHigh: value.valueHigh, valueText: value.valueText, unit: value.unit } as MetricValue);
}

// Comparing two periods of performance ------------------------------------------------------------

export type PeriodMetric = "clicks" | "impressions" | "ctr" | "position";
export type PeriodChange = "appeared" | "disappeared" | "increased" | "decreased" | "unchanged" | "not_comparable" | "small" | "unchecked";
export type PeriodDirection = "increased" | "decreased" | "unchanged" | "not_comparable";

/** A period's figures for one row or for the totals. A figure not stated on every row is null. */
export interface PeriodFigures extends Figures {
  rows: number;
  stated: { clicks: number; impressions: number; position: number };
}

/**
 * How a file's performance rows are cut: a query each, a query and one of its pages each, or a page on
 * some rows only. A search that showed two of a site's pages is one row of the first and two of the
 * second, so files cut differently are not compared.
 */
export type RowShape = "query" | "query_page" | "mixed";

export const ROW_SHAPE: Record<RowShape, string> = {
  query: "by search",
  query_page: "by search and page",
  mixed: "pages on some rows only",
};

/** A file's rows that cross a period's edge: they cannot be split, so the period leaves them out. */
export interface LeftOutRows {
  rows: number;
  clicks: number | null;
  impressions: number | null;
  start: string;
  end: string;
}

export interface ComparedPeriod {
  start: string;
  end: string;
  days: number;
  /** The first and last day of the rows read. */
  covered: { start: string; end: string } | null;
  /** The days of the period the rows read cover: for Search Console, the days with data. */
  daysWithData: number | null;
  /** Search Console days Google may still revise. */
  recentDays: number | null;
  file: { id: string; fileName: string; declaredSource: string | null; committedAt: string | null } | null;
  fileRange: { start: string; end: string } | null;
  rowShape: RowShape | null;
  leftOut: LeftOutRows | null;
  totals: PeriodFigures;
}

export interface PeriodComparison {
  source: "gsc" | "import";
  grouping: Grouping;
  available: boolean;
  reason?: string;
  message?: string;
  property: { id: string; siteUrl: string } | null;
  dataRange: { start: string; end: string } | null;
  base?: ComparedPeriod;
  target?: ComparedPeriod;
  minImpressions?: number;
  difference?: Record<PeriodMetric, number | null>;
  percentChange?: { clicks: number | null; impressions: number | null };
  counts?: {
    appeared: number;
    disappeared: number;
    inBoth: number;
    small: number;
    unchecked: number;
    byMetric: Record<PeriodMetric, Record<PeriodDirection, number>>;
  };
  totalsBasis?: string;
  threshold?: string;
  cautions?: string[];
  limitations?: string[];
  method?: string;
  /** A period's rows state no impressions, so the minimum cannot be checked against them. */
  noImpressions?: boolean;
  /** The segment the comparison is limited to (by query only). */
  segment?: Segment | null;
  imports: PerformanceFile[];
}

export interface PeriodRow {
  key: string;
  label: string;
  /** The project's keyword this query is, or null. */
  keywordId: string | null;
  change: PeriodChange;
  /** Null: the row is not in that period's data. Never zeros. */
  base: PeriodFigures | null;
  target: PeriodFigures | null;
  /** Calculated by ZoiQuest, only between two figures that both exist, for a row large enough to compare. */
  difference: Record<PeriodMetric, number | null>;
  percentChange: { clicks: number | null; impressions: number | null };
  notComparable: { base: string | null; target: string | null } | null;
}

export const PERIOD_METRIC: Record<PeriodMetric, string> = {
  clicks: "Clicks",
  impressions: "Impressions",
  ctr: "CTR",
  position: "Average position",
};

export const PERIOD_CHANGE: Record<PeriodChange, string> = {
  increased: "Increased",
  decreased: "Decreased",
  unchanged: "Unchanged",
  appeared: "New",
  disappeared: "Gone",
  not_comparable: "Not comparable",
  small: "Too few impressions",
  unchecked: "Impressions not stated",
};

const periodDay = new Intl.DateTimeFormat("en-US", { month: "short", day: "numeric", year: "numeric", timeZone: "UTC" });

/** A period in words, with its year, so periods a year apart never read the same. */
export function periodText(start: string, end: string) {
  const first = periodDay.format(new Date(`${start}T00:00:00Z`));
  return start === end ? first : `${first} to ${periodDay.format(new Date(`${end}T00:00:00Z`))}`;
}

// A date, or a date and time, on its own: not one inside a file name or an address.
const ISO_DATE = /(?<![\w/.-])\d{4}-\d{2}-\d{2}(T\d{2}:\d{2}(?::\d{2}(?:\.\d+)?)?(?:Z|[+-]\d{2}:\d{2}))?(?![\w/-]|\.\w)/g;
/** The dates in a sentence the API wrote, as the console writes them everywhere else. */
export const readableDates = (text: string) =>
  text.replace(ISO_DATE, (iso: string, time: string | undefined) => {
    if (Number.isNaN(Date.parse(iso))) return iso;
    return time ? formatDateTime(iso) : periodText(iso, iso);
  });

/** The API's notes on a table as the page lists them. A note may use Google's word for a search, which is then explained first. */
export const explainedNotes = (notes: string[]) => [
  ...(notes.some((note) => /\bquer(y|ies)\b/i.test(note)) ? ["A query is what someone typed into a search engine. The tables here call it a search."] : []),
  ...notes.map(readableDates),
];

/** An imported performance file as a comparison names it: its source, when that was stated, and how its rows are cut. */
export function importFileLabel(file: { fileName: string; declaredSource: string | null; rowShape: RowShape }) {
  return `${file.fileName}${file.declaredSource ? ` (${file.declaredSource})` : ""} · ${ROW_SHAPE[file.rowShape]}`;
}

/** The rows a period leaves out, with their figures: a figure not stated on every row is said so, never 0. */
export function leftOutText(left: LeftOutRows) {
  const one = left.rows === 1;
  const clicks = left.clicks === null ? "clicks not stated on every row" : `${formatNumber(left.clicks)} ${left.clicks === 1 ? "click" : "clicks"}`;
  const impressions =
    left.impressions === null ? "impressions not stated on every row" : `${formatNumber(left.impressions)} ${left.impressions === 1 ? "impression" : "impressions"}`;
  return `${formatNumber(left.rows)} ${one ? "row" : "rows"} covering ${periodText(left.start, left.end)} left out, as ${one ? "it crosses" : "they cross"} the period's edge: ${clicks}, ${impressions}`;
}

/** A period's figure as shown, or null when it is missing. */
export function periodFigure(metric: PeriodMetric, value: number | null | undefined): string | null {
  if (value === null || value === undefined) return null;
  if (metric === "ctr") return percent(value, 2);
  if (metric === "position") return value.toFixed(1);
  return formatNumber(value);
}

/** A calculated difference, signed. A CTR difference is in percentage points; a lower position is nearer the top. */
export function periodDifference(metric: PeriodMetric, value: number | null | undefined): string | null {
  if (value === null || value === undefined) return null;
  if (metric === "ctr") return formatChange(value, "points");
  if (metric === "position") {
    const size = Math.abs(value).toFixed(1);
    return Number(size) === 0 ? "0.0" : `${value > 0 ? "+" : "−"}${size}`;
  }
  return formatChange(value, "count");
}

const STATED_WORD = { clicks: "Clicks", impressions: "Impressions", position: "Position" } as const;

/** Why a period has no figure for a row: not in its data, not stated, or nothing to calculate it from. */
export function periodMissing(figures: PeriodFigures | null, metric: PeriodMetric, absent: string): string {
  if (!figures) return absent;
  const needs: (keyof PeriodFigures["stated"])[] = metric === "ctr" ? ["clicks", "impressions"] : metric === "position" ? ["position", "impressions"] : [metric];
  for (const figure of needs) {
    const stated = figures.stated[figure];
    if (stated === 0) return `${STATED_WORD[figure]} not stated`;
    if (stated < figures.rows) return `${STATED_WORD[figure]} stated on ${formatNumber(stated)} of ${formatNumber(figures.rows)} rows`;
  }
  return "No impressions to calculate it from";
}

const shiftDay = (iso: string, days: number) => {
  const day = new Date(`${iso}T00:00:00Z`);
  day.setUTCDate(day.getUTCDate() + days);
  return day.toISOString().slice(0, 10);
};

/** The first and last day of the two periods of a comparison, as its four date fields hold them. */
export interface ComparisonDates {
  baseStart: string;
  baseEnd: string;
  targetStart: string;
  targetEnd: string;
}

/** What the date fields show: the days the person typed, or else the ones the comparison chose by itself. */
export function periodFields(typed: ComparisonDates | null, used: { base?: { start: string; end: string }; target?: { start: string; end: string } } | undefined): ComparisonDates {
  return typed ?? { baseStart: used?.base?.start ?? "", baseEnd: used?.base?.end ?? "", targetStart: used?.target?.start ?? "", targetEnd: used?.target?.end ?? "" };
}

/** The last `days` days of a range and as many days just before them, or null when the range is shorter. */
export function periodPreset(range: { start: string; end: string }, days: number) {
  const targetStart = shiftDay(range.end, -(days - 1));
  const baseEnd = shiftDay(targetStart, -1);
  const baseStart = shiftDay(baseEnd, -(days - 1));
  if (baseStart < range.start) return null;
  return { baseStart, baseEnd, targetStart, targetEnd: range.end };
}

export interface HistoryOverview {
  areas: Record<string, number>;
  runs: Run[];
  imports: ImportRun[];
  keepsRuns: Record<string, number>;
}

export const HISTORY_AREA: Record<string, string> = {
  project: "Project",
  keywords: "Keywords",
  lists: "Lists",
  imports: "Imports",
  discovery: "Discovery",
  intent: "Intent",
  clustering: "Keyword groups",
  topics: "Topics",
  mapping: "Page mapping",
  opportunities: "Opportunities",
  exports: "Exports",
  segments: "Segments",
};

export const EXPORTS: { kind: string; label: string; about: string; formats: ("csv" | "xlsx")[] }[] = [
  { kind: "report", label: "Full research report", about: "One workbook with a sheet for each part below, and a sheet that explains where every figure comes from.", formats: ["xlsx"] },
  { kind: "keywords", label: "Keywords", about: "Every keyword with where it came from, its intent, group, pages, imported figures and Search Console figures.", formats: ["csv", "xlsx"] },
  { kind: "performance", label: "Search performance", about: "Clicks, impressions, CTR and position, from Search Console or one imported file.", formats: ["csv", "xlsx"] },
  { kind: "opportunities", label: "Opportunities", about: "Every opportunity with its evidence, source, period, calculation, limitations and status.", formats: ["csv", "xlsx"] },
  { kind: "intent", label: "Search intent", about: "Each keyword's intent, how it was set and the rules that matched.", formats: ["csv", "xlsx"] },
  { kind: "clusters", label: "Keyword groups", about: "The latest groups, their keywords and how similar each one is to the group's main keyword.", formats: ["csv", "xlsx"] },
  { kind: "topics", label: "Topics", about: "Topics and subtopics, their groups and how many of their keywords have a page.", formats: ["csv", "xlsx"] },
  { kind: "mappings", label: "Page mapping", about: "Which page is meant to rank for which keyword, with roles and notes. Addresses are as entered.", formats: ["csv", "xlsx"] },
];

/** Every kind of export, with the comparisons that are downloaded from their own pages. */
const EXPORT_NAME: Record<string, string> = {
  ...Object.fromEntries(EXPORTS.map((item) => [item.kind, item.label])),
  comparison: "Comparison of two files",
  performance_comparison: "Comparison of two periods",
};

// Words -------------------------------------------------------------------------------------------

export interface Movement {
  text: string;
  trend: "better" | "worse" | "same";
}

/**
 * How a figure moved since the period before, in words, or null when either period lacks it. More
 * clicks, impressions and CTR are better; a lower position number is, as 1 is the top.
 */
export function movement(metric: PeriodMetric, difference: number | null | undefined, percentChange?: number | null): Movement | null {
  if (difference === null || difference === undefined) return null;
  if (metric === "position") {
    const places = Math.abs(difference).toFixed(1);
    if (Number(places) === 0) return { text: "No change", trend: "same" };
    return difference < 0 ? { text: `${places} places higher`, trend: "better" } : { text: `${places} places lower`, trend: "worse" };
  }
  const text = formatChange(difference, metric === "ctr" ? "points" : "count");
  if (!/[1-9]/.test(text)) return { text: "No change", trend: "same" };
  const share = percentChange === null || percentChange === undefined ? "" : ` (${percentText(percentChange)})`;
  return { text: `${text}${share}`, trend: difference > 0 ? "better" : "worse" };
}
/** A change in percent, in the API's own unit: 33.33 is 33%. Small ones keep a decimal: 3.4%, but 60%. */
function percentText(percent: number): string {
  const size = Math.abs(percent);
  if (size < 0.05) return "under 0.1%";
  return `${percent < 0 ? "−" : "+"}${formatNumber(size < 9.95 ? Number(size.toFixed(1)) : Math.round(size))}%`;
}

/** A count with its word, for words that do not just take an s: "1 search", "3 searches". */
export const many = (count: number, one: string, more: string) => `${formatNumber(count)} ${count === 1 ? one : more}`;

/** Why sorting the keyword groups into topics gave none, by how many groups there were to sort. */
export function noTopicsText(groups: number): string {
  if (groups === 0) return "No group could be made from your keywords yet, and topics are made of groups. Add more keywords, or start a topic yourself.";
  const own = "You can add a topic yourself and put groups in it.";
  if (groups === 1) return `You have one keyword group, and a topic brings together at least two that share a subject. ${own}`;
  return `None of your ${formatNumber(groups)} keyword groups are alike enough to share a subject. ${own}`;
}

/** A next step in words, with the page to do it on; null for one this console does not know. */
export function nextStepWords(step: NextStep): { title: string; text: string; action: string; href: string } | null {
  const count = step.count ?? 0;
  switch (step.code) {
    case "reconnect_search_console":
      return { title: "Reconnect Search Console", text: "Google no longer lets ZoiQuest read your figures. Nothing new arrives until an admin reconnects.", action: "Reconnect", href: "/search/settings?tab=search-console" };
    case "finish_import":
      return { title: "Finish your import", text: `${step.fileName ?? "Your file"} is uploaded, but nothing from it is saved yet. Check it, then import it.`, action: "Continue", href: `/search/import?import=${step.importId ?? ""}` };
    case "add_keywords":
      return { title: "Add your first keywords", text: "Keywords are the words people type into a search engine. Everything here builds on them.", action: "Find keywords", href: "/search/discover" };
    case "add_performance":
      return { title: "See your clicks and rankings", text: "Import a performance file, or connect Google Search Console, to see how your website does in search.", action: "Add performance data", href: "/search/import?kind=performance" };
    case "review_opportunities":
      return { title: `Review ${many(count, "opportunity", "opportunities")}`, text: "Each one says what was found, why it matters and what to do about it.", action: "Review", href: "/search/opportunities" };
    case "classify_intent":
      return { title: `Find out what searchers want from ${many(count, "keyword", "keywords")}`, text: "Their search intent tells you which kind of page to make: a guide, a comparison or a product page.", action: "Classify", href: "/search/intent" };
    case "group_keywords":
      return { title: "Group similar keywords", text: "One good page can rank for a whole group. Grouping shows which keywords belong together.", action: "Group keywords", href: "/search/clusters" };
    case "regroup_keywords":
      return { title: `Group ${many(count, "new keyword", "new keywords")}`, text: "They were added after your keywords were last grouped.", action: "Update the groups", href: "/search/clusters" };
    case "find_opportunities":
      return { title: "Look for opportunities", text: "ZoiQuest checks your latest data for keywords without a page, pages that compete and searches close to page one.", action: "Find opportunities", href: "/search/opportunities" };
    case "map_pages":
      return { title: "Choose a page for your main keywords", text: "Note which page should rank for which keyword, so gaps and overlaps show up.", action: "Map a page", href: "/search/mapping" };
    default:
      return null;
  }
}

/** How much is behind an opportunity: the times it was shown, or the search volume a file states. Null when neither is known. */
export function opportunitySize({ impressions, evidence }: Pick<Opportunity, "impressions" | "evidence">): string | null {
  if (impressions) return `Shown ${many(impressions, "time", "times")}`;
  const volume = (evidence.importedSearchVolume as { value?: number } | undefined)?.value;
  return volume ? `Search volume ${formatNumber(volume)}` : null;
}

/**
 * The trend of one keyword for its page: how it moved, by the figure the overview judges by, or why
 * that cannot be said. A keyword too small to judge, or in one period only, is never shown as a gain or a loss.
 */
export function keywordTrend(change: KeywordChange | null): { value: string | null; trend: Movement["trend"] | null; text: string } {
  const none = (text: string) => ({ value: null, trend: null, text });
  if (!change) return none("Needs clicks or impressions from two periods.");
  if (change.message) return none(change.message);
  const metric = change.metric ?? "clicks";
  switch (change.change) {
    case null:
      return none("Neither period's figures include it.");
    case "appeared":
      return { value: "New", trend: null, text: "It is not in the figures of the period before." };
    case "disappeared":
      return { value: "Gone", trend: null, text: "It was in the figures of the period before, and is not in the latest ones." };
    case "small":
      return none(`Shown fewer than ${formatNumber(change.minImpressions)} times in both periods, which is too few to judge.`);
    case "unchecked":
      return none("How often it was shown is not stated, so a change cannot be judged.");
    case "not_comparable":
      return none(`Its ${metric} are not stated in both periods.`);
    default: {
      const moved = movement(metric, change.difference?.[metric], change.percentChange?.[metric]);
      return moved ? { value: moved.text, trend: moved.trend, text: `${metric}, against the period before` } : none("Not known.");
    }
  }
}

/** Where an imported figure comes from, and what date it is for. */
export function metricSource(value: Pick<MetricValue, "sourceLabel" | "fileName" | "observedOn" | "collectedAt">): string {
  const from = [value.sourceLabel, value.fileName].filter(Boolean).join(", ") || "An imported file";
  const imported = value.collectedAt.slice(0, 10);
  return value.observedOn ? `${from}, for ${periodText(value.observedOn, value.observedOn)}` : `${from}, no date stated (imported ${periodText(imported, imported)})`;
}

/** The figures an opportunity rests on, with their names. What is not known is left out, never given as 0. */
export function evidenceFacts(evidence: Record<string, unknown>): { label: string; value: string }[] {
  const facts: { label: string; value: string }[] = [];
  const add = (label: string, value: string | null | undefined) => {
    if (value) facts.push({ label, value });
  };
  const measured = evidence.searchConsole as Partial<Figures> | undefined;
  const shown = measured ? measured.impressions : (evidence.impressions as number | null | undefined);
  if (typeof shown === "number") add("Shown in search", many(shown, "time", "times"));
  if (measured) {
    if (typeof measured.clicks === "number") add("Clicks", formatNumber(measured.clicks));
    add("CTR", percent(measured.ctr));
    if (typeof measured.position === "number") add("Average position", measured.position.toFixed(1));
  }
  if (typeof evidence.bandMedianCtr === "number")
    add("CTR to expect here", `${percent(evidence.bandMedianCtr)}, the middle value of your ${formatNumber(Number(evidence.bandQueries))} searches at positions ${String(evidence.band)}`);
  const volume = evidence.importedSearchVolume as { value: number; statedBy: string | null; observedOn: string | null } | undefined;
  if (volume) add("Search volume", `${formatNumber(volume.value)}, stated by ${volume.statedBy ?? "an imported file"}${volume.observedOn ? ` for ${periodText(volume.observedOn, volume.observedOn)}` : ""}`);
  if (typeof evidence.size === "number") add("Keywords in the group", formatNumber(evidence.size));
  if (Array.isArray(evidence.keywords)) add("Such as", evidence.keywords.map(String).join(", "));
  if (typeof evidence.keywords === "number") add("Keywords in the topic", formatNumber(evidence.keywords));
  if (typeof evidence.mapped === "number") add("With a page", `${formatNumber(evidence.mapped)} (${percent(evidence.share as number, 0)})`);
  if (typeof evidence.measuredKeywords === "number") add("Seen by Search Console", evidence.measuredKeywords === 0 ? "None of them" : formatNumber(evidence.measuredKeywords));
  if (typeof evidence.measuredImpressions === "number") add("Shown in search", many(evidence.measuredImpressions, "time", "times"));
  return facts;
}

/** The rule that found an opportunity, as a sentence with its thresholds; null for a rule this console does not know. */
export function ruleWords(calculation: Record<string, unknown>): string | null {
  const n = (key: string) => formatNumber(Number(calculation[key]));
  const share = (key: string) => percent(Number(calculation[key]), 0);
  switch (calculation.rule) {
    case "unmapped_keyword":
      return `Lists keywords without a page that were shown at least ${n("minImpressions")} times in the period, or that a file gives a search volume of at least ${n("minImportedVolume")}.`;
    case "duplicate_mapping":
      return `Lists keywords mapped to ${n("minPages")} or more of your pages.`;
    case "unmapped_cluster":
      return `Lists groups of at least ${n("minSize")} keywords, none of which is mapped to a page.`;
    case "thin_topic":
      return `Lists topics of at least ${n("minKeywords")} keywords when less than ${share("mappedShareBelow")} of them are mapped to a page.`;
    case "topic_no_visibility":
      return `Lists topics of at least ${n("minKeywords")} keywords when Search Console lists none of them for the period.`;
    case "multiple_pages":
      return `Lists searches shown at least ${n("minImpressions")} times for which two or more pages each had at least ${share("minShare")} of the impressions.`;
    case "low_ctr":
      return `Lists searches shown at least ${n("minImpressions")} times whose CTR is less than ${share("ratio")} of the middle CTR of your own searches at similar positions. At least ${n("minBandQueries")} such searches are needed to compare with.`;
    case "page_two":
      return `Lists searches shown at least ${n("minImpressions")} times with an average position between ${n("positionFrom")} and ${n("positionTo")}.`;
    case "missing_query":
      return `Lists searches shown at least ${n("minImpressions")} times that are not among your keywords.`;
    default:
      return null;
  }
}

/** Where the summary's figures come from. */
export function summarySource(summary: Pick<Extract<PerformanceSummary, { available: true }>, "source" | "property" | "import">): string {
  if (summary.source === "gsc") return `Google Search Console, ${summary.property?.siteUrl ?? "no property"}`;
  const file = summary.import;
  return `Imported file ${file?.fileName ?? ""}${file?.declaredSource ? `, from ${file.declaredSource}` : ""}`;
}

/** Which days a summary's figures are for, what they are compared with and where they come from. */
export function summaryLine(summary: Extract<PerformanceSummary, { available: true }>): string {
  const { period, previousPeriod, comparison } = summary;
  const before = previousPeriod ? `, compared with ${periodText(previousPeriod.start, previousPeriod.end)}` : "";
  return [
    `${periodText(period.start, period.end)}${before}.`,
    `Source: ${summarySource(summary)}.`,
    revisableText(summary.recentDays),
    comparison.available ? null : comparison.message,
  ]
    .filter(Boolean)
    .join(" ");
}

/** The lengths of period a performance page offers, and the one it shows: none for dates a person chose. */
export function periodChoices({
  source,
  period,
  dataRange,
  presets,
}: Pick<Extract<PerformanceSummary, { available: true }>, "source" | "period" | "dataRange" | "presets">): { options: { value: string; label: string }[]; active: string | null } {
  const last = period.end === dataRange.end;
  const whole = last && period.start === dataRange.start;
  const options = presets.map((days) => ({ value: String(days), label: many(days, "day", "days") }));
  const all = Math.round((Date.parse(dataRange.end) - Date.parse(dataRange.start)) / 86_400_000) + 1;
  if (source === "import" && presets.length > 0 && !presets.includes(all)) options.push({ value: "all", label: "Whole file" });
  const active = last && presets.includes(period.days) ? String(period.days) : whole && options.length > 0 ? "all" : null;
  return { options, active: options.some((option) => option.value === active) ? active : null };
}

/** What a row of a performance table is: one of them, and more of them. */
export const PERFORMANCE_ROW: Record<Grouping, [one: string, more: string]> = {
  query: ["search", "searches"],
  page: ["page", "pages"],
  country: ["country", "countries"],
  device: ["device", "devices"],
};

/** A performance row's name as people know it: Search Console writes countries and devices as codes. */
export function performanceName(grouping: Grouping, key: string): string {
  if (grouping === "device") return key.charAt(0).toUpperCase() + key.slice(1).toLowerCase();
  if (grouping === "country") return key.toLowerCase() === "zzz" ? "Unknown country" : (countryName(key) ?? key);
  return key;
}

/** How many rows a comparison leaves unjudged, and why; null when it judges them all. */
export function notJudgedText({ small, unchecked }: { small: number; unchecked: number }, minimum: number, grouping: Grouping): string | null {
  const [one, more] = PERFORMANCE_ROW[grouping];
  return (
    [
      small > 0 && `${many(small, `${one} was`, `${more} were`)} shown fewer than ${formatNumber(minimum)} times in both periods, too little to judge.`,
      unchecked > 0 && `${many(unchecked, `${one} has`, `${more} have`)} no impressions stated, so ${unchecked === 1 ? "it is" : "they are"} not judged.`,
    ]
      .filter(Boolean)
      .join(" ") || null
  );
}

/** How alike two keywords' words are, from a similarity of 0 to 1. */
export function similarityWords(similarity: number | null | undefined): string {
  if (similarity === null || similarity === undefined) return "Not measured";
  return similarity >= 0.7 ? "Very similar" : similarity >= 0.45 ? "Similar" : "Loosely related";
}

const KEYWORD_FIGURES = ["search_volume", "keyword_difficulty", "cpc", "competition"];
const PERFORMANCE_FIGURES = ["clicks", "impressions", "ctr", "position"];
export type ImportKind = "keywords" | "performance";

/** The two kinds of file an import takes, each with an example. The example's columns are the template's. */
export const IMPORT_KINDS: Record<ImportKind, { label: string; text: string; from: string; figures: string[]; example: { columns: string[]; rows: string[][] } }> = {
  keywords: {
    label: "Keywords",
    text: "A list of keywords, with search volume, difficulty, CPC and competition if you have them.",
    from: "For example an export from Google Ads Keyword Planner, Ahrefs, Semrush or your own spreadsheet.",
    figures: KEYWORD_FIGURES,
    example: {
      columns: ["keyword", "search_volume", "keyword_difficulty", "cpc", "competition"],
      rows: [
        ["trail running shoes", "12000", "48", "1.20 USD", "High"],
        ["how to clean trail shoes", "900", "15", "", "Low"],
      ],
    },
  },
  performance: {
    label: "Search performance",
    text: "How your website did for each search: clicks, impressions, CTR and average position.",
    from: "For example the Queries export of Google Search Console's performance report.",
    figures: PERFORMANCE_FIGURES,
    example: {
      columns: ["keyword", "date", "clicks", "impressions", "ctr", "position"],
      rows: [
        ["trail running shoes", "2026-11-30", "40", "1200", "3.3%", "8.4"],
        ["how to clean trail shoes", "2026-11-30", "12", "310", "3.9%", "5.1"],
      ],
    },
  },
};

/** Which kind of file a column mapping is of: both when it has figures of each, null without a keyword. */
export function importKind(mapping: Record<string, number>): ImportKind | "both" | null {
  if (!("keyword" in mapping)) return null;
  const performance = PERFORMANCE_FIGURES.some((figure) => figure in mapping);
  if (!performance) return "keywords";
  return KEYWORD_FIGURES.some((figure) => figure in mapping) ? "both" : "performance";
}

/** Recorded actions whose own words would not say what happened, in the console's words. */
const ACTION_WORDS: Record<string, string> = {
  "cluster.created": "Keyword group created",
  "cluster.deleted": "Keyword group dissolved",
  "cluster.members_changed": "Keywords moved between groups",
  "cluster.merged": "Keyword groups merged",
  "cluster.updated": "Keyword group changed",
  "clustering.completed": "Keywords grouped",
  "clustering.failed": "Grouping keywords failed",
  "clustering.requested": "Grouping keywords started",
  "clustering.stopped": "Grouping keywords stopped; the groups are as they were",
  "discovery.run": "Keywords discovered",
  "export.created": "File exported",
  "gsc.sync_stopped": "Search Console sync stopped; the days already read are kept",
  "import.cancelled": "File discarded",
  "import.committed": "File imported",
  "import.queued": "Import started in the background",
  "import.refused": "File refused",
  "import.staged": "File uploaded, waiting to be checked",
  "import.stopped": "Import stopped; nothing from the file was saved",
  "intent.classified": "Search intent classified",
  "intent.corrected": "Search intent set by hand",
  "intent.correction_removed": "Search intent set back to the rules",
  "mapping.added": "Keywords mapped to a page",
  "mapping.changed": "Page mapping changed",
  "mapping.removed": "Page mapping removed",
  "opportunities.run": "Looked for opportunities",
  "opportunity.status_changed": "Opportunity's status changed",
  "topic.clusters_assigned": "Keyword groups moved to a topic",
};

/** An audit action such as "search.keywords.added", in words. */
export function actionWords(action: string) {
  const known = ACTION_WORDS[action.replace(/^search\./, "")];
  if (known) return known;
  const plain = action.replace(/^search\./, "").replace(/^gsc\./, "Search Console ");
  const text = plain.replace(/[._]/g, " ").trim();
  return text.charAt(0).toUpperCase() + text.slice(1);
}

/** The project's settings as its page names them, for the events that say which of them changed. */
const PROJECT_SETTING: Record<string, string> = {
  name: "name",
  language: "language",
  country: "main country",
  site_url: "website",
  category: "category",
  brand_terms: "brand names",
  gsc_property: "Search Console property",
  gsc_property_id: "Search Console property",
};

/** What a recorded event changed, with the names and counts it holds. Without them, only what kind of event it is. */
export function activityText({ action, detail }: Pick<Activity, "action" | "detail">): string {
  const d = detail ?? {};
  const kind = action.replace(/^search\./, "");
  const n = (key: string) => (typeof d[key] === "number" ? (d[key] as number) : null);
  const s = (key: string) => (typeof d[key] === "string" && d[key] ? (d[key] as string) : null);
  const name = s("name");
  const count = (value: number | null, one: string, more = `${one}s`) => (value === null ? null : many(value, one, more));
  const list = (parts: (string | null | false)[]) => parts.filter(Boolean).join(", ");
  const renamed = (what: string) => {
    const change = d.name as { from?: string; to?: string } | undefined;
    return change && typeof change === "object" && change.to ? `${what} “${change.from}” renamed to “${change.to}”` : null;
  };
  const words = (): string | null | false => {
    switch (kind) {
      case "project.created":
        return name && `Project “${name}” created`;
      case "project.updated":
        return Array.isArray(d.changed) && `Project settings changed: ${[...new Set(d.changed.map((field) => PROJECT_SETTING[String(field)] ?? String(field)))].join(", ")}`;
      case "keywords.added": {
        const added = n("added");
        if (added === null) return null;
        const from = s("origin") === "discovery" ? " from your keyword ideas" : s("origin") === "gsc" ? " from Search Console" : "";
        const [existing, invalid] = [n("existing") ?? 0, n("invalid") ?? 0];
        return list([
          added === 0 ? "No keyword added" : `${many(added, "keyword", "keywords")} added${from}`,
          existing > 0 && many(existing, "was already there", "were already there"),
          invalid > 0 && `${formatNumber(invalid)} could not be used`,
        ]);
      }
      case "keywords.bulk.delete":
        return n("changed") !== null && `${count(n("changed"), "keyword")} deleted`;
      case "keywords.bulk.add_to_list":
        return n("changed") !== null && `${count(n("changed"), "keyword")} added to a list`;
      case "keywords.bulk.remove_from_list":
        return n("changed") !== null && `${count(n("changed"), "keyword")} taken off a list`;
      case "keywords.bulk.set_intent":
        return n("changed") !== null && `Search intent of ${count(n("changed"), "keyword")} set to ${intentLabel(s("intent"))}`;
      case "keywords.bulk.clear_manual_intent":
        return n("changed") !== null && `Search intent of ${count(n("changed"), "keyword")} set back to the rules`;
      case "keywords.bulk.classify_intent":
        return n("changed") !== null && `Search intent of ${count(n("changed"), "keyword")} classified`;
      case "keyword.deleted":
        return s("text") && `Keyword “${s("text")}” deleted`;
      case "list.created":
        return name && `List “${name}” created`;
      case "list.updated":
        return name && (s("previousName") ? `List “${s("previousName")}” renamed to “${name}”` : `List “${name}” changed`);
      case "list.deleted":
        return name && `List “${name}” deleted; its keywords were kept`;
      case "import.staged":
        return s("fileName") && `${s("fileName")} uploaded${n("rows") === null ? "" : ` with ${count(n("rows"), "row")}`}, waiting to be checked`;
      case "import.queued":
        return s("fileName") && `Import of ${s("fileName")} started in the background`;
      case "import.committed":
        return (
          s("fileName") &&
          n("validRows") !== null &&
          `${s("fileName")} imported: ${list([`${count(n("validRows"), "row")} saved`, count(n("addedKeywords"), "new keyword"), (n("invalidRows") ?? 0) > 0 && `${count(n("invalidRows"), "row")} left out`])}`
        );
      case "import.cancelled":
        return s("fileName") && `${s("fileName")} discarded; nothing from it was saved`;
      case "import.refused":
        return s("fileName") && `${s("fileName")} refused${s("reason") ? `: ${s("reason")}` : ""}`;
      case "import.failed":
        return s("error") && `Import failed: ${s("error")}`;
      case "discovery.run":
        return n("candidates") !== null && `${count(n("candidates"), "keyword idea")} found from ${count(n("seeds"), "starting keyword") ?? "your keywords"}`;
      case "intent.classified":
        return n("classified") !== null && (n("classified") === 0 ? "Search intent checked, with nothing new to classify" : `Search intent found for ${count(n("classified"), "keyword")}`);
      case "intent.corrected":
        return s("to") && `Search intent changed by hand from ${intentLabel(s("from"))} to ${intentLabel(s("to"))}`;
      case "intent.correction_removed":
        return "to" in d && `Search intent set back to the rules: ${intentLabel(s("to"))}`;
      case "clustering.requested":
        return n("keywords") !== null && `Grouping ${count(n("keywords"), "keyword")} started`;
      case "clustering.completed":
        return n("clustered") !== null && `${formatNumber(n("clustered")!)} of ${count(n("keywords"), "keyword")} sorted into ${count(n("clusters"), "group")}`;
      case "clustering.failed":
        return s("error") && `Grouping keywords failed: ${s("error")}`;
      case "cluster.created":
        return name && `Keyword group “${name}” made with ${count(n("keywords"), "keyword") ?? "your keywords"}`;
      case "cluster.updated":
        return renamed("Keyword group") ?? ("topic" in d ? "Keyword group moved to another topic" : null);
      case "cluster.members_changed": {
        const [added, removed] = [n("added") ?? 0, n("removed") ?? 0];
        if (added > 0) return `${many(added, "keyword", "keywords")} added to a keyword group${removed > 0 ? ` and ${formatNumber(removed)} taken out` : ""}`;
        return removed > 0 && `${many(removed, "keyword", "keywords")} taken out of a keyword group`;
      }
      case "cluster.merged":
        return s("merged") && `Keyword group “${s("merged")}” merged into another`;
      case "cluster.deleted":
        return name && `Keyword group “${name}” dissolved; its keywords were kept`;
      case "topic.created":
        return name && `Topic “${name}” added`;
      case "topic.updated":
        return renamed("Topic") ?? (d.archived === true ? "Topic archived" : d.archived === false ? "Topic brought back" : "parent" in d ? "Topic moved" : null);
      case "topic.clusters_assigned":
        return n("clusters") !== null && `${count(n("clusters"), "keyword group")} moved to a topic`;
      case "mapping.added": {
        const [added, changed] = [n("added") ?? 0, n("changed") ?? 0];
        if (!s("url") || added + changed === 0) return null;
        return added > 0 ? `${many(added, "keyword", "keywords")} mapped to ${s("url")}` : `Page mapping changed for ${many(changed, "keyword", "keywords")} of ${s("url")}`;
      }
      case "mapping.changed":
        return s("url") && `A keyword of ${s("url")} is now ${s("role") === "primary" ? "its main keyword" : "a supporting keyword"}`;
      case "mapping.removed":
        return s("url") && `A keyword taken off ${s("url")}`;
      case "opportunities.run": {
        if (n("new") === null) return null;
        const found = list([n("new")! > 0 && `${formatNumber(n("new")!)} new`, (n("reopened") ?? 0) > 0 && `${formatNumber(n("reopened")!)} found again`, (n("resolved") ?? 0) > 0 && `${formatNumber(n("resolved")!)} no longer found`]);
        return `Looked for opportunities: ${found || "nothing new"}`;
      }
      case "opportunity.status_changed": {
        const [from, to] = [OPPORTUNITY_STATUS[s("from") ?? ""], OPPORTUNITY_STATUS[s("to") ?? ""]];
        return from && to && `Opportunity moved from “${from}” to “${to}”${s("reason") ? `: ${s("reason")}` : ""}`;
      }
      case "export.created":
        return s("kind") && `${EXPORT_NAME[s("kind")!] ?? "A file"} exported${s("format") ? ` as ${s("format")!.toUpperCase()}` : ""}${n("rows") === null ? "" : `, ${count(n("rows"), "row")}`}`;
      case "segment.created":
        return name && `Segment “${name}” added`;
      case "segment.updated":
        return name && (s("previousName") ? `Segment “${s("previousName")}” renamed to “${name}”` : `Segment “${name}” changed`);
      case "segment.deleted":
        return name && `Segment “${name}” deleted`;
      default:
        return null;
    }
  };
  return words() || actionWords(action);
}

/** The tasks ZoiQuest runs for a project, by the name of what they do. */
export const RUN_KIND: Record<string, string> = {
  discovery: "Keyword ideas",
  intent: "Search intent",
  clustering: "Keyword groups",
  opportunities: "Opportunities",
  import: "Import of a large file",
  gsc_sync: "Search Console figures",
};

/** What a task came to. One that is waiting, running, failed or cancelled has no result, which is said. */
export function runText({ kind, status, summary, params }: Pick<Run, "kind" | "status" | "summary" | "params">): string {
  if (status === "queued" || status === "running") return "Not finished yet";
  const n = (key: string) => (typeof summary?.[key] === "number" ? (summary[key] as number) : null);
  const none = "No result";
  if (status !== "completed") return none;
  switch (kind) {
    case "discovery": {
      if (n("kept") === null) return none;
      const seeds = Array.isArray(params.seeds) ? params.seeds.map((seed) => `“${String(seed)}”`) : [];
      const from = seeds.length > 3 ? `${seeds.slice(0, 2).join(", ")} and ${formatNumber(seeds.length - 2)} more` : seeds.join(", ");
      return `${many(n("kept")!, "keyword idea", "keyword ideas")}${from ? ` from ${from}` : ""}`;
    }
    case "clustering":
      return n("clusters") === null ? none : `${formatNumber(n("clustered") ?? 0)} of ${many(n("keywords") ?? 0, "keyword", "keywords")} sorted into ${many(n("clusters")!, "group", "groups")}`;
    case "intent": {
      if (n("classified") === null) return none;
      const kept = (n("manual") ?? 0) > 0 ? `, ${formatNumber(n("manual")!)} set by hand kept` : "";
      return n("classified") === 0 ? "Nothing new to classify" : `${many(n("classified")!, "keyword", "keywords")} classified${kept}`;
    }
    case "opportunities": {
      if (n("new") === null) return none;
      const parts = [
        [n("new"), "new"],
        [n("reopened"), "found again"],
        [n("resolved"), "no longer found"],
      ] as const;
      return parts.filter(([count]) => (count ?? 0) > 0).map(([count, word]) => `${formatNumber(count!)} ${word}`).join(", ") || "Nothing new";
    }
    case "import":
      return n("validRows") === null ? none : `${many(n("validRows")!, "row", "rows")} saved, ${many(n("addedKeywords") ?? 0, "new keyword", "new keywords")}`;
    default:
      return n("rows") === null ? none : `${many(n("rows")!, "row", "rows")} read`;
  }
}

export function intentLabel(intent: string | null | undefined) {
  return intent ? (INTENT_LABEL[intent] ?? intent) : INTENT_LABEL.unclassified;
}

/** A metric as the file stated it: a range keeps both ends, a stated text keeps its words, money has its two decimals. */
export function metricText(value: MetricValue | undefined): string | null {
  if (!value) return null;
  if (value.valueText && (value.valueLow === null || value.valueHigh !== value.valueLow)) return value.valueText;
  if (value.valueLow === null) return value.valueText;
  const number = (n: number) => n.toLocaleString("en-US", { minimumFractionDigits: value.metric === "cpc" ? 2 : 0, maximumFractionDigits: 2 });
  const shown = value.valueHigh !== null && value.valueHigh !== value.valueLow ? `${number(value.valueLow)}–${number(value.valueHigh)}` : number(value.valueLow);
  return value.unit && value.metric === "cpc" ? `${shown} ${value.unit}` : shown;
}

export const percent = (ratio: number | null | undefined, digits = 1) =>
  ratio === null || ratio === undefined ? null : `${(ratio * 100).toFixed(digits)}%`;

// Requests the JSON proxy cannot carry -----------------------------------------------------------

export const UPLOAD_PATH = "/api/search/upload";

/**
 * Sends a spreadsheet to the console's upload route as raw bytes. The route checks where the request
 * comes from, caps the size and passes the bytes to the API, which reads and checks the file.
 */
export async function uploadImport(organizationId: string, projectId: string, file: File): Promise<ImportRun> {
  const response = await fetch(`${UPLOAD_PATH}?org=${encodeURIComponent(organizationId)}&project=${encodeURIComponent(projectId)}`, {
    method: "POST",
    headers: { "Content-Type": "application/octet-stream", "X-ZoiQuest-File-Name": encodeURIComponent(file.name) },
    body: file,
    cache: "no-store",
  });
  const data = await response.json().catch(() => null);
  if (!response.ok) {
    const error = (data as { error?: Refusal } | null)?.error;
    throw new ApiError(refusalText(error) ?? "The file could not be sent.", response.status, error?.code ?? "unexpected", error?.requestId ?? null);
  }
  return data as ImportRun;
}

/**
 * Fetches an export or template through the console's download route, which waits longer than the
 * JSON proxy for a large file, and saves it under the given name.
 */
export async function download(path: string, fileName: string) {
  const response = await fetch(`/api/search/download/v1${path}`, { cache: "no-store" });
  if (!response.ok) {
    const data = await response.json().catch(() => null);
    const error = (data as { error?: Refusal } | null)?.error;
    throw new ApiError(refusalText(error) ?? "The file could not be made.", response.status, error?.code ?? "unexpected", error?.requestId ?? response.headers.get("X-Request-ID"));
  }
  const blob = await response.blob();
  const url = URL.createObjectURL(blob);
  const link = document.createElement("a");
  link.href = url;
  link.download = fileName;
  document.body.append(link);
  link.click();
  link.remove();
  setTimeout(() => URL.revokeObjectURL(url), 10_000);
}

/** A file name for a download: the project's name in plain characters, the kind and today's date. */
export function exportName(project: Pick<Project, "name">, kind: string, format: string) {
  // NFKD splits a letter from its accent; the accents are dropped, so "Ü" becomes "U", not "U-".
  const slug = project.name.normalize("NFKD").replace(/[\u0300-\u036f]/g, "").replace(/[^A-Za-z0-9]+/g, "-").replace(/^-|-$/g, "").toLowerCase().slice(0, 50) || "project";
  return `zoiquest-${slug}-${kind}-${new Date().toISOString().slice(0, 10)}.${format}`;
}
