import { aiSearchSchema, type AiSearchReady } from "@/features/ai-search/schema";
import type { Activity, CorePanel, Insight, Source } from "@/features/overview/schema";
import { formatDate, formatNumber } from "@/lib/format";
import { RECOMMENDATION_TYPES } from "@/lib/recommendation";
import type { Scope } from "@/lib/scope";
import { bucketDate, mockAiSearch, PERIODS, wobble } from "./ai-search";
import { RANKING_RULE, RECOMMENDATIONS } from "./recommendations";
import { scopeCatalog } from "./scope";

/**
 * Synthetic responses for the core overview. Every number is invented and
 * repeatable. AI figures come from the AI Search data, so both pages agree.
 */
const DAY = 86_400_000;
const AS_OF = "2026-12-17T06:00:00Z";
const CRAWLED_AT = "2026-12-16T20:10:00Z";
const SEARCH_AT = "2026-12-17T05:15:00Z";
const LINKS_AT = "2026-12-14T09:30:00Z";
const LOGS_AT = "2026-12-17T05:40:00Z";
const MARKET_SIZE: Record<string, number> = { US: 1, GB: 0.55, DE: 0.48 };

const sum = (values: number[]) => values.reduce((total, value) => total + value, 0);

export function mockOverview(scope: Scope): unknown {
  const requestId = `req_syn_core_${scope.market.toLowerCase()}_${scope.period}`;
  if (scope.organizationId !== "org_demo") {
    return {
      kind: "empty",
      title: "No data in this workspace yet",
      reason:
        "Connect a source first. Until then there is nothing to measure, which is not the same as having no visibility.",
      requestId,
    };
  }
  const answer = aiSearchSchema.parse(mockAiSearch(scope));
  const ai = answer.kind === "ready" ? answer : null;
  const { buckets, days } = PERIODS[scope.period];
  const start = new Date(Date.parse(bucketDate(0, scope.period)) - (days - 1) * DAY).toISOString();
  const period = `${formatDate(start)} to ${formatDate(bucketDate(buckets - 1, scope.period))}`;

  return {
    kind: "ready",
    meta: { synthetic: true, asOf: AS_OF, requestId },
    panels: ai
      ? [aiPanel(ai, period), searchPanel(scope, period), websitePanel(), backlinkPanel(scope, period), competitorPanel(ai, period), contentPanel()]
      : blockedPanels(period),
    insights: ai && scope.surface === "all" ? (INSIGHTS[scope.market] ?? []) : [],
    recommendations: ai ? RECOMMENDATIONS : [],
    rankingRule: RANKING_RULE,
    activity: ai ? activity(ai, scope) : WITHDRAWN,
    sources: sources(scope, ai),
  };
}

const AI_LABEL = {
  label: "Observed mention rate",
  definition: "Answers that name the brand, out of all eligible valid answers.",
  definitionStatus: "Defined",
};
const SEARCH_LABEL = {
  label: "Clicks from Google Search",
  definition: "Clicks on the site's own results, as Search Console reports them. Other search engines are not included.",
  definitionStatus: "Defined by the source",
};
const WEBSITE_LABEL = {
  label: "Pages with a critical issue",
  definition: "Checked pages with at least one fault that stops the page being read or indexed.",
  definitionStatus: "Proposed. The severity rule is not approved",
};
const LINK_LABEL = {
  label: "Referring domains found",
  definition: "Different domains with at least one link to the site, as found by this one source.",
  definitionStatus: "Proposed",
};
const COMPETITOR_LABEL = {
  label: "Mention rate against the top competitor",
  definition: "The brand's observed mention rate minus the highest competitor's, on the same questions, engines and market.",
  definitionStatus: "Proposed. It uses the observed mention rate",
};
const CONTENT_LABEL = {
  label: "Open recommendations",
  definition: "Recommendations that have evidence and are not closed.",
  definitionStatus: "A plain count",
};

function mentionRate(ai: AiSearchReady) {
  const metric = ai.organic.metrics[0];
  if (!("value" in metric)) throw new Error("The synthetic mention rate always has a value");
  return metric;
}

function aiPanel(ai: AiSearchReady, period: string): CorePanel {
  const mention = mentionRate(ai);
  return {
    id: "ai-search",
    ...AI_LABEL,
    source: "Captured answers",
    evidenceClass: ai.coverage.evidenceClass,
    period,
    coverage: `${Math.round(ai.coverage.ratio * 100)}% of planned answers`,
    updatedAt: ai.meta.lastBatchAt,
    ignoredFilters: [],
    figure: {
      status: "MEASURED",
      value: mention.value,
      format: "percent",
      context: `${formatNumber(mention.numerator)} of ${formatNumber(mention.denominator)} answers`,
    },
    chart: { kind: "trend", title: "Mention rate by engine", unit: "percent", bucket: ai.meta.bucket, series: ai.organic.trend },
    finding: { title: "Answers repeat an outdated warranty term", detail: "38 answers, ChatGPT Search only" },
  };
}

