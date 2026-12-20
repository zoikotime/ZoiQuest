import { aiSearchSchema } from "@/features/ai-search/schema";
import type { EvidenceList, EvidenceRecord, EvidenceResponse, EvidenceSummary } from "@/lib/evidence";
import type { Scope, SurfaceId } from "@/lib/scope";
import type { EvidenceClass, UiStatus } from "@/lib/status";
import { WORKSPACE_IDS, type WorkspaceId } from "@/lib/workspaces";
import { mockAiSearch } from "./ai-search";
import { INSIGHTS } from "./overview";
import { RECOMMENDATIONS } from "./recommendations";
import { DEFAULT_SCOPE, scopeCatalog } from "./scope";
import { CRAWLED_AT, LINKS_AT, SEARCH_AT, sources } from "./sources";

/** Synthetic evidence records for Example Brand. Every page, quote and count is invented. */
interface Seed {
  id: string;
  title: string;
  area: WorkspaceId;
  sourceIds: string[];
  sourceName: string;
  evidenceClass: EvidenceClass | null;
  status: UiStatus;
  from: string;
  to: string;
  markets: string[];
  engines: SurfaceId[];
  count: { value: number; unit: string } | null;
  limits: string[];
  provenance: [step: string, detail: string][];
  related: [id: string, relation: string][];
  /** Absent when the record may not be shown at all. */
  content?: {
    summary: string;
    excerpt?: { label: string; text: string };
    facts: [term: string, value: string][];
    counterEvidence: string;
  };
  hidden?: { what: string; reason: string }[];
}

const ANSWERS = { sourceName: "Captured answers", evidenceClass: "F1", from: "2026-11-19T00:10:00Z", to: "2026-12-17T04:42:00Z" } as const;
const answerSteps = (checked: string): Seed["provenance"] => [
  ["Collected", "Scheduled captures of the category questions, version 3"],
  ["Read by", "Interpreter v3"],
  ["Checked", checked],
  ["Rights", "Synthetic source grant, snapshot rgt_syn_0412"],
];
const ONE_SESSION = "A captured answer shows one session. Other people may see a different answer.";

