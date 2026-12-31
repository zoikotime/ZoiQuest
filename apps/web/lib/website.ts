/**
 * Website Intelligence: the shapes the ZoiQuest API returns, and the words the console shows for its
 * codes. Every figure comes from the API; a value the API leaves null is shown as missing, never 0.
 */
import { formatCount, formatNumber } from "@/lib/format";
import type { Waiting } from "@/lib/waiting";

export type Mode = "owned" | "public";
export type Severity = "critical" | "high" | "medium" | "low";
export const SEVERITIES: Severity[] = ["critical", "high", "medium", "low"];

export interface Coverage {
  state: string | null;
  reason: string | null;
  basis: string | null;
  recorded?: { state: string | null; reason: string | null } | null;
  reviewedAt?: string | null;
}

export interface Site {
  id: string;
  mode: Mode;
  publicPurpose: string | null;
  origin: string;
  host: string;
  status: string;
  dataClass: string;
  proofMethod: string | null;
  verifiedAt: string | null;
  proofExpiresAt: string | null;
  sourceGrantId: string | null;
  createdAt: string;
}

export interface Challenge {
  token: string;
  expiresAt: string;
  wellKnownUrl: string;
  metaTag: string;
}

/**
 * Results of a running crawl so far: computed again from the pages stored, a few seconds apart, and
 * replaced by the final results when the crawl ends. Null once the final results exist.
 */
export interface Live {
  /** Goes up by one with each update. */
  sequence: number;
  /** The moment of the stored state the update was computed from. */
  asOf: string;
  pagesIncluded: number;
  addressesKnown: number;
  durationMs: number;
}

export interface Crawl {
  id: string;
  siteId: string;
  mode: Mode;
  status: string;
  pauseReason: string | null;
  endReason: string | null;
  message: string | null;
  limits: { maxPages: number; maxDepth: number; delayMs: number; pageTimeoutSeconds: number; maxPageBytes: number };
  robotsStatus: string;
  robotsHttpStatus: number | null;
  coverage: Coverage;
  progress: Record<string, unknown> & {
    discovered?: number;
    queued?: number;
    completed?: number;
    skipped?: number;
    failed?: number;
    pagesAnalysed?: number;
    pagesStored?: number;
    httpErrors?: number;
    redirects?: number;
  };
  activeSeconds: number;
  createdAt: string;
  startedAt: string | null;
  finishedAt: string | null;
  cancelRequestedAt: string | null;
  pinnedAt: string | null;
  pagesRemovedAt: string | null;
  /** crawling, or verifying external links and images after the pages; null when not running. */
  phase?: string | null;
  renderMode?: string | null;
  /** What JavaScript rendering did (null when the crawl recorded none). */
  rendering?: Record<string, unknown> | null;
  /** What the external link and image checks found (null when none ran). */
  verification?: Record<string, unknown> | null;
  /** The preliminary results' latest update while the crawl runs; null when there are none. */
  live?: Live | null;
  /** Why the crawl does not go on at the moment; null while it does, and once its final results are there. */
  waiting?: Waiting | null;
}

export interface ScoreBrief {
  state: "provisional" | "withheld";
  value: number | null;
  withheldReason: string | null;
  method: string;
}

export type SeverityCounts = Record<string, { errors: number; warnings: number }>;

export interface SiteOverview {
  site: Site;
  latestCrawl: {
    id: string;
    status: string;
    mode: Mode;
    createdAt: string;
    finishedAt: string | null;
    endReason: string | null;
    coverage: Coverage;
    pagesCompleted: number | null;
    pagesFailed: number | null;
  } | null;
  latestChecked: {
    crawlId: string;
    runId: number;
    finishedAt: string;
    rulesetVersion: string;
    outdated: boolean;
    findings: SeverityCounts;
    findingsTotal: number;
    rules: Record<string, number>;
    score: ScoreBrief;
  } | null;
}

/** When a site was last analysed, or added if it never was. */
const lastSeen = ({ site, latestCrawl }: SiteOverview) => Date.parse(latestCrawl ? (latestCrawl.finishedAt ?? latestCrawl.createdAt) : site.createdAt);

/** The sites added or analysed last, first. */
export const latestFirst = (sites: SiteOverview[]) => [...sites].sort((a, b) => lastSeen(b) - lastSeen(a));

export interface Availability {
  enabled: boolean;
  /** development_public_sites: a development setting allows real public sites on this machine only. */
  scope: "public_sites" | "development_public_sites" | "local_test_sites_only" | "none";
  /** legal_review_pending while it is switched off, not_ready while switched on without its prerequisites. */
  reason: string | null;
  /** The prerequisites still missing when the reason is not_ready. */
  missing?: string[];
}

export interface WebsiteOverview {
  totals: { owned: number; ownedAuthorized: number; public: number; crawlsActive: number; critical: number; high: number };
  sites: SiteOverview[];
  recent: {
    crawlId: string;
    siteId: string;
    origin: string;
    mode: Mode;
    status: string;
    createdAt: string;
    startedAt: string | null;
    finishedAt: string | null;
  }[];
  publicAnalysis: Availability;
}

