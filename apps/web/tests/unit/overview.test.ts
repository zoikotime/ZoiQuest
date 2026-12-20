import { describe, expect, it } from "vitest";
import { aiSearchSchema } from "@/features/ai-search/schema";
import { overviewSchema, type OverviewReady } from "@/features/overview/schema";
import type { Scope } from "@/lib/scope";
import { WORKSPACE_IDS, type WorkspaceId } from "@/lib/workspaces";
import { mockAiSearch } from "@/mocks/ai-search";
import { mockOverview } from "@/mocks/overview";
import { rankRecommendations, RECOMMENDATIONS } from "@/mocks/recommendations";
import { changeScope, DEFAULT_SCOPE } from "@/mocks/scope";

const ready = (scope: Scope): OverviewReady => {
  const data = overviewSchema.parse(mockOverview(scope));
  if (data.kind !== "ready") throw new Error("Expected data");
  return data;
};
const panel = (data: OverviewReady, id: WorkspaceId) => data.panels.find((p) => p.id === id)!;
const SCOPES = (["US", "GB", "DE"] as const).flatMap((market) =>
  (["7d", "28d", "12w"] as const).map((period) => changeScope(DEFAULT_SCOPE, { market, period })),
);

describe("core overview", () => {
  it.each(SCOPES)("is complete for $market, $period", (scope) => {
    const data = ready(scope);
    expect(data.panels.map((p) => p.id)).toEqual([...WORKSPACE_IDS]);
    expect(data.meta.synthetic).toBe(true);
    const ai = aiSearchSchema.parse(mockAiSearch(scope));
    const { figure } = panel(data, "ai-search");
    if (ai.kind !== "ready" || figure.status !== "MEASURED") throw new Error("Expected data");
    expect(ai.organic.metrics[0]).toMatchObject({ value: figure.value });
  });
  it("gives no value where the link source has no coverage", () => {
    const { figure, chart } = panel(ready(changeScope(DEFAULT_SCOPE, { market: "DE" })), "backlinks");
    expect(figure).toMatchObject({ status: "NO_VALUE", reason: "UNSUPPORTED" });
    expect(chart).toBeNull();
  });
  it("keeps chart totals equal to the figures", () => {
    const data = ready(DEFAULT_SCOPE);
    const { chart } = panel(data, "website");
    if (chart?.kind !== "severity") throw new Error("Expected severity");
    expect(chart.parts.reduce((n, p) => n + p.value, 0)).toBe(chart.total);
    const types = panel(data, "content-optimization").chart;
    if (types?.kind !== "types") throw new Error("Expected types");
    expect(types.rows.reduce((n, r) => n + r.count, 0)).toBe(data.recommendations.length);
  });
  it("rejects a cross-source finding from a single area", () => {
    const data = ready(DEFAULT_SCOPE);
    const [first] = data.insights;
    const single = { ...first, evidence: [first.evidence[0], first.evidence[0]] };
    expect(overviewSchema.safeParse({ ...data, insights: [single] }).success).toBe(false);
  });
  it("shows no data for an organization that has collected none", () => {
    expect(overviewSchema.parse(mockOverview(changeScope(DEFAULT_SCOPE, { organizationId: "org_sample" }))).kind).toBe("empty");
  });
  it("ranks recommendations the same way whatever their input order", () => {
    expect(rankRecommendations([...RECOMMENDATIONS].reverse()).map((r) => r.id)).toEqual(RECOMMENDATIONS.map((r) => r.id));
  });
});