const SEEDS: Seed[] = [
  {
    id: "ev_agent_403", title: "403 responses to verified AI agents on product pages", area: "website",
    sourceIds: ["logs"], sourceName: "Server logs", evidenceClass: "L", status: "PARTIAL",
    from: "2026-11-19T02:14:00Z", to: "2026-12-17T05:31:00Z", markets: [], engines: [], count: { value: 412, unit: "requests" },
    limits: ["Days with missing logs are left out.", "Only agents whose identity was verified are counted."],
    provenance: [
      ["Collected", "Server log export from the site"],
      ["Read by", "Log parser v2"],
      ["Checked", "Agent identity confirmed by published address ranges"],
      ["Rights", "The customer's own first-party data"],
    ],
    related: [["ev_uncited_pages", "Same 9 pages, seen from AI answers"]],
    content: {
      summary: "Verified retrieval agents asked for 9 product pages and were refused 412 times.",
      excerpt: { label: "Example log line", text: "GET /products/kettle-2  403  retrieval agent, verified  rule: block-unknown-bots" },
      facts: [["Pages affected", "9"], ["Response", "403, refused by a firewall rule"], ["Agents affected", "3"]],
      counterEvidence: "Requests to the same pages succeeded during two hours of the period.",
    },
  },
  {
    id: "ev_uncited_pages", title: "Nine product pages not cited in monitored answers", area: "ai-search", ...ANSWERS,
    sourceIds: ["chatgpt-search", "gemini-app"], status: "OBSERVED_ABSENT", markets: ["US", "GB"], engines: ["chatgpt-search", "gemini-app"],
    count: { value: 0, unit: "citations" },
    limits: [ONE_SESSION, "Only complete, valid answers were searched. Missing captures are not counted as absent."],
    provenance: answerSteps("Every cited address compared with the 9 page addresses"),
    related: [["ev_agent_403", "Same 9 pages, seen from the server"]],
    content: {
      summary: "None of the 9 product pages that refuse AI agents was cited in a complete, valid answer.",
      facts: [["Pages searched for", "9"], ["Answers citing one of them", "0, from complete answers only"]],
      counterEvidence: "Two answers describe products from these pages, without citing a source.",
    },
  },
  {
    id: "ev_warranty", title: "Answers that state a 12-month warranty", area: "ai-search", ...ANSWERS,
    sourceIds: ["chatgpt-search"], status: "OBSERVED_PRESENT", markets: ["US"], engines: ["chatgpt-search"], count: { value: 38, unit: "answers" },
    limits: [ONE_SESSION, "ChatGPT Search only. Other engines were not checked for this term."],
    provenance: answerSteps("Compared with the approved brand record by a reviewer"),
    related: [],
    content: {
      summary: "Answers state a 12-month warranty. The approved brand record says 24 months.",
      excerpt: { label: "Synthetic answer text", text: "Example Brand is one of the options for this category. One source describes a 12-month warranty. [1]" },
      facts: [["Stated term", "12 months"], ["Approved term", "24 months"], ["Source cited most often", "publisher.example"]],
      counterEvidence: "Five answers in the same period state the correct term.",
    },
  },
  {
    id: "ev_setup_queries", title: "Setup queries where the site appears below position 20", area: "search",
    sourceIds: ["gsc"], sourceName: "Search Console", evidenceClass: "P", status: "PARTIAL",
    from: "2026-11-19T00:00:00Z", to: SEARCH_AT, markets: ["US"], engines: [], count: { value: 31, unit: "queries" },
    limits: ["Search Console reports top queries only.", "These are web searches. They say nothing about how often AI engines are asked."],
    provenance: [
      ["Collected", "Search Console import"],
      ["Read by", "Import v1, with no changes to the reported figures"],
      ["Checked", "Queries grouped by the word “setup” and close variants"],
      ["Rights", "The customer's own account"],
    ],
    related: [["ev_setup_pages", "What the site offers for the same need"]],
    content: {
      summary: "The site appears for 31 queries about setup, always below position 20.",
      facts: [["Example query", "example brand kettle setup"], ["Best average position", "21.4"]],
      counterEvidence: "Two support articles mention setup briefly.",
    },
  },
  {
    id: "ev_setup_pages", title: "No crawled page written for setup", area: "website",
    sourceIds: ["crawl"], sourceName: "Site crawl", evidenceClass: null, status: "PARTIAL",
    from: "2026-12-16T18:00:00Z", to: CRAWLED_AT, markets: [], engines: [], count: { value: 0, unit: "pages" },
    limits: ["74 known pages were not checked, so a setup page may exist among them."],
    provenance: [
      ["Collected", "Crawl of the verified site"],
      ["Read by", "Page reader v1, using titles and main headings"],
      ["Checked", "Automatic rule only. No person has reviewed it"],
      ["Rights", "The customer's own site"],
    ],
    related: [["ev_setup_queries", "Searches for the same need"]],
    content: {
      summary: "None of the 412 pages checked has setup as its main subject.",
      facts: [["Pages checked", "412 of 486 known pages"]],
      counterEvidence: "Two support articles mention setup in one paragraph each.",
    },
  },
  {
    id: "ev_prices", title: "Two products with different feed and site prices", area: "website",
    sourceIds: ["feed", "crawl"], sourceName: "Product feed and site", evidenceClass: "L", status: "PARTIAL",
    from: "2026-12-16T18:40:00Z", to: "2026-12-16T22:00:00Z", markets: ["US"], engines: [], count: { value: 2, unit: "products" },
    limits: ["Only a sample of products was compared.", "The feed and the site were read up to four hours apart."],
    provenance: [
      ["Collected", "Product feed file, and the same product pages from the crawl"],
      ["Read by", "Price comparison rule v1"],
      ["Checked", "Both prices read again by a second rule"],
      ["Rights", "The customer's own feed and site"],
    ],
    related: [],
    content: {
      summary: "Two sampled products have one price in the feed and another on the site.",
      facts: [["Kettle 2", "$49.00 in the feed, $45.00 on the site"], ["Toaster 4", "$39.00 in the feed, $42.00 on the site"]],
      counterEvidence: "Prices for all other sampled products match.",
    },
  },
  {
    id: "ev_review_sites", title: "Review sites cited for Competitor A only", area: "competitors", ...ANSWERS,
    sourceIds: ["chatgpt-search", "gemini-app"], status: "OBSERVED_PRESENT", markets: ["US"], engines: ["chatgpt-search", "gemini-app"], count: { value: 24, unit: "answers" },
    limits: [ONE_SESSION, "United States only.", "Being cited more often does not show that a product is better."],
    provenance: answerSteps("Brand and competitor names matched, then checked for similar names"),
    related: [["ev_review_links", "The same two sites, seen from link data"]],
    content: {
      summary: "Two review sites are cited for Competitor A in 24 answers, and never for Example Brand.",
      facts: [["reviews-one.example", "Cited in 15 answers"], ["reviews-two.example", "Cited in 9 answers"]],
      counterEvidence: "One of the sites reviewed an older Example Brand product.",
    },
  },
  {
    id: "ev_review_links", title: "No link found from the two review sites", area: "backlinks",
    sourceIds: ["links"], sourceName: "Example link dataset", evidenceClass: null, status: "PARTIAL",
    from: "2026-11-16T00:00:00Z", to: LINKS_AT, markets: ["US"], engines: [], count: { value: 0, unit: "links" },
    limits: ["No link source is complete. A link from these sites may exist without being found."],
    provenance: [
      ["Collected", "Link dataset dated Dec 14"],
      ["Read by", "Link import v1"],
      ["Checked", "Both site addresses looked up, including subdomains"],
      ["Rights", "Synthetic dataset. No provider is licensed"],
    ],
    related: [["ev_review_sites", "The same two sites, seen from AI answers"]],
    content: {
      summary: "Neither review site is among the 318 referring domains this source found.",
      facts: [["Domains searched", "318"]],
      counterEvidence: "None found. Only this one source was searched.",
    },
  },
  {
    id: "ev_lost_pages", title: "Links to removed product pages", area: "backlinks",
    sourceIds: ["links"], sourceName: "Example link dataset", evidenceClass: null, status: "PARTIAL",
    from: "2026-11-16T00:00:00Z", to: LINKS_AT, markets: ["US", "GB"], engines: [], count: { value: 6, unit: "domains" },
    limits: ["One link source only.", "The pages were requested from one region."],
    provenance: [
      ["Collected", "Link dataset dated Dec 14"],
      ["Read by", "Link import v1"],
      ["Checked", "Each linked page requested once, to see whether it still exists"],
      ["Rights", "Synthetic dataset. No provider is licensed"],
    ],
    related: [],
    content: {
      summary: "Six referring domains link to product pages that have been removed.",
      facts: [["Removed pages linked to", "4"], ["Response", "404, page not found"]],
      counterEvidence: "One of the removed pages redirects correctly.",
    },
  },
  {
    id: "ev_compatibility", title: "Two publishers give different compatibility lists", area: "ai-search", ...ANSWERS,
    sourceIds: ["chatgpt-search", "gemini-app"], status: "PARTIAL", markets: ["US"], engines: ["chatgpt-search", "gemini-app"], count: { value: 17, unit: "citations" },
    limits: [ONE_SESSION, "One of the two publishers cannot be shown."],
    provenance: answerSteps("Both lists compared by a reviewer. The cause is not known"),
    related: [["ev_masked_source", "The publisher that cannot be shown"]],
    content: {
      summary: "Two publishers that are cited often list different compatible products.",
      facts: [["publisher.example", "Lists 4 compatible products"], ["Second publisher", "Lists 6 compatible products"]],
      counterEvidence: "The manufacturer page lists both generations without dates.",
    },
    hidden: [{ what: "Name and address of the second publisher", reason: "The source grant does not allow it to be shown." }],
  },
  {
    id: "ev_masked_source", title: "Second publisher of a compatibility list", area: "ai-search", ...ANSWERS,
    sourceIds: ["gemini-app"], status: "RIGHTS_BLOCKED", markets: ["US"], engines: ["gemini-app"], count: null,
    limits: ["Only the fact that it was cited is known here."],
    provenance: [
      ["Collected", "The page itself was not collected"],
      ["Rights", "Synthetic source grant, snapshot rgt_syn_0412"],
    ],
    related: [["ev_compatibility", "The finding that uses this publisher"]],
    hidden: [
      { what: "Name and address of the publisher", reason: "The source grant does not allow them to be shown." },
      { what: "Text of the page", reason: "No license covers it, so it was not collected." },
    ],
  },
  {
    id: "ev_gemini_gap", title: "Gemini mentions before and after the capture gap", area: "ai-search", ...ANSWERS,
    sourceIds: ["gemini-app"], status: "NON_COMPARABLE", markets: ["US"], engines: ["gemini-app"], count: { value: 61, unit: "answers" },
    limits: [ONE_SESSION, "Captures failed on several days, so the two sides cover different questions."],
    provenance: answerSteps("Questions on both sides of the gap matched by a reviewer"),
    related: [],
    content: {
      summary: "The mention rate looks different before and after the gap, but the two sides are not the same questions.",
      facts: [["Cause of the gap", "Provider errors"], ["Answers reviewed", "61"]],
      counterEvidence: "Questions captured on both sides of the gap show no clear change.",
    },
  },
];