export interface PublicAvailability extends Availability {
  missing: string[];
  firstCrawlMaxPages: number;
  maxPages: number;
  minDelayMs: number;
  purposes: string[];
  /** What the crawler sends as its user agent. */
  userAgent: string;
  crawlerInfoUrl: string | null;
  crawlerContact: string | null;
  policyVersion: string | null;
  /** Whether full copies of public pages can be downloaded. */
  contentDownloads: boolean;
  /** Limits over the last 24 hours: per organization, and per analysed site across all organizations. */
  quotas: { maxActiveCrawls: number; maxNewSitesPerDay: number; maxPagesPerDay: number; maxCrawlsPerSitePerDay: number };
  /** The organization's own use of those limits. */
  usage: { activeCrawls: number; sitesAdded: number; pagesRequested: number };
}

export interface RuleResult {
  ruleId: string;
  /** Null, with the group, for a check no longer in the rule set. */
  title: string | null;
  group: string | null;
  severity: Severity;
  siteWide: boolean;
  state: string;
  subjects: number;
  passed: number;
  errors: number;
  warnings: number;
  notChecked: number;
  notApplicable: number;
  findings: number;
  notCheckedReasons: Record<string, number>;
  notApplicableReasons: Record<string, number>;
  note: string | null;
}

/** How one kind of address the pages point to was checked: found = requested + not requested. */
export interface LinkCheckKind {
  kind: "external_link" | "image";
  found: number;
  requested: number;
  ok: number;
  redirected: number;
  broken: number;
  notVerifiable: number;
  notVerifiableReasons: Record<string, number>;
  notRequested: number;
  notRequestedReasons: Record<string, number>;
}

export interface LinkChecks {
  /** completed, running or failed, or null when the checks were not made. */
  status: string | null;
  kinds: LinkCheckKind[];
}

export interface Checks {
  crawlId: string;
  state: string;
  run: {
    id: number;
    status: string;
    rulesetVersion: string;
    currentRulesetVersion: string;
    startedAt: string;
    finishedAt: string;
    message: string | null;
    coverage: Coverage;
    coverageComplete: boolean;
    compared: { crawlId: string | null; method: string | null; changes: Record<string, number> | null };
    summary: { findings?: SeverityCounts; findingsTotal?: number; rules?: Record<string, number> } & Record<string, unknown>;
    recheckFailed: { at: string; rulesetVersion: string; message: string | null } | null;
    live?: Live | null;
  } | null;
  rules: RuleResult[];
  linkChecks: LinkChecks;
}

export interface Score {
  crawlId: string;
  runId: number;
  rulesetVersion: string;
  state: "provisional" | "withheld";
  value: number | null;
  withheldReason: string | null;
  method: string;
  coverage: string | null;
  judgedShare: number | null;
  rulesCounted: number;
  rulesWithIssues: number;
  rulesLeftOut: Record<string, number>;
  groups: { group: string; value: number | null; rules: number }[];
  topDeductions: { ruleId: string; severity: Severity; passShare: number; points: number }[];
  unavailable: { area: string; needs: string }[];
}

/** One finding a recommendation names. A group's finding names its pages (up to ten) and what they share. */
export interface Example {
  findingId: number;
  url: string | null;
  subject: string;
  pages?: string[] | null;
  pagesTotal?: number | null;
  shared?: { field: string; value: string } | null;
}

export interface Recommendation {
  priority: number;
  ruleId: string;
  group: string;
  title: string;
  severity: Severity;
  confidence: "confirmed" | "likely";
  affected: number;
  findings: number;
  newFindings: number;
  judged: number;
  affectedShare: number;
  notChecked: number;
  why: string;
  how: string;
  detection: string;
  limits: string;
  examples: Example[];
  /** Recurring causes behind the rule's findings: where one fix may cover many pages. */
  causes?: Pattern[];
}

/**
 * A recurring cause, inferred from counts (basis: inferred): a rule failing on nearly every page
 * (site_wide), in one section (value: its path) or with the same item on many pages (shared_value).
 */
export interface Pattern {
  id: string;
  kind: "site_wide" | "section" | "shared_value";
  ruleId: string;
  ruleTitle: string;
  group: string;
  severity: Severity;
  value: string | null;
  pages: number;
  outOf: number;
  share: number;
  explanation: string;
  basis: string;
  examples: { crawlUrlId: number; url: string }[];
}

export interface PatternList {
  crawlId: string;
  runId: number;
  preliminary: boolean;
  total: number;
  items: Pattern[];
}

export const PATTERN_KIND: Record<Pattern["kind"], string> = {
  site_wide: "On nearly every page",
  section: "Concentrated in one section",
  shared_value: "The same item on many pages",
};

export interface Finding {
  id: number;
  ruleId: string;
  title: string | null;
  group: string | null;
  severity: Severity;
  kind: "error" | "warning";
  subject: string;
  url: string | null;
  crawlUrlId: number | null;
  change: string | null;
  previousOutcome: string | null;
  firstSeen: { crawlId: string | null; at: string | null };
}

export interface FindingList extends Paged<Finding> {
  crawlId: string;
  runId: number;
  coverage: Coverage;
  /** From the pages read so far, while the crawl runs: not compared with earlier crawls. */
  preliminary?: boolean;
}