function searchPanel(scope: Scope, period: string): CorePanel {
  const { buckets, days, bucket } = PERIODS[scope.period];
  const size = MARKET_SIZE[scope.market] ?? 1;
  // Search Console reports late, so the newest two days are missing, not zero.
  const late = bucket === "day" ? 2 : 0;
  const points = Array.from({ length: buckets }, (_, i) => {
    const missing = i >= buckets - late;
    return {
      date: bucketDate(i, scope.period),
      value: missing ? null : Math.round((1180 + i * (120 / buckets) + wobble(i, 8) * 190) * days * size),
      numerator: null,
      denominator: null,
      missingReason: missing ? "Not reported by Search Console yet." : null,
    };
  });
  const clicks = sum(points.map((p) => p.value ?? 0));
  return {
    id: "search",
    ...SEARCH_LABEL,
    source: "Google Search Console",
    evidenceClass: "P",
    period,
    coverage: `${buckets - late} of ${buckets} ${bucket}s reported`,
    updatedAt: SEARCH_AT,
    ignoredFilters: ["Engine"],
    figure: { status: "MEASURED", value: clicks, format: "count", context: `from ${formatNumber(Math.round(clicks / 0.0213))} impressions` },
    chart: { kind: "trend", title: "Clicks", unit: "count", bucket, series: [{ id: "clicks", label: "Clicks", points }] },
    finding: { title: "No page answers common setup questions", detail: "31 queries, below position 20" },
  };
}

function websitePanel(): CorePanel {
  return {
    id: "website",
    ...WEBSITE_LABEL,
    source: "Crawl of the verified site",
    evidenceClass: null,
    period: "Latest crawl, Dec 16",
    coverage: "412 of 486 known pages",
    updatedAt: CRAWLED_AT,
    ignoredFilters: ["Period", "Market", "Language", "Engine"],
    figure: { status: "MEASURED", value: 23, format: "count", context: "of 412 pages checked" },
    chart: {
      kind: "severity",
      title: "Pages by most serious issue",
      total: 486,
      parts: [
        { id: "critical", label: "Critical", value: 23 },
        { id: "major", label: "Major", value: 61 },
        { id: "minor", label: "Minor", value: 118 },
        { id: "clear", label: "No issue found", value: 210 },
        { id: "unchecked", label: "Not checked", value: 74 },
      ],
    },
    finding: { title: "AI agents get 403 errors on product pages", detail: "412 requests, 9 pages" },
  };
}

const LINK_CHANGES: Record<Scope["period"], [gained: number[], lost: number[]]> = {
  "7d": [[0, 1, 0, 2, 0, 0, 1], [0, 0, 1, 0, 0, 2, 0]],
  "28d": [[3, 5, 2, 4], [1, 2, 3, 3]],
  "12w": [[2, 4, 3, 1, 5, 2, 6, 3, 3, 5, 2, 4], [1, 1, 2, 3, 1, 0, 2, 4, 1, 2, 3, 3]],
};

function backlinkPanel(scope: Scope, period: string): CorePanel {
  const base = {
    id: "backlinks" as const,
    ...LINK_LABEL,
    source: "Example link dataset",
    evidenceClass: null,
    period,
    ignoredFilters: ["Language", "Engine"] as CorePanel["ignoredFilters"],
  };
  if (scope.market === "DE") {
    return {
      ...base,
      coverage: "None for this market",
      updatedAt: null,
      chart: null,
      finding: null,
      figure: {
        status: "NO_VALUE",
        reason: "UNSUPPORTED",
        explanation: "The link source does not cover Germany. This does not mean there are no links.",
      },
    };
  }
  const [gained, lost] = LINK_CHANGES[scope.period];
  const step = scope.period === "7d" ? 1 : 7;
  const end = Date.parse("2026-12-16T00:00:00Z");
  return {
    ...base,
    coverage: "One source, not complete",
    updatedAt: LINKS_AT,
    figure: {
      status: "MEASURED",
      value: scope.market === "US" ? 318 : 142,
      format: "count",
      context: `${sum(gained)} gained and ${sum(lost)} lost in this period`,
    },
    chart: {
      kind: "gain-loss",
      title: "Referring domains gained and lost",
      bucket: step === 1 ? "day" : "week",
      points: gained.map((value, i) => ({
        date: new Date(end - (gained.length - 1 - i) * step * DAY).toISOString(),
        gained: value,
        lost: lost[i],
      })),
    },
    finding: { title: "Links point to pages that no longer exist", detail: "6 referring domains" },
  };
}

