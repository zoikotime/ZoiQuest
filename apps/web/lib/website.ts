/**
 * Website Intelligence: the shapes the ZoiQuest API returns, and the words the console shows for its
 * codes. Every figure comes from the API; a value the API leaves null is shown as missing, never 0.
 */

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

export interface Availability {
  enabled: boolean;
  scope: "public_sites" | "local_test_sites_only" | "none";
  /** legal_review_pending while it is switched off, not_ready while switched on without its prerequisites. */
  reason: string | null;
  /** The prerequisites still missing when the reason is not_ready. */
  missing?: string[];
}

export interface WebsiteOverview {
  totals: { owned: number; ownedAuthorized: number; public: number; crawlsActive: number; critical: number; high: number };
  sites: SiteOverview[];
  recent: { crawlId: string; siteId: string; origin: string; mode: Mode; status: string; createdAt: string; finishedAt: string | null }[];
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
  title: string;
  group: string;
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
  } | null;
  rules: RuleResult[];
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
  rulesLeftOut: Record<string, number>;
  groups: { group: string; value: number | null; rules: number }[];
  topDeductions: { ruleId: string; severity: Severity; passShare: number; points: number }[];
  unavailable: { area: string; needs: string }[];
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
  examples: { findingId: number; url: string | null; subject: string }[];
}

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
    const error = (data as { error?: { code?: string; message?: string; requestId?: string | null } } | null)?.error;
    throw new ApiError(
      error?.message ?? "The ZoiQuest API did not answer as expected.",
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
  error: "an unexpected error stopped the crawl",
  tdm_reserved: "the site reserves text and data mining rights for some or all of its pages",
  tdm_unreachable: "the site's text and data mining file could not be read",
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

export const PURPOSE: Record<string, string> = {
  competitor_research: "Competitor research",
  client_or_prospect_audit: "Client or prospect audit",
  market_research: "Market research",
  own_site_without_access: "Own site, without access to prove ownership",
};

export const UNAVAILABLE_AREA: Record<string, string> = {
  core_web_vitals: "Core Web Vitals",
  rankings_and_traffic: "Rankings and traffic",
  keyword_relevance: "Keyword relevance and topical gaps",
  backlinks: "Backlinks",
  javascript_rendered_content: "Content that only JavaScript adds",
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
  return page.depthStatus === "at_most" ? `At most ${page.clickDepth}` : String(page.clickDepth);
}

export const isActive = (status: string) => ["queued", "running", "paused", "cancelling"].includes(status);