export interface FindingDetail extends Finding {
  evidence: Record<string, unknown>;
  changeDetail: Record<string, unknown> | null;
  comparedCrawlId: string | null;
  rule: {
    id: string;
    group: string;
    title: string;
    severity: Severity;
    homeSeverity: Severity | null;
    siteWide: boolean;
    counts: string;
    why: string;
    detection: string;
    fix: string;
    limits: string;
  } | null;
}

export interface Paged<T> {
  total: number | null;
  limit: number;
  nextCursor: string | null;
  items: T[];
}

export interface PageFacts {
  title: string | null;
  titleCount: number;
  description: string | null;
  descriptionCount: number;
  canonical: string | null;
  language: string | null;
  wordCount: number | null;
  h1: string[];
  noindex: boolean;
  nofollow: boolean;
  javascriptDependence: string | null;
}

export interface PageRow {
  id: number;
  url: string;
  fetchedAt: string;
  httpStatus: number | null;
  contentType: string | null;
  extraction: string;
  facts: PageFacts | null;
  linksTotal: number;
  linksStored: number;
  imagesTotal: number;
}

export interface PageDetail extends PageRow {
  crawlId: string;
  rawBytes: number;
  notModified: boolean;
  extractorVersion: string;
  imagesStored: number;
  encoding: string | null;
  problems: string[];
  notes: string[];
  html: { state: string; reason: string | null; bytes: number | null } | null;
  markdown: { state: string; reason: string | null; bytes: number | null };
}

export interface StructureSummary {
  crawlId: string;
  crawlStatus: string;
  coverage: Coverage;
  certain: boolean;
  pagesRead: number;
  addresses: number;
  notRead: number;
  depth: {
    limit: number;
    buckets: { depth: number; pages: number }[];
    max: number | null;
    deeperThanLimit: number | null;
    notLinked: number | null;
    unknown: number;
    /** On a partial crawl, the depth up to which depths are exact; null when every one is. */
    exactUpTo?: number | null;
  };
  links: { internalFollowed: number; internalNofollow: number; external: number; pagesWithLinksCutOff: number };
  inbound: { pagesWithoutFollowedInbound: number | null; pagesWithOneFollowedInbound: number | null };
  sections: { section: string; pages: number; averageDepth: number | null; maxDepth: number | null; inboundFollowed: number }[];
  sectionsTotal: number;
}

export interface StructurePage {
  pageId: number;
  url: string;
  title: string | null;
  httpStatus: number | null;
  section: string;
  clickDepth: number | null;
  depthStatus: "exact" | "at_most" | "not_linked" | "unknown";
  inboundFollowed: number;
  inboundNofollow: number;
  outboundInternal: number;
  outboundExternal: number;
  inSitemap: boolean | null;
  indexable: boolean;
  linksCutOff: boolean;
  isHome: boolean;
}

export interface InboundLink {
  linkId: number;
  fromPageId: number;
  fromUrl: string | null;
  fromHttpStatus: number | null;
  targetUrl: string;
  text: string | null;
  nofollow: boolean;
  element: string;
}

export interface PageLink {
  position: number;
  url: string;
  kind: string;
  element: string;
  text: string | null;
  nofollow: boolean;
  rel: string[];
}

export interface PageImage {
  position: number;
  src: string | null;
  alt: string | null;
  hasSize: boolean;
  srcset: boolean;
  loading: string | null;
}

export interface PageFindings {
  crawlId: string;
  runId: number;
  pageId: number;
  crawlUrlId: number;
  url: string;
  groupsListedOnly: boolean;
  items: Finding[];
  preliminary?: boolean;
}

export interface Resolution {
  id: number;
  ruleId: string;
  title: string | null;
  group: string | null;
  severity: Severity;
  kind: string;
  subject: string;
  url: string | null;
  crawlUrlId: number | null;
  state: string;
  reason: string | null;
  previousCrawlId: string | null;
  firstSeen: { crawlId: string | null; at: string | null };
}

export interface ResolutionList extends Paged<Resolution> {
  crawlId: string;
  runId: number;
  comparedCrawlId: string | null;
  method: string | null;
}

export interface ResolutionDetail extends Resolution {
  evidence: Record<string, unknown>;
  rule: { id: string; why: string; detection: string; fix: string; limits: string; severity: Severity } | null;
}

export interface ChangeItem {
  id: number;
  findingId: number | null;
  baseFindingId: number | null;
  ruleId: string;
  title: string | null;
  severity: Severity;
  kind: string;
  subject: string;
  url: string | null;
  change: string | null;
  changedFields: string[];
  previousOutcome: string | null;
  firstSeen: { crawlId: string | null; at: string | null };
  state: string | null;
  reason: string | null;
}

export interface CrawlRef {
  id: string;
  status: string;
  startedAt: string | null;
  finishedAt: string | null;
  pinned: boolean;
  pagesRemoved: boolean;
  coverage: Coverage;
  runId: number;
  rulesetVersion: string;
}

export interface Changes extends Paged<ChangeItem> {
  siteId: string;
  base: CrawlRef;
  target: CrawlRef;
  baseChosen: string;
  method: string;
  complete: boolean;
  notes: string[];
  /** Findings of the target by change, and the base's findings that are gone, by why. */
  counts: { findings: Record<string, number>; gone: Record<string, number> };
  change: string;
}