/** Every workspace that relies on a record, worked out from where it is used. */
function usedIn({ id, area }: Seed) {
  const areas = new Set<WorkspaceId>([area]);
  for (const item of RECOMMENDATIONS.filter((r) => r.evidenceIds.includes(id))) areas.add(item.area).add("content-optimization");
  for (const insight of Object.values(INSIGHTS).flat()) {
    if (insight.evidence.some((e) => e.evidenceId === id)) insight.evidence.forEach((e) => areas.add(e.area));
  }
  return WORKSPACE_IDS.filter((area) => areas.has(area));
}

function summarize(seed: Seed): EvidenceSummary {
  const { markets, surfaces } = scopeCatalog(DEFAULT_SCOPE);
  const { id, title, area, sourceName, evidenceClass, status, count } = seed;
  return {
    id, title, area, sourceName, evidenceClass, status, count,
    usedIn: usedIn(seed),
    hasAnswers: seed.sourceName === ANSWERS.sourceName && Boolean(count?.value),
    collected: seed.content ? { from: seed.from, to: seed.to } : null,
    markets: seed.markets.map((value) => markets.find((m) => m.value === value)!.label),
    engines: seed.engines.map((value) => surfaces.find((s) => s.id === value)!.label),
    access: !seed.content ? "HIDDEN" : seed.hidden ? "PARTLY_HIDDEN" : "AVAILABLE",
  };
}

