import { describe, expect, it } from "vitest";
import { aiSearchSchema } from "@/features/ai-search/schema";
import { overviewSchema } from "@/features/overview/schema";
import {
  analysisSchema,
  answerResponseSchema,
  answersHref,
  answersSchema,
  readAnswerQuery,
  type AnswerFilters,
  type AnswerQuery,
  type CountLine,
} from "@/lib/answers";
import type { Scope } from "@/lib/scope";
import { mockAnalysis, mockAnswer, mockAnswers } from "@/mocks/ai-answers";
import { mockAiSearch } from "@/mocks/ai-search";
import { mockEvidenceList } from "@/mocks/evidence";
import { mockOverview } from "@/mocks/overview";
import { changeScope, DEFAULT_SCOPE } from "@/mocks/scope";

const query = (filters: AnswerFilters = {}, rest: Partial<AnswerQuery> = {}): AnswerQuery => ({ filters, search: "", sort: "newest", page: 1, ...rest });
const list = (scope: Scope, q = query()) => {
  const data = answersSchema.parse(mockAnswers(scope, q));
  if (data.kind !== "ready") throw new Error("Expected answers");
  return data;
};
const analysis = (scope: Scope) => {
  const data = analysisSchema.parse(mockAnalysis(scope));
  if (data.kind !== "ready") throw new Error("Expected counts");
  return data;
};
const answer = (id: string) => {
  const data = answerResponseSchema.parse(mockAnswer(DEFAULT_SCOPE, id));
  if (data.kind !== "ready") throw new Error(`Expected ${id}`);
  return data.answer;
};
const SCOPES = (["US", "GB", "DE"] as const).flatMap((market) =>
  (["7d", "28d", "12w"] as const).flatMap((period) =>
    (["all", "gemini-app", "copilot-api"] as const).map((surface) => changeScope(DEFAULT_SCOPE, { market, period, surface })),
  ),
);
const HOME = changeScope(DEFAULT_SCOPE, { brandId: "brand_example_home" });
const SAMPLE = changeScope(DEFAULT_SCOPE, { organizationId: "org_sample" });
const total = (values: number[]) => values.reduce((a, b) => a + b, 0);

describe("the answers behind a figure", () => {
  it.each(SCOPES)("match the AI Search rates in $market, $period, $surface", (scope) => {
    const ai = aiSearchSchema.parse(mockAiSearch(scope));
    if (ai.kind !== "ready") throw new Error("Expected data");
    const counts = analysis(scope);
    const lines = [counts.mention, counts.citation, counts.recommendation];
    ai.organic.metrics.forEach((metric, i) => {
      if (!("value" in metric)) throw new Error("Expected a value");
      const { numerator, denominator } = metric;
      expect(lines[i], metric.name).toMatchObject({ count: numerator, of: denominator });
      const found = list(scope, query(lines[i].filters));
      expect(found.total).toBe(numerator);
      expect(found.rate).toEqual({ evidenceClass: metric.evidenceClass, numerator, denominator });
    });
    const all = list(scope);
    expect(all.total + all.missing.unavailable + all.missing.blocked).toBe(total(ai.segments.map((s) => s.planned)));
  });
  it.each(SCOPES)("are found by every counted line in $market, $period, $surface", (scope) => {
    const { mentions: m, citations: c } = analysis(scope);
    const lines: CountLine[] = [m.byEngine, m.byName, m.byOrder, m.byIntent, m.byTopic, m.brands, c.byEngine, c.pages, c.sources].flat();
    for (const l of lines) expect(list(scope, query(l.filters)).total, l.label).toBe(l.count);
  });
  it("match the competitor comparison on the Overview", () => {
    const data = overviewSchema.parse(mockOverview(DEFAULT_SCOPE));
    const chart = data.kind === "ready" ? data.panels.find((p) => p.id === "competitors")!.chart : null;
    if (chart?.kind !== "position") throw new Error("Expected positions");
    expect(analysis(DEFAULT_SCOPE).mentions.brands.map((b) => [b.label, b.count, b.of])).toEqual(
      chart.rows.map((r) => [r.name, r.numerator, r.denominator]),
    );
  });
  it("match every evidence record that was built from answers", () => {
    const data = mockEvidenceList(DEFAULT_SCOPE);
    if (data.kind !== "ready") throw new Error("Expected records");
    const records = data.records.filter((r) => r.hasAnswers);
    expect(records.map((r) => r.id)).toEqual(["ev_warranty", "ev_review_sites", "ev_compatibility", "ev_gemini_gap"]);
    for (const r of records) expect(list(DEFAULT_SCOPE, query({ record: r.id })).total, r.id).toBe(r.count!.value);
    expect(list(DEFAULT_SCOPE, query({ source: "reviews-one.example" })).total).toBe(15);
    expect(list(DEFAULT_SCOPE, query({ source: "reviews-two.example", brand: "named" })).total).toBe(0);
  });
  it("add up for questions and breakdowns", () => {
    const { questions, mentions, mention, answers } = analysis(DEFAULT_SCOPE);
    expect(questions).toHaveLength(200);
    expect(total(questions.map((q) => q.answers))).toBe(answers);
    expect(total(questions.map((q) => q.result?.named ?? 0))).toBe(mention.count);
    for (const group of [mentions.byEngine, mentions.byName, mentions.byOrder, mentions.byIntent, mentions.byTopic]) {
      expect(total(group.map((l) => l.count))).toBe(mention.count);
    }
  });
  it("keep a shorter period inside a longer one", () => {
    const [week, month, quarter] = (["7d", "28d", "12w"] as const).map((period) => list({ ...DEFAULT_SCOPE, period }));
    expect(week.total).toBeLessThan(month.total);
    expect(month.total).toBeLessThan(quarter.total);
    expect(quarter.rows).toEqual(week.rows);
  });
});