/** An error from the API, with the reference the user can quote. */
export class ApiError extends Error {
  constructor(
    message: string,
    readonly status: number,
    readonly code: string,
    readonly requestId: string | null,
  ) {
    super(message);
    this.name = "ApiError";
  }
}

/** The error part of an answer. The details name each value the API could not accept, with the reason. */
export interface Refusal {
  code?: string;
  message?: string;
  requestId?: string | null;
  details?: { field: string; problem: string }[];
}

const OWN_WORDS = "Value error, ";

/** Why the API refused, for the person who asked: for a value it could not accept the message alone says only that the request is not valid. */
export function refusalText(error: Refusal | null | undefined): string | undefined {
  const details = error?.details ?? [];
  if (details.length === 0) return error?.message;
  const reasons = details.filter((d) => d.problem.startsWith(OWN_WORDS)).map((d) => d.problem.slice(OWN_WORDS.length));
  return reasons.length > 0 ? reasons.join(" ") : `${error?.message} ${details.map((d) => `${d.field}: ${d.problem}`).join("; ")}.`;
}

const BASE = "/api/zq/v1";

async function request<T>(method: "GET" | "POST" | "DELETE", path: string, body?: unknown, signal?: AbortSignal): Promise<T> {
  const response = await fetch(`${BASE}${path}`, {
    method,
    headers: body === undefined ? undefined : { "Content-Type": "application/json" },
    body: body === undefined ? undefined : JSON.stringify(body),
    signal,
    cache: "no-store",
  });
  const text = await response.text();
  let data: unknown = null;
  try {
    data = text ? JSON.parse(text) : null;
  } catch {
    data = null;
  }
  if (!response.ok) {
    const error = (data as { error?: Refusal } | null)?.error;
    throw new ApiError(
      refusalText(error) ?? "The ZoiQuest API did not answer as expected.",
      response.status,
      error?.code ?? "unexpected",
      error?.requestId ?? response.headers.get("X-Request-ID"),
    );
  }
  return data as T;
}

export const api = {
  get: <T>(path: string, signal?: AbortSignal) => request<T>("GET", path, undefined, signal),
  post: <T>(path: string, body: unknown = {}) => request<T>("POST", path, body),
  delete: <T>(path: string) => request<T>("DELETE", path),
};

/** Builds a query string from the defined values only. */
export function query(params: Record<string, string | number | boolean | null | undefined>) {
  const search = new URLSearchParams();
  for (const [key, value] of Object.entries(params)) {
    if (value !== null && value !== undefined && value !== "") search.set(key, String(value));
  }
  const text = search.toString();
  return text ? `?${text}` : "";
}

// Words for the API's codes.

export const SITE_STATUS: Record<string, string> = {
  pending: "Waiting for ownership proof",
  verified: "Ownership proven",
  authorized: "Authorized",
  proof_expired: "Proof expired",
  paused: "Paused",
  revoked: "Revoked",
};

export const CRAWL_STATUS: Record<string, string> = {
  queued: "Queued",
  running: "Running",
  paused: "Paused",
  cancelling: "Cancelling",
  cancelled: "Cancelled",
  completed: "Completed",
  failed: "Failed",
};

/** Why a crawl's coverage is partial or none, and why a crawl ended. */
export const COVERAGE_REASON: Record<string, string> = {
  page_limit: "the page limit was reached",
  depth_limit: "the depth limit was reached",
  time_limit: "the time limit was reached",
  discovery_limit: "the limit on addresses found was reached",
  not_reached: "some addresses were not reached",
  cancelled: "the crawl was cancelled",
  unread_pages: "some pages could not be read",
  no_pages_analysed: "no page could be analysed",
  not_authorized: "the site was no longer authorized",
  home_redirects_elsewhere: "the home page redirects to another site",
  robots_unreachable: "robots.txt could not be read",
  site_unreachable: "the site could not be reached",
  site_refused: "the site refused the crawler (403) or asked it to slow down (429) too many times in a row",
  error: "an unexpected error stopped the crawl",
  tdm_reserved: "the site reserves text and data mining rights for some or all of its pages",
  tdm_unreachable: "the site's text and data mining file could not be read",
  in_progress: "the crawl is still running",
  tdm_invalid: "the site's text and data mining file is not valid",
  opted_out: "the site's owner asked not to be analysed",
  public_analysis_off: "public analysis was switched off",
};

/** What public analysis still needs before it can start, when it is switched on but not ready. */
export const PUBLIC_PREREQUISITE: Record<string, string> = {
  public_policy_version: "the approved policy version, recorded after the legal review",
  crawler_info_url: "the address of the crawler's public information page",
  crawler_contact: "the contact address for site owners",
};

/** A site's status in words; a public site is revoked only when its owner opts out. */
export function siteStatusText(status: string, mode?: Mode) {
  if (mode === "public" && status === "revoked") return "Owner opted out";
  return SITE_STATUS[status] ?? words(status);
}

/**
 * Why real third-party sites cannot be analysed, in words, or null when they can. Outside production,
 * configured local test sites can still be analysed (scope local_test_sites_only) whatever the reason.
 */