function competitorPanel(ai: AiSearchReady, period: string): CorePanel {
  const mention = mentionRate(ai);
  const { denominator } = mention;
  const others: [string, number][] = [["Competitor A", 1.12], ["Competitor B", 0.86], ["Competitor C", 0.57]];
  const rows = [
    { name: "Example Brand", own: true, numerator: mention.numerator },
    ...others.map(([name, share]) => ({ name, own: false, numerator: Math.round(mention.numerator * share) })),
  ]
    .map((row) => ({ ...row, denominator, value: row.numerator / denominator }))
    .sort((a, b) => b.value - a.value);
  const leader = rows.find((row) => !row.own)!;
  return {
    id: "competitors",
    ...COMPETITOR_LABEL,
    source: "Captured answers",
    evidenceClass: ai.coverage.evidenceClass,
    period,
    coverage: `Same ${formatNumber(denominator)} answers for all`,
    updatedAt: ai.meta.lastBatchAt,
    ignoredFilters: [],
    figure: { status: "MEASURED", value: mention.value - leader.value, format: "points", context: `compared with ${leader.name}` },
    chart: { kind: "position", title: "Mention rate on the same questions", rows },
    finding: { title: "Two review sites cite Competitor A only", detail: "24 answers, United States" },
  };
}

function contentPanel(): CorePanel {
  const reviewed = RECOMMENDATIONS.filter((r) => r.priority.evidence === "Reviewed").length;
  return {
    id: "content-optimization",
    ...CONTENT_LABEL,
    source: "All five intelligence areas",
    evidenceClass: null,
    period: "Open now, all markets",
    coverage: "Only findings with evidence",
    updatedAt: AS_OF,
    ignoredFilters: ["Period", "Market", "Language", "Engine"],
    figure: { status: "MEASURED", value: RECOMMENDATIONS.length, format: "count", context: `${reviewed} with reviewed evidence` },
    chart: {
      kind: "types",
      title: "Recommendations by type",
      rows: RECOMMENDATION_TYPES.map((label) => ({
        label,
        count: RECOMMENDATIONS.filter((r) => r.type === label).length,
      })).sort((a, b) => b.count - a.count),
    },
    finding: { title: RECOMMENDATIONS[0].finding, detail: "First in the list" },
  };
}

/** Example Home: its AI grant was withdrawn, and nothing else is connected. */
function blockedPanels(period: string): CorePanel[] {
  const none = { period, updatedAt: null, chart: null, finding: null, ignoredFilters: [], coverage: "None", evidenceClass: null };
  const blocked = {
    status: "NO_VALUE",
    reason: "RIGHTS_BLOCKED",
    explanation: "The source grant for this brand has been withdrawn. Earlier results are hidden.",
  } as const;
  const missing = (explanation: string) => ({ status: "NO_VALUE", reason: "UNAVAILABLE", explanation }) as const;
  return [
    { ...none, id: "ai-search", ...AI_LABEL, source: "Captured answers", figure: blocked },
    { ...none, id: "search", ...SEARCH_LABEL, source: "Google Search Console", figure: missing("Search Console is not connected for this brand.") },
    { ...none, id: "website", ...WEBSITE_LABEL, source: "Crawl of the verified site", figure: missing("No site has been verified for this brand.") },
    { ...none, id: "backlinks", ...LINK_LABEL, source: "Example link dataset", figure: missing("No link source is connected for this brand.") },
    { ...none, id: "competitors", ...COMPETITOR_LABEL, source: "Captured answers", figure: blocked },
    { ...none, id: "content-optimization", ...CONTENT_LABEL, source: "All five intelligence areas", figure: missing("There is no evidence to base a recommendation on.") },
  ];
}

const AGENT_INSIGHT: Insight = {
  id: "ins_01",
  title: "Product pages that block AI agents are missing from AI answers",
  evidence: [
    { area: "website", text: "Verified agents got 403 errors on 9 product pages, in 412 requests" },
    { area: "ai-search", text: "None of those 9 pages was cited in the monitored answers" },
  ],
  caveat: "These occur together. This does not show that one caused the other.",
};
const INSIGHTS: Record<string, Insight[]> = {
  US: [
    AGENT_INSIGHT,
    {
      id: "ins_02",
      title: "Competitor A is cited from review sites where the brand is absent",
      evidence: [
        { area: "competitors", text: "Two review sites are cited for Competitor A in 24 answers" },
        { area: "backlinks", text: "Neither site is among the brand's 318 referring domains" },
      ],
      caveat: "The link source may have missed links from these sites.",
    },
    {
      id: "ins_03",
      title: "People search for setup help that the site does not offer",
      evidence: [
        { area: "search", text: "The site appears for 31 setup queries, below position 20" },
        { area: "website", text: "No crawled page is written for setup" },
      ],
      caveat: "74 known pages were not checked in the last crawl.",
    },
  ],
  GB: [AGENT_INSIGHT],
};