describe("the answer list", () => {
  it("gives no rate across evidence classes, or when no result was asked for", () => {
    expect(list(DEFAULT_SCOPE, query({ brand: "named" })).rate).toBeNull();
    expect(list(DEFAULT_SCOPE, query({ class: "F1" })).rate).toBeNull();
  });
  it("claims nothing about incomplete answers", () => {
    const partial = list(DEFAULT_SCOPE, query({ status: "incomplete" }));
    expect(partial.total).toBeGreaterThan(0);
    for (const row of partial.rows) expect(row.result).toBeNull();
    for (const brand of ["named", "not_named"]) expect(list(DEFAULT_SCOPE, query({ status: "incomplete", brand })).total).toBe(0);
  });
  it("pages without gaps or repeats, and stops at the last page", () => {
    const pages = [1, 2, 3].map((page) => list(DEFAULT_SCOPE, query({ record: "ev_gemini_gap" }, { page })));
    expect(pages.map((p) => p.rows.length)).toEqual([25, 25, 11]);
    expect(new Set(pages.flatMap((p) => p.rows.map((r) => r.id))).size).toBe(61);
    expect(list(DEFAULT_SCOPE, query({ record: "ev_gemini_gap" }, { page: 99 })).page).toBe(3);
  });
  it("finds nothing for a value that does not exist, and says which", () => {
    expect(list(DEFAULT_SCOPE, query({ topic: "cars" }))).toMatchObject({ total: 0, active: [{ key: "topic", value: "cars" }] });
  });
  it("keeps every filter in the address", () => {
    const q = query({ brand: "named", class: "F1", name: "Example Co", page: "/guides/care" }, { search: "best & quiet", sort: "oldest", page: 3 });
    expect(readAnswerQuery(new URL(answersHref(q), "https://console.example").searchParams)).toEqual(q);
    expect(readAnswerQuery(new URLSearchParams("p=-4&sort=up"))).toEqual(query());
  });
});

describe("one answer", () => {
  const FILTERS: AnswerFilters[] = [{}, { brand: "named" }, { status: "incomplete" }, { record: "ev_warranty" }, { record: "ev_compatibility" }, { class: "F2" }];

  it("agrees with its line in the list", () => {
    for (const row of FILTERS.flatMap((filters) => list(DEFAULT_SCOPE, query(filters)).rows)) {
      const { summary, mentions, segments, citations } = answer(row.id);
      const marked = (...marks: (string | null)[]) => segments.filter((s) => marks.includes(s.mark)).map((s) => s.text);
      expect(summary).toEqual(row);
      expect(mentions.some((m) => m.own)).toBe(row.result?.named ?? false);
      expect(mentions.map((m) => m.name)).toEqual(marked("BRAND", "COMPETITOR"));
      expect(citations).toHaveLength(row.result?.citations ?? 0);
      expect(marked("CITATION")).toEqual(citations.map((c) => `[${c.n}]`));
    }
  });
  it("never sends the name of a hidden source", () => {
    const { total, rows } = list(DEFAULT_SCOPE, query({ source: "hidden" }));
    expect(total).toBe(8);
    for (const row of rows) {
      const masked = answer(row.id).citations.find((c) => c.access === "HIDDEN")!;
      expect(Object.keys(masked).sort()).toEqual(["access", "n", "reason"]);
    }
  });
  it("links back to the evidence built from it", () => {
    const [row] = list(DEFAULT_SCOPE, query({ record: "ev_warranty" })).rows;
    const { records, claims } = answer(row.id);
    expect(records).toEqual([{ id: "ev_warranty", title: "Answers that state a 12-month warranty" }]);
    expect(claims[0].agrees).toBe(false);
  });
  it("never cites the product pages that refuse AI agents", () => {
    for (const { label } of analysis(DEFAULT_SCOPE).citations.pages) expect(label).not.toMatch(/^\/products/);
  });
  it("is kept from other tenants, and hidden after a grant is withdrawn", () => {
    const { id } = list(DEFAULT_SCOPE).rows[0];
    expect(mockAnswer(SAMPLE, id)).toEqual(mockAnswer(DEFAULT_SCOPE, "ans_us_none"));
    expect(mockAnswer(DEFAULT_SCOPE, "nonsense").kind).toBe("empty");
    for (const data of [mockAnswer(HOME, id), mockAnswers(HOME, query()), mockAnalysis(HOME)]) expect(data.kind).toBe("unavailable");
    for (const data of [mockAnswers(SAMPLE, query()), mockAnalysis(SAMPLE)]) expect(data.kind).toBe("empty");
  });
});