export function publicAvailabilityText(availability: Availability) {
  if (!availability.reason) return null;
  if (availability.reason === "not_ready") {
    const missing = (availability.missing ?? []).map((item) => PUBLIC_PREREQUISITE[item] ?? words(item).toLowerCase());
    return `Public analysis is switched on but not ready. Still missing: ${missing.length ? missing.join("; ") : "not stated"}.`;
  }
  return "Public analysis of third-party websites is switched off until the legal review is complete.";
}

/** What limits public analysis here, in words, or null when any public website can be analysed. */
export function availabilityNote(availability: Availability) {
  if (availability.scope === "local_test_sites_only") return "Only the configured local test sites can be analysed on this setup.";
  if (!availability.enabled || availability.scope === "none") {
    return publicAvailabilityText(availability) ?? "Analysis of public websites is not available.";
  }
  return null;
}

export const PURPOSE: Record<string, string> = {
  competitor_research: "Competitor research",
  client_or_prospect_audit: "Client or prospect audit",
  market_research: "Market research",
  own_site_without_access: "Own site, without access to prove ownership",
};

export const UNAVAILABLE_AREA: Record<string, string> = {
  core_web_vitals: "Core Web Vitals",
  rankings_and_traffic: "Rankings and traffic",
  keyword_demand: "Search demand for keywords",
  backlinks: "Backlinks",
};

export const GROUP_LABEL: Record<string, string> = {
  http: "HTTP status",
  redirects: "Redirects",
  indexing: "Indexing",
  meta: "Metadata",
  headings: "Headings",
  images: "Images",
  links: "Links and structure",
  page: "Pages",
  structured_data: "Structured data",
  sitemaps: "Sitemaps",
  sitemap_entries: "Sitemap entries",
  canonical: "Canonicals",
  international: "Language and hreflang",
  resources: "Page resources",
  content: "Content",
  javascript: "JavaScript rendering",
};

/** A reason code such as coverage_incomplete, in plain words. */
export function words(code: string | null | undefined) {
  if (!code) return "";
  const text = code.replace(/_/g, " ");
  return text.charAt(0).toUpperCase() + text.slice(1);
}

export function coverageText(coverage: Coverage | null | undefined) {
  if (!coverage?.state) return "Not recorded yet";
  if (coverage.state === "complete") return "Complete";
  const reason = coverage.reason ? COVERAGE_REASON[coverage.reason] ?? words(coverage.reason).toLowerCase() : null;
  return `${words(coverage.state)}${reason ? `: ${reason}` : ""}`;
}

export function pathOf(url: string | null | undefined) {
  if (!url) return "";
  try {
    const parsed = new URL(url);
    return `${parsed.pathname}${parsed.search}` || "/";
  } catch {
    return url;
  }
}

/** Click depth as text: a depth from incomplete data is an upper bound, and unknown is never 0. */
export function depthText(page: Pick<StructurePage, "clickDepth" | "depthStatus">) {
  if (page.depthStatus === "not_linked") return "Not linked";
  if (page.clickDepth === null) return "Unknown";
  if (page.clickDepth === 0) return "Home page";
  return page.depthStatus === "at_most" ? `At most ${page.clickDepth}` : String(page.clickDepth);
}

export const clicksText = (clicks: number) => formatCount(clicks, "clicks");

/**
 * Whether a depth shown is exact: always on a complete crawl, and up to exactUpTo on a partial one
 * (every depth when it is null). An analysis from before that was recorded gives upper bounds only.
 */
export function depthIsExact(depth: number, certain: boolean, exactUpTo: number | null | undefined) {
  if (certain) return true;
  if (exactUpTo === undefined) return false;
  return exactUpTo === null || depth <= exactUpTo;
}

/** Said under depths when one shown may be too high, in the PDF report's words. */
export function depthNote(certain: boolean, exactUpTo: number | null | undefined, deepest: number | null) {
  if (deepest === null || depthIsExact(deepest, certain, exactUpTo)) return null;
  if (exactUpTo === undefined || exactUpTo === null) return "On a partial crawl, a page may be closer than shown.";
  return `Depths up to ${clicksText(exactUpTo)} are exact; a page shown deeper may be closer, because some pages were not read.`;
}

export const isActive = (status: string) => ["queued", "running", "paused", "cancelling"].includes(status);

// The final checks follow a crawl's end within moments, or minutes later when the worker has to wait for its turn.
const RESULTS_WITHIN_MS = 10 * 60_000;

/** Whether a site's latest crawl still runs, or has just ended and its results are about to come. */
export function awaitsResults({ latestCrawl: crawl, latestChecked: checked }: SiteOverview, now = Date.now()) {
  if (!crawl || isActive(crawl.status)) return Boolean(crawl);
  return checked?.crawlId !== crawl.id && crawl.finishedAt !== null && now - Date.parse(crawl.finishedAt) < RESULTS_WITHIN_MS;
}

/** Whether lists of websites have to be read again soon. */
export const stillChanging = ({ sites }: WebsiteOverview) => sites.some((site) => awaitsResults(site));

// The report in words. The same definitions and texts as the PDF report (app/reports/pdf.py).

