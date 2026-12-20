import type { Recommendation } from "@/lib/recommendation";

/** Stated beside every ranked list. Proposed, not an approved method. */
export const RANKING_RULE =
  "Ordered by evidence, then possible impact, urgency and effort. The inputs are shown and never combined into a score.";

const EVIDENCE = { Reviewed: 0, Mixed: 1, Low: 2 };
const HIGH_FIRST = { High: 0, Medium: 1, Low: 2 };
const LOW_FIRST = { Low: 0, Medium: 1, High: 2 };

/** Plain, repeatable ordering. No model is involved. */
export function rankRecommendations(items: Recommendation[]) {
  const key = ({ priority: p }: Recommendation) => [
    EVIDENCE[p.evidence],
    p.impact ? HIGH_FIRST[p.impact] : 3,
    HIGH_FIRST[p.urgency],
    LOW_FIRST[p.effort],
  ];
  return [...items].sort((a, b) => {
    const [x, y] = [key(a), key(b)];
    const i = x.findIndex((value, n) => value !== y[n]);
    return i < 0 ? a.id.localeCompare(b.id) : x[i] - y[i];
  });
}

/** Synthetic recommendations. Every list and count in the app uses this one set. */
export const RECOMMENDATIONS: Recommendation[] = rankRecommendations([
  {
    id: "opp_034", finding: "Verified agents receive 403 errors on product pages", area: "website", type: "Website", route: "A1", state: "Awaiting review",
    observed: "A firewall rule rejects verified retrieval agents on part of the product catalog.",
    alternative: "The errors could come from rate limiting rather than a fixed rule.",
    counterEvidence: "Requests to the same pages succeeded during two hours of the period.",
    evidenceIds: ["ev_agent_403", "ev_uncited_pages"],
    evidenceCount: 412, evidenceUnit: "requests", evidenceSource: "Server logs", evidenceClass: "L", caveat: "Excludes days with missing logs",
    priority: { evidence: "Reviewed", impact: "High", impactBasis: "AI agents cannot read 9 product pages", urgency: "High", effort: "Low", dependsOn: "Site owner approval" },
  },
  {
    id: "opp_031", finding: "Answers repeat an outdated warranty term", area: "ai-search", type: "AI visibility", route: "A1", state: "Awaiting review",
    observed: "Answers state a 12-month warranty. The approved brand record says 24 months.",
    alternative: "The page may have been corrected recently, with answers still using an older copy.",
    counterEvidence: "Five answers in the same period state the correct term.",
    evidenceIds: ["ev_warranty"],
    evidenceCount: 38, evidenceUnit: "answers", evidenceSource: "Captured answers", evidenceClass: "F1", caveat: "ChatGPT Search only",
    priority: { evidence: "Reviewed", impact: "Medium", impactBasis: "Buyers may see the wrong term", urgency: "High", effort: "Low", dependsOn: "Approved warranty record" },
  },
  {
    id: "opp_041", finding: "No page answers common setup questions", area: "search", type: "Search content", route: "A1", state: "Draft",
    observed: "The site appears for 31 setup queries, but no page is written for setup.",
    alternative: "The support site may cover setup under a different name.",
    counterEvidence: "Two support articles mention setup briefly.",
    evidenceIds: ["ev_setup_queries", "ev_setup_pages"],
    evidenceCount: 31, evidenceUnit: "queries", evidenceSource: "Search Console", evidenceClass: "P", caveat: "Top queries only",
    priority: { evidence: "Reviewed", impact: "Medium", impactBasis: "The site already appears, below position 20", urgency: "Medium", effort: "Medium", dependsOn: "Content owner" },
  },
  {
    id: "opp_036", finding: "Product feed and site prices do not match", area: "website", type: "Commerce", route: "A1", state: "Draft",
    observed: "Two products have a different price in the feed and on the site.",
    alternative: "A scheduled sale may not have reached the feed yet.",
    counterEvidence: "Prices for all other sampled products match.",
    evidenceIds: ["ev_prices"],
    evidenceCount: 2, evidenceUnit: "products", evidenceSource: "Product feed and site", evidenceClass: "L", caveat: "Sampled products only",
    priority: { evidence: "Reviewed", impact: null, impactBasis: "Only a sample was checked", urgency: "High", effort: "Low", dependsOn: "Feed owner" },
  },
  {
    id: "opp_043", finding: "Two review sites cite Competitor A but not the brand", area: "competitors", type: "AI visibility", route: "A2", state: "Opt-in needed",
    observed: "Two review sites are cited for Competitor A in 24 answers, and never for Example Brand.",
    alternative: "The reviews may predate the current product range.",
    counterEvidence: "One of the sites reviewed an older Example Brand product.",
    evidenceIds: ["ev_review_sites", "ev_review_links"],
    evidenceCount: 24, evidenceUnit: "answers", evidenceSource: "Captured answers", evidenceClass: "F1", caveat: "United States only",
    priority: { evidence: "Mixed", impact: "Medium", impactBasis: "Both sites are cited often", urgency: "Medium", effort: "High", dependsOn: "External action opt-in" },
  },
  {
    id: "opp_042", finding: "Links point to pages that no longer exist", area: "backlinks", type: "Links", route: "A1", state: "Draft",
    observed: "Six referring domains link to removed product pages.",
    alternative: "Some of the links may already be redirected for visitors in other regions.",
    counterEvidence: "One of the removed pages redirects correctly.",
    evidenceIds: ["ev_lost_pages"],
    evidenceCount: 6, evidenceUnit: "domains", evidenceSource: "Example link dataset", evidenceClass: null, caveat: "One link source only",
    priority: { evidence: "Mixed", impact: "Low", impactBasis: "Few visits arrive through these links", urgency: "Low", effort: "Low", dependsOn: "Redirect rules" },
  },
  {
    id: "opp_029", finding: "Publishers disagree on product compatibility", area: "ai-search", type: "AI visibility", route: "INVESTIGATE", state: "Investigating",
    observed: "Two frequently cited publishers give different compatibility lists.",
    alternative: "They may be describing different product generations.",
    counterEvidence: "The manufacturer page lists both generations without dates.",
    evidenceIds: ["ev_compatibility", "ev_masked_source"],
    evidenceCount: 17, evidenceUnit: "citations", evidenceSource: "Captured answers", evidenceClass: "F1", caveat: "Some sources are masked",
    priority: { evidence: "Mixed", impact: null, impactBasis: "The cause is not known yet", urgency: "Medium", effort: "Medium", dependsOn: "Source review" },
  },
  {
    id: "opp_038", finding: "Unclear change in Gemini mentions", area: "ai-search", type: "AI visibility", route: "INVESTIGATE", state: "Investigating",
    observed: "The mention rate looks different before and after the capture gap.",
    alternative: "Captures failed on several days, which may explain the change.",
    counterEvidence: "Questions captured on both sides of the gap show no clear change.",
    evidenceIds: ["ev_gemini_gap"],
    evidenceCount: 61, evidenceUnit: "answers", evidenceSource: "Captured answers", evidenceClass: "F1", caveat: "Not comparable across the gap",
    priority: { evidence: "Low", impact: null, impactBasis: "The change may not be real", urgency: "Low", effort: "Low", dependsOn: "A complete capture period" },
  },
]);