function activity(ai: AiSearchReady, scope: Scope): Activity[] {
  const items: Activity[] = [
    ...ai.runs.slice(0, 2).map(
      (run): Activity => ({
        id: run.id,
        area: "ai-search",
        title: `${run.surface} answers`,
        detail: run.valid ? `${run.valid} of ${run.planned} valid` : run.note,
        at: run.finishedAt,
        status: run.status === "RIGHTS_UNAVAILABLE" ? "BLOCKED" : run.status === "PROVIDER_ERROR" ? "FAILED" : "PARTIAL",
      }),
    ),
    { id: "act_rec", area: "content-optimization", title: "Recommendations updated", detail: "2 added, none closed", at: "2026-12-17T05:58:00Z", status: "COMPLETED" },
    { id: "act_search", area: "search", title: "Search Console import", detail: "Newest two days not reported yet", at: SEARCH_AT, status: "PARTIAL" },
    { id: "act_compare", area: "competitors", title: "Competitor comparison", detail: "Three competitors, same questions", at: "2026-12-17T04:55:00Z", status: "COMPLETED" },
    { id: "act_crawl", area: "website", title: "Site crawl", detail: "412 of 486 known pages checked", at: CRAWLED_AT, status: "PARTIAL" },
    scope.market === "DE"
      ? { id: "act_links", area: "backlinks", title: "Link import", detail: "Germany is not covered by this source", at: LINKS_AT, status: "FAILED" }
      : { id: "act_links", area: "backlinks", title: "Link import", detail: "Dataset dated Dec 14", at: LINKS_AT, status: "COMPLETED" },
  ];
  return items.sort((a, b) => b.at.localeCompare(a.at));
}

const WITHDRAWN: Activity[] = [
  { id: "act_grant", area: "ai-search", title: "Source grant withdrawn", detail: "Collection stopped and earlier results were hidden", at: "2026-12-11T10:20:00Z", status: "BLOCKED" },
];

function sources(scope: Scope, ai: AiSearchReady | null): Source[] {
  const none = { status: "NOT_CONNECTED", updatedAt: null, coverage: "Nothing collected" } as const;
  const engines = scopeCatalog(scope).surfaces.map((surface): Source => {
    const base = { id: surface.id, name: surface.label, feeds: ["ai-search", "competitors"] as Source["feeds"] };
    if (!ai) return { ...base, status: "RIGHTS_BLOCKED", updatedAt: null, coverage: "Grant withdrawn" };
    if (surface.availability === "RIGHTS_BLOCKED") return { ...base, status: "RIGHTS_BLOCKED", updatedAt: null, coverage: surface.reason };
    if (surface.availability === "UNSUPPORTED") return { ...base, ...none, coverage: surface.reason };
    const segment = ai.segments.find((s) => s.surfaceId === surface.id);
    return {
      ...base,
      status: "PARTIAL",
      updatedAt: ai.meta.lastBatchAt,
      coverage: segment ? `${Math.round((segment.valid / segment.planned) * 100)}% of planned answers` : "Hidden by the Engine filter",
    };
  });
  const connected = (status: Source["status"], updatedAt: string, coverage: string) => (ai ? { status, updatedAt, coverage } : none);
  return [
    ...engines,
    { id: "gsc", name: "Google Search Console", feeds: ["search"], ...connected("PARTIAL", SEARCH_AT, "Top queries only, two days late") },
    { id: "crawl", name: "Site crawl", feeds: ["website"], ...connected("PARTIAL", CRAWLED_AT, "412 of 486 known pages") },
    { id: "logs", name: "Server logs", feeds: ["website"], ...connected("PARTIAL", LOGS_AT, "Verified agents only, gaps possible") },
    {
      id: "links",
      name: "Example link dataset",
      feeds: ["backlinks"],
      ...(ai && scope.market === "DE" ? { ...none, coverage: "Does not cover Germany" } : connected("REPORTING", LINKS_AT, "One source, not complete")),
    },
    { id: "publisher", name: "Publisher AI reports", feeds: ["ai-search"], ...none },
  ];
}
