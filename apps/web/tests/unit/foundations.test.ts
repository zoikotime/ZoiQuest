import { describe, expect, it } from "vitest";
import { overviewSchema } from "@/features/overview/schema";
import { brandContextSchema } from "@/lib/brand-context";
import { comparisonsSchema, PREVIOUS } from "@/lib/comparison";
import { evidenceListSchema, evidenceRecordSchema, evidenceResponseSchema, evidenceUrl, type EvidenceRecord } from "@/lib/evidence";
import { formatChange, formatFigure } from "@/lib/format";
import type { Scope } from "@/lib/scope";
import { sourceSchema } from "@/lib/source";
import { arrangeRows, facetValues, type Column } from "@/lib/table";
import { WORKSPACE_IDS } from "@/lib/workspaces";
import { brandContext } from "@/mocks/brand-context";
import { mockComparisons } from "@/mocks/comparison";
import { mockEvidence, mockEvidenceList } from "@/mocks/evidence";
import { INSIGHTS, mockOverview } from "@/mocks/overview";
import { RECOMMENDATIONS } from "@/mocks/recommendations";
import { changeScope, DEFAULT_SCOPE } from "@/mocks/scope";

const HOME = changeScope(DEFAULT_SCOPE, { brandId: "brand_example_home" });
const SAMPLE = changeScope(DEFAULT_SCOPE, { organizationId: "org_sample" });
const SCOPES = (["US", "GB", "DE"] as const).flatMap((market) =>
  (["7d", "28d", "12w"] as const).flatMap((period) =>
    (["all", "chatgpt-search", "copilot-api"] as const).map((surface) => changeScope(DEFAULT_SCOPE, { market, period, surface })),
  ),
);
const record = (id: string): EvidenceRecord => {
  const data = evidenceResponseSchema.parse(mockEvidence(DEFAULT_SCOPE, id));
  if (data.kind !== "ready") throw new Error(`Expected ${id}`);
  return data.record;
};
const listed = (scope: Scope) => {
  const data = evidenceListSchema.parse(mockEvidenceList(scope));
  if (data.kind !== "ready") throw new Error("Expected records");
  return data.records;
};
const ready = (scope: Scope) => {
  const data = overviewSchema.parse(mockOverview(scope));
  if (data.kind !== "ready") throw new Error("Expected data");
  return data;
};

describe("evidence records", () => {
  it("exist for every recommendation and agree with it", () => {
    for (const item of RECOMMENDATIONS) {
      const [first, ...rest] = item.evidenceIds.map(record);
      expect(first.count, item.id).toEqual({ value: item.evidenceCount, unit: item.evidenceUnit });
      expect(first.evidenceClass, item.id).toBe(item.evidenceClass);
      expect(first.sourceName, item.id).toBe(item.evidenceSource);
      for (const r of [first, ...rest]) expect(r.usedIn).toEqual(expect.arrayContaining([item.area, "content-optimization"]));
      if (first.access === "HIDDEN") throw new Error("A recommendation needs visible evidence");
      expect(first.counterEvidence, item.id).toBe(item.counterEvidence);
    }
  });
  it("exist for every shared finding, in both areas", () => {
    for (const { evidence } of Object.values(INSIGHTS).flat()) {
      for (const item of evidence) expect(record(item.evidenceId).usedIn).toEqual(expect.arrayContaining(evidence.map((e) => e.area)));
    }
  });
  it.each(SCOPES)("exist for every Overview finding in $market, $period, $surface", (scope) => {
    for (const { finding } of ready(scope).panels) if (finding) expect(record(finding.evidenceId)).toBeTruthy();
  });
  it("do not change with the page filters", () => {
    const other = changeScope(DEFAULT_SCOPE, { market: "DE", period: "7d", surface: "copilot-api" });
    expect(mockEvidence(other, "ev_warranty")).toEqual(mockEvidence(DEFAULT_SCOPE, "ev_warranty"));
  });
  it("link only to records that exist, in both directions", () => {
    for (const { id } of listed(DEFAULT_SCOPE)) {
      for (const link of record(id).related) expect(record(link.id).related.map((r) => r.id)).toContain(id);
    }
  });
  it("have source statuses", () => {
    for (const { id } of listed(DEFAULT_SCOPE)) expect(record(id).sources.length, id).toBeGreaterThan(0);
  });
  it("never send hidden content to the browser", () => {
    const hidden = record("ev_masked_source");
    expect(hidden.access).toBe("HIDDEN");
    for (const key of ["summary", "excerpt", "facts", "counterEvidence"]) expect(hidden).not.toHaveProperty(key);
    expect(evidenceRecordSchema.safeParse({ ...hidden, summary: "Leaked" }).success).toBe(false);
    const visible = record("ev_warranty");
    expect(evidenceRecordSchema.safeParse({ ...visible, hidden: [{ what: "x", reason: "y" }] }).success).toBe(false);
  });
  it("look the same when missing and when they belong to another tenant", () => {
    const other = mockEvidence(SAMPLE, "ev_warranty");
    expect(other.kind).toBe("empty");
    expect(other).toEqual(mockEvidence(SAMPLE, "ev_nothing"));
    expect(other).toEqual(mockEvidence(DEFAULT_SCOPE, "ev_nothing"));
    expect(mockEvidence({ organizationId: "org_sample", brandId: "brand_example" }, "ev_warranty").kind).toBe("empty");
  });
  it("are blocked after a grant is withdrawn", () => {
    expect(evidenceResponseSchema.parse(mockEvidence(HOME, "ev_warranty"))).toMatchObject({ kind: "unavailable", status: "RIGHTS_BLOCKED" });
    expect(mockEvidenceList(HOME).kind).toBe("unavailable");
    expect(mockEvidenceList(SAMPLE).kind).toBe("empty");
  });
  it("are listed for the current market and engine only", () => {
    const ids = (scope: Scope) => listed(scope).map((r) => r.id);
    expect(ids(DEFAULT_SCOPE)).toContain("ev_warranty");
    expect(ids(changeScope(DEFAULT_SCOPE, { market: "DE" }))).not.toContain("ev_warranty");
    expect(ids(changeScope(DEFAULT_SCOPE, { surface: "gemini-app" }))).not.toContain("ev_warranty");
    expect(ids(changeScope(DEFAULT_SCOPE, { surface: "gemini-app" }))).toContain("ev_agent_403");
  });
  it("keep the rest of the address when opened and closed", () => {
    const open = evidenceUrl("https://console.example/website?tab=1#top", "ev_warranty");
    expect(open).toBe("/website?tab=1&evidence=ev_warranty#top");
    expect(evidenceUrl(`https://console.example${open}`, null)).toBe("/website?tab=1#top");
  });
});