/** The current state of the record's own sources, whatever the page filters are. */
function sourceStates(seed: Seed) {
  const scope = { ...DEFAULT_SCOPE, market: seed.markets[0] ?? DEFAULT_SCOPE.market };
  const answer = aiSearchSchema.parse(mockAiSearch(scope));
  return sources(scope, answer.kind === "ready" ? answer : null).filter((s) => seed.sourceIds.includes(s.id));
}

const requestId = "req_syn_evidence";

const BLOCKED = {
  kind: "unavailable",
  status: "RIGHTS_BLOCKED",
  title: "Evidence for Example Home cannot be shown",
  reason: "The source grant for this brand has been withdrawn, so its earlier evidence is hidden.",
  requestId,
} as const;

/**
 * One record. The answer is the same for an ID that does not exist and one
 * that belongs to somebody else, so nothing is revealed about other tenants.
 */
export function mockEvidence({ organizationId, brandId }: Pick<Scope, "organizationId" | "brandId">, id: string): EvidenceResponse {
  if (organizationId === "org_demo" && brandId === "brand_example_home") return BLOCKED;
  const seed = organizationId === "org_demo" && brandId === "brand_example" ? SEEDS.find((s) => s.id === id) : undefined;
  if (!seed) {
    return {
      kind: "empty",
      title: "This evidence record was not found",
      reason: "There is no record with this ID for the current organization and brand.",
      requestId,
    };
  }
  const { access, ...summary } = summarize(seed);
  const common = {
    ...summary,
    limits: seed.limits,
    provenance: seed.provenance.map(([step, detail]) => ({ step, detail })),
    related: seed.related.map(([relatedId, relation]) => ({ id: relatedId, relation, title: SEEDS.find((s) => s.id === relatedId)!.title })),
    sources: sourceStates(seed),
  };
  const content = seed.content && {
    summary: seed.content.summary,
    excerpt: seed.content.excerpt ?? null,
    facts: seed.content.facts.map(([term, value]) => ({ term, value })),
    counterEvidence: seed.content.counterEvidence,
  };
  const record = { ...common, ...content, access, ...(seed.hidden && { hidden: seed.hidden }) } as EvidenceRecord;
  return { kind: "ready", meta: { synthetic: true, requestId }, record };
}

/** Records for the current market. The Engine filter applies to AI answers only. */
export function mockEvidenceList(scope: Scope): EvidenceList {
  if (scope.organizationId === "org_demo" && scope.brandId === "brand_example_home") return BLOCKED;
  if (scope.organizationId !== "org_demo") {
    return { kind: "empty", title: "No evidence yet", reason: "Nothing has been collected for this organization.", requestId };
  }
  const records = SEEDS.filter(
    (s) =>
      (s.markets.length === 0 || s.markets.includes(scope.market)) &&
      (scope.surface === "all" || s.engines.length === 0 || s.engines.includes(scope.surface)),
  );
  return { kind: "ready", meta: { synthetic: true, requestId }, records: records.map(summarize) };
}