/** What each result of a check means, in the order the lists show them. */
export const CHECK_STATE: Record<string, { label: string; text: string }> = {
  issues: { label: "Issues found", text: "the check found at least one issue." },
  incomplete: { label: "Incomplete", text: "nothing was found where the check could look, but some addresses could not be checked and may have issues." },
  passed: { label: "Passed", text: "everything the check applies to was checked, and nothing was found." },
  not_checked: {
    label: "Not checked",
    text: "nothing could be judged, for example because the pages it needs were not read, or it needs every page of the site.",
  },
  not_applicable: { label: "Not applicable", text: "the pages read had nothing for the check to judge, for example no redirects." },
};

/** Why an address could not be judged, or had nothing to judge. Other codes read as they are. */
const CHECK_REASON: Record<string, string> = {
  not_crawled: "not read",
  blocked_by_robots: "blocked by robots.txt",
  tdm_reserved: "text and data mining rights reserved",
  fetch_failed: "could not be fetched",
  extraction_failed: "could not be read",
  not_stored: "copy not stored",
  pages_removed: "stored copies removed",
  refused_by_policy: "refused by the address safety rules",
  older_extractor: "read before this was recorded",
  not_recorded: "not recorded by this crawl",
  coverage_incomplete: "needs every page of the site",
  javascript_likely: "content needs JavaScript",
  home_page_not_rendered: "home page not rendered in a browser",
  render_older: "rendered before this was recorded",
  not_all_verified: "some of its links or images were not checked",
  links_not_checked: "links and images were not checked",
  rate_limited: "the site limited requests",
  links_truncated: "some links were cut off",
  images_truncated: "some images were cut off",
  redirect: "redirects",
  http_error: "answered with an error",
  excluded: "left out of the crawl",
  not_html: "not web pages",
  no_canonical: "no canonical tag",
  no_hreflang: "no hreflang",
  no_external_links: "no links to other sites",
  no_images: "no images",
  not_in_sitemap: "not in the sitemap",
};

function reasonList(reasons: Record<string, number>) {
  const entries = Object.entries(reasons).sort((a, b) => b[1] - a[1]);
  const text = (code: string) => CHECK_REASON[code] ?? words(code).toLowerCase();
  if (entries.length === 1) return text(entries[0][0]);
  return entries.map(([code, n]) => `${text(code)} (${formatNumber(n)})`).join(", ");
}

/** What a check had nothing to judge on, and what it could not check, with why. Null when neither. */
export function checkDetail(r: RuleResult): string | null {
  const parts: string[] = [];
  const judged = r.passed + r.errors + r.warnings;
  if (judged === 0 && r.notApplicable > 0 && r.state !== "not_checked") parts.push(`Nothing to judge: ${reasonList(r.notApplicableReasons)}`);
  if (r.notChecked > 0) parts.push(`${formatNumber(r.notChecked)} not checked: ${reasonList(r.notCheckedReasons)}`);
  return parts.length ? parts.join(" · ") : null;
}

/** Issues by category: findings, as the total of issues found counts them, so a group of pages sharing
 *  one title is one issue. A check no longer used counts under other checks. */
export function issuesByCategory(rules: Pick<RuleResult, "group" | "findings">[]) {
  const totals = new Map<string, number>();
  for (const rule of rules) {
    if (rule.findings === 0) continue;
    const label = rule.group ? (GROUP_LABEL[rule.group] ?? words(rule.group)) : "Other checks";
    totals.set(label, (totals.get(label) ?? 0) + rule.findings);
  }
  return [...totals.entries()].sort((a, b) => b[1] - a[1]).map(([label, value]) => ({ label, value }));
}

export const LINK_KIND: Record<LinkCheckKind["kind"], string> = { external_link: "Links to other sites", image: "Images" };

const NOT_REQUESTED: Record<string, string> = {
  robots: "disallowed by robots.txt",
  robots_unreachable: "robots.txt could not be read",
  host_limit: "over the limit of 25 per site",
  crawl_delay: "the site asks for a longer delay than the checks allow",
  refused_by_policy: "refused by the address safety rules",
  host_refused: "the site kept refusing requests",
  time_limit: "the checks reached their time limit",
  not_reached: "the checks stopped before them",
  over_limit: "over the crawl's limit of checks",
};
const NOT_VERIFIED: Record<string, string> = { timeout: "timed out", network_error: "network error", check_failed: "check failed" };

const answered = (reason: string) => (/^http_\d+$/.test(reason) ? `answered ${reason.slice(5)}` : (NOT_VERIFIED[reason] ?? words(reason).toLowerCase()));

/** Why addresses were not requested, and why answers could not be verified. Null when there are none. */
export function linkCheckReasons(kind: LinkCheckKind) {
  const list = (reasons: Record<string, number>, text: (code: string) => string) =>
    Object.entries(reasons).map(([code, n]) => `${formatNumber(n)} ${text(code)}`).join(", ") || null;
  return {
    notRequested: list(kind.notRequestedReasons, (code) => NOT_REQUESTED[code] ?? words(code).toLowerCase()),
    notVerifiable: list(kind.notVerifiableReasons, answered),
  };
}

/** The score is provisional until its weights are approved, and says so wherever it is shown. */
export const scoreTitle = (state: Score["state"]) => (state === "provisional" ? "Health score (provisional)" : "Health score");
export const scoreOutOf = (state: Score["state"]) => (state === "provisional" ? "/ 100, provisional" : "/ 100");