describe("sources", () => {
  it("only have an update time when they report data", () => {
    const base = { id: "x", name: "X", feeds: ["search"], coverage: "None" };
    expect(sourceSchema.safeParse({ ...base, status: "NOT_CONNECTED", updatedAt: "2026-12-17T00:00:00Z" }).success).toBe(false);
    expect(sourceSchema.safeParse({ ...base, status: "REPORTING", updatedAt: null }).success).toBe(false);
  });
});

describe("table", () => {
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

describe("comparisons", () => {
  const compare = (scope: Scope, to: string) => {
    const data = comparisonsSchema.parse(mockComparisons(scope, to));
    if (data.kind !== "ready") throw new Error("Expected comparisons");
    return data.comparisons;
  };

  it.each(SCOPES)("answer for every area in $market, $period, $surface", (scope) => {
    for (const to of [PREVIOUS, "cmp_a", "cmp_b", "cmp_c"]) expect(Object.keys(compare(scope, to)).sort()).toEqual([...WORKSPACE_IDS].sort());
  });
  it("refuse periods that do not cover the same questions", () => {
    expect(compare(DEFAULT_SCOPE, PREVIOUS)["ai-search"]).toMatchObject({ status: "NOT_COMPARABLE", reason: "NON_COMPARABLE" });
    expect(compare(changeScope(DEFAULT_SCOPE, { surface: "chatgpt-search" }), PREVIOUS)["ai-search"].status).toBe("COMPARABLE");
  });
  it("use the Overview's own figures", () => {
    const panels = ready(DEFAULT_SCOPE).panels;
    const value = (id: string) => {
      const { figure } = panels.find((p) => p.id === id)!;
      return figure.status === "MEASURED" ? figure.value : null;
    };
    expect(compare(DEFAULT_SCOPE, "cmp_a")["ai-search"]).toMatchObject({ current: { value: value("ai-search") } });
    expect(compare(DEFAULT_SCOPE, PREVIOUS).search).toMatchObject({ current: { value: value("search") } });
    expect(compare(DEFAULT_SCOPE, PREVIOUS).backlinks).toMatchObject({ current: { value: 318 }, other: { value: 313 } });
  });
  it("give no competitor figure where there is no right or source", () => {
    const { search, website, backlinks } = compare(DEFAULT_SCOPE, "cmp_a");
    for (const item of [search, website, backlinks]) expect(item.status).toBe("NOT_COMPARABLE");
  });
  it("give no figure for a brand without data or competitors", () => {
    for (const item of Object.values(compare(HOME, PREVIOUS))) expect(item.status).toBe("NOT_COMPARABLE");
    expect(comparisonsSchema.parse(mockComparisons(SAMPLE, PREVIOUS)).kind).toBe("empty");
    expect(compare(DEFAULT_SCOPE, "cmp_unknown")["ai-search"].status).toBe("NOT_COMPARABLE");
  });
  it("show signs and never a signed zero", () => {
    expect(formatChange(1200, "count")).toBe("+1,200");
    expect(formatChange(-5, "count")).toBe("−5");
    expect(formatChange(0, "count")).toBe("0");
    expect(formatChange(-0.0001, "percent")).toBe("0.0 pts");
    expect(formatFigure(0.5484, "percent")).toBe("54.8%");
  });
});

describe("brand context", () => {
  it("belongs to one brand in one organization", () => {
    expect(brandContextSchema.parse(brandContext(DEFAULT_SCOPE)).competitors).toHaveLength(3);
    expect(brandContext(HOME).competitors).toEqual([]);
    expect(brandContext(SAMPLE).brand.name).toBe("Sample Brand");
    expect(() => brandContext({ organizationId: "org_sample", brandId: "brand_example" })).toThrow();
  });
});
