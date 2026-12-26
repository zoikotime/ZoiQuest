import { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";
import { HealthCard, Kpi } from "@/features/website/crawl-view";
import type { ZqResult } from "@/features/website/hooks";
import { RecommendationCard } from "@/features/website/recommendations";
import type { Recommendation, Score } from "@/lib/website";

// Synthetic values. text() is what a screen reader gets: the words for sighted readers and the hidden ones.
const text = (html: string) => html.replace(/<[^>]+>/g, " ").replace(/\s+/g, " ").trim();
const read = <T>(result: Partial<ZqResult<T>>): ZqResult<T> => ({ data: undefined, error: null, isPending: false, isFetching: false, refetch: () => undefined, ...result });
const health = (query: ZqResult<Score>) => text(renderToStaticMarkup(createElement(HealthCard, { query, titles: new Map() })));
const indexable = (value: number | null, query: ZqResult<unknown>) => text(renderToStaticMarkup(createElement(Kpi, { label: "Indexable pages", value, query })));

const SCORE: Score = {
  crawlId: "c1", runId: 1, rulesetVersion: "1", state: "provisional", value: 98, withheldReason: null, method: "synthetic", coverage: "complete",
  judgedShare: 1, rulesCounted: 10, rulesWithIssues: 2, rulesLeftOut: {}, groups: [], topDeductions: [], unavailable: [],
};

describe("the report's figures while they are read", () => {
  it("says that a figure is loading, not that it is unknown", () => {
    const loading = read<Score>({ isPending: true, isFetching: true });
    expect(health(loading)).toContain("Loading the health score");
    expect(health(loading)).not.toContain("Not known");
    expect(indexable(null, loading)).toContain("Loading indexable pages");
    expect(indexable(null, loading)).not.toContain("Not known");
  });

  it("says that a figure could not be loaded, and offers to read the score again", () => {
    const failed = read<Score>({ error: new Error("The website service did not answer.") });
    expect(health(failed)).toContain("The health score could not be loaded.");
    expect(health(failed)).toContain("Try again");
    expect(health(failed)).not.toContain("Not known");
    expect(indexable(null, failed)).toContain("Could not be loaded");
    expect(indexable(null, failed)).not.toContain("Not known");
  });

  it("shows a figure once it is read, and a dash only when it really is unknown", () => {
    expect(health(read<Score>({ data: SCORE }))).toContain("98");
    expect(health(read<Score>({ data: { ...SCORE, value: null, withheldReason: "no_coverage" } }))).toContain("Not scored");
    expect(indexable(50, read({ data: {} }))).toContain("50");
    expect(indexable(null, read({ data: {} }))).toContain("Not known");
  });
});

describe("the pages a recommendation names", () => {
  const SHARED_TITLE: Recommendation = {
    priority: 1, ruleId: "meta.title_duplicate", group: "metadata", title: "Duplicate title", severity: "medium", confidence: "confirmed",
    affected: 3, findings: 1, newFindings: 0, judged: 10, affectedShare: 0.3, notChecked: 0, why: "Why.", how: "How.", detection: "Detection.", limits: "Limits.",
    examples: [{ findingId: 1, url: null, subject: "synthetic", pages: ["https://a.test/one", "https://a.test/two", "https://a.test/three"], pagesTotal: 3 }],
  };

  it("are links high enough to tap, also when several share one title", () => {
    const html = renderToStaticMarkup(createElement(RecommendationCard, { siteId: "s1", crawlId: "c1", r: SHARED_TITLE }));
    const links = html.match(/<a [^>]*>/g) ?? [];
    expect(links).toHaveLength(4); // the issue, then its three pages
    expect(links.filter((link) => !link.includes("min-h-6"))).toEqual([]);
  });
});