/** The checks the score counts that found issues, and those that lowered it most, by their titles. */
export function scoreNotes(score: Score, titles: Map<string, string | null>) {
  const lowered = score.topDeductions
    .filter((d) => titles.get(d.ruleId))
    .slice(0, 3)
    .map((d) => `${titles.get(d.ruleId)} (${d.severity})`);
  return {
    counted: `${formatNumber(score.rulesWithIssues)} of ${formatNumber(score.rulesCounted)} scored checks found issues.`,
    lowered: score.value !== null && lowered.length ? `Lowered most by: ${lowered.join(", ")}.` : null,
  };
}

/** The pages a group finding names, in words: "5 pages share the title “Rooms”". Null for one page. */
export function groupText(example: Example) {
  if (!example.pages?.length) return null;
  const pages = formatCount(example.pagesTotal ?? example.pages.length, "pages");
  return example.shared ? `${pages} share the ${example.shared.field} “${example.shared.value}”` : pages;
}

/** What a finding with no address of its own is about. */
export const subjectText = (subject: string) => (subject === "site" ? "Whole site" : words(subject));

/** How many fixes there are and how many issues they cover: one fix covers every issue its check found. */
export function fixesText(recommendations: Pick<Recommendation, "findings">[]) {
  const fixes = recommendations.length;
  if (fixes === 0) return "What to fix";
  const issues = recommendations.reduce((sum, r) => sum + r.findings, 0);
  return `${formatNumber(fixes)} ${fixes === 1 ? "fix" : "fixes"} for ${formatCount(issues, "issues")}`;
}

/** How many of a group's pages the example does not name. */
export const morePages = (example: Example) => Math.max(0, (example.pagesTotal ?? 0) - (example.pages?.length ?? 0));

/** The site's leading topics: the most relevant ones, listed by the pages that use them. */
export function topTopics<T extends { pages: number; weight: number }>(topics: T[], count: number): T[] {
  return [...topics.slice(0, count)].sort((a, b) => b.pages - a.pages);
}

const INTERNAL_KEY = /^id$|_ids?$|Ids?$|^extractor_?version$|^extractorVersion$/;

/** Evidence as people read it: record numbers and versions left out, at every level. The stored
 *  evidence itself is untouched, for the technical details. */
export function userEvidence<T>(value: T): T {
  if (Array.isArray(value)) return value.map((item) => userEvidence(item)) as T;
  if (value === null || typeof value !== "object") return value;
  return Object.fromEntries(
    Object.entries(value as Record<string, unknown>)
      .filter(([key]) => !INTERNAL_KEY.test(key))
      .map(([key, item]) => [key, userEvidence(item)]),
  ) as T;
}

const UNIT: Record<string, string> = { kb: "KB", mb: "MB", ms: "ms", px: "px" };

/** A stored value's name in plain words: "finalUrl" is "Final address", "sizeKb" is "Size (KB)". */
export function evidenceLabel(key: string) {
  const parts = key.replace(/([a-z0-9])([A-Z])/g, "$1 $2").replace(/_/g, " ").toLowerCase().split(" ");
  const unit = parts.length > 1 ? UNIT[parts[parts.length - 1]] : undefined;
  if (unit) parts.pop();
  const text = parts
    .join(" ")
    .replace(/\burls\b/g, "addresses")
    .replace(/\burl\b/g, "address")
    .replace(/\bchars\b/g, "characters")
    .replace(/\bjson ld\b/g, "JSON-LD")
    .replace(/\bhttps?\b/g, (word) => word.toUpperCase())
    .replace(/\bhtml\b/g, "HTML")
    .replace(/\bh([1-6])\b/g, "H$1");
  return `${text.charAt(0).toUpperCase()}${text.slice(1)}${unit ? ` (${unit})` : ""}`;
}

// The crawl's analysis (GET /crawls/{id}/analysis): distributions, link importance, content and
// opportunities. Figures that could not be computed are null, never 0.

export interface Bucket {
  label: string;
  pages: number;
}

export interface Distribution {
  count: number;
  median: number | null;
  p90: number | null;
  max: number | null;
  buckets: Bucket[];
  basis?: string;
  notAvailable?: number;
}

export interface PageRef {
  pageId: number | null;
  url: string | null;
  title: string | null;
}

export interface LinkItem extends PageRef {
  httpStatus: number | null;
  /** 100 for the most linked page of the pages read. */
  score: number | null;
  /** Percent of all link value between the pages read. */
  share: number;
  inbound: number;
  outbound: number;
  depth: number | null;
  depthStatus: StructurePage["depthStatus"];
  indexable: boolean;
}

export interface Opportunity {
  id: string;
  title: string;
  priority: Severity;
  affected: number;
  why: string;
  what: string;
  how: string;
  evidence: string;
  items: Record<string, unknown>[];
}

export interface AnalysisData {
  version: string;
  certain: boolean;
  overview: {
    addresses: number;
    fetched: Record<"pagesRead" | "redirects" | "httpErrors" | "unread" | "notFetched" | "excluded" | "supportingFiles" | "queued", number>;
    status: { answered: number; classes: { class: string; addresses: number }[]; codes: { status: number; addresses: number }[] };
    indexability: { known: number; states: { state: string; addresses: number }[] };
    https: { site: string | null; pagesHttps: number; pagesHttp: number; pagesWithInsecureResources: number | null };
    responseTime: Distribution;
    htmlSize: Distribution;
    mainTextWords: Distribution;
    structuredData: {
      pagesRead: number;
      pagesWithJsonLd: number | null;
      pagesWithInvalidJsonLd: number | null;
      types: { type: string; pages: number }[];
      basis: string;
    };
    rendering: Record<string, unknown> | null;
    verification: Record<string, unknown> | null;
    depth: StructureSummary["depth"];
  };
  links: {
    certain: boolean;
    pages: number;
    linksBetweenPages: number;
    basis: string;
    important: LinkItem[];
    weak: { total: number; items: LinkItem[] };
    hubs: LinkItem[];
    inboundDistribution: Bucket[];
    totals: StructureSummary["links"];
    inbound: StructureSummary["inbound"];
    sections: StructureSummary["sections"];
    sectionsTotal: number;
  };
  content: {
    pagesWithText: number;
    englishPages: number;
    otherLanguagePages: number;
    languages: { language: string; pages: number }[];
    evaluated: boolean;
    notEvaluatedReason: string | null;
    fewPages: boolean;
    basis: string;
    topics: { term: string; pages: number; weight: number; examples: PageRef[] }[];
    topicsWithoutPage: { term: string; pages: number; examples: PageRef[] }[];
    topicsWithoutPageEvaluated: boolean;
    topicsWithoutPageReason: "too_few_pages" | "titles_not_descriptive" | null;
    titleMisses: { total: number; items: (PageRef & { mainTerms: string[] })[] };
    relatedNotLinked: { total: number; comparedPages: number; items: { similarity: number; pages: [PageRef, PageRef]; sharedTerms: string[] }[] };
    readability: Distribution;
  };
  opportunities: Opportunity[];
}

export interface Analysis {
  crawlId: string;
  crawlStatus: string;
  mode: Mode;
  /**
   * completed, preliminary (the pages read so far, while the crawl runs), outdated (an older analysis,
   * shown until it runs again), pending, failed, not_available or crawl_not_finished.
   */
  state: string;
  version: string | null;
  currentVersion: string;
  analysedAt: string | null;
  elapsedMs: number | null;
  message: string | null;
  coverage: Coverage;
  data: AnalysisData | null;
  live?: Live | null;
}

export interface AnalysedPage {
  pageId: number;
  url: string;
  title: string | null;
  httpStatus: number | null;
  indexability: string | null;
  depth: number | null;
  depthStatus: StructurePage["depthStatus"];
  inbound: number;
  outbound: number;
  linkScore: number | null;
  words: number | null;
  readability: number | null;
  keywords: string[];
}

export interface AnalysedPages {
  crawlId: string;
  state: string;
  total: number;
  offset: number;
  limit: number;
  items: AnalysedPage[];
}

/** What an analysis started from an address returns (POST /analyses). */
export interface StartedAnalysis {
  site: Site;
  crawl: Crawl;
  entered: string;
  analysed: string;
  redirectedFrom: string | null;
  alreadyRunning: boolean;
}

export const ANALYSIS_STATE: Record<string, string> = {
  pending: "The analysis runs as soon as the checks finish.",
  crawl_not_finished: "The analysis appears as the crawl reads pages, and is final when the crawl ends.",
  preliminary: "From the pages read so far: final when the crawl ends.",
  failed: "The analysis could not be completed for this crawl.",
  not_available: "This crawl's pages were removed before it was analysed, so there is no analysis.",
  outdated: "This analysis was made by an earlier version; it is made again when the worker is idle.",
};

export const INDEXABILITY: Record<string, string> = {
  indexable: "Indexable",
  noindex: "Noindex",
  canonicalised: "Canonical points elsewhere",
  redirect: "Redirect",
  client_error: "Client error (4xx)",
  server_error: "Server error (5xx)",
  blocked_by_robots: "Blocked by robots.txt",
  not_html: "Not an HTML page",
  unreachable: "Could not be read",
};

export const FETCHED: Record<string, string> = {
  pagesRead: "Pages read",
  redirects: "Redirects",
  httpErrors: "HTTP errors",
  unread: "Could not be read",
  notFetched: "Not fetched (limits)",
  excluded: "Excluded (robots, other sites)",
  supportingFiles: "robots.txt and sitemaps",
  queued: "Still queued",
};

export const CRAWL_PHASE: Record<string, string> = {
  crawling: "Reading pages",
  verifying: "Checking external links and images",
};

/** How much of a progress step's bar is drawn: none before the step starts, all once it is done, and
 * its share while under way; a step under way with nothing measured yet shows a pulsing quarter. */
export function stageBar(state: "waiting" | "active" | "done", share: number): { width: string; pulse: boolean } {
  if (state === "done") return { width: "100%", pulse: false };
  if (state === "waiting") return { width: "0%", pulse: false };
  if (share > 0) return { width: `${Math.round(Math.max(4, Math.min(1, share) * 100))}%`, pulse: false };
  return { width: "25%", pulse: true };
}
