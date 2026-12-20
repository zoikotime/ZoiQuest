import { describe, expect, it } from "vitest";
import { linePath, niceScale } from "@/components/charts/time-series";
import { aiSearchSchema } from "@/features/ai-search/schema";
import { metricResultSchema } from "@/lib/metric";
import type { Period, SurfaceFilter } from "@/lib/scope";
import { DEFAULT_SCOPE } from "@/mocks/scope";
import { mockAiSearch } from "@/mocks/ai-search";

const ready = (change: Partial<typeof DEFAULT_SCOPE> = {}) => {
  const result = aiSearchSchema.parse(mockAiSearch({ ...DEFAULT_SCOPE, ...change }));
  if (result.kind !== "ready") throw new Error(`expected ready, got ${result.kind}`);
  return result;
};

const MARKETS = ["US", "GB", "DE"];
const PERIODS: Period[] = ["7d", "28d", "12w"];
const SURFACES: SurfaceFilter[] = ["all", "chatgpt-search", "gemini-app", "copilot-api"];
const SCOPES = MARKETS.flatMap((market) =>
  PERIODS.flatMap((period) => SURFACES.map((surface) => ({ market, period, surface }))),
);

describe("AI search data", () => {
  it.each(SCOPES)("adds up for $market $period $surface", (scope) => {
    const data = ready(scope);
    for (const s of data.segments) {
      expect(s.valid + s.partial + s.unavailable + s.blocked).toBe(s.planned);
    }
    const lead = data.segments.filter((s) => s.evidenceClass === data.coverage.evidenceClass);
    expect(lead.reduce((n, s) => n + s.valid, 0)).toBe(data.coverage.valid);
    expect(lead.reduce((n, s) => n + s.planned, 0)).toBe(data.coverage.planned);

    const mention = data.organic.metrics[0];
    if (!("value" in mention)) throw new Error("mention rate should have a value");
    expect(mention.denominator).toBe(data.coverage.valid);
    expect(mention.value).toBeCloseTo(mention.numerator / mention.denominator);
    const points = data.organic.trend.flatMap((s) => s.points);
    expect(points.reduce((n, p) => n + (p.numerator ?? 0), 0)).toBe(mention.numerator);
  });

  it("never publishes a score, because G2 has not been reached", () => {
    for (const scope of SCOPES) {
      const { metric } = ready(scope).dpi;
      expect(metric.status).toBe("SUPPRESSED");
      expect(metric).not.toHaveProperty("value");
    }
  });

  it("keeps F2 out of the consumer figures", () => {
    const data = ready();
    const f1 = data.segments.filter((s) => s.evidenceClass === "F1");
    expect(data.sample.valid).toBe(f1.reduce((n, s) => n + s.valid, 0));
    expect(data.sample.otherClass?.evidenceClass).toBe("F2");
  });

  it("reports blocked surfaces as blocked, with nothing collected", () => {
    const blocked = ready().segments.find((s) => s.surfaceId === "google-ai-mode");
    expect(blocked).toMatchObject({ status: "RIGHTS_BLOCKED", valid: 0, partial: 0 });
    expect(blocked?.blocked).toBe(blocked?.planned);
  });

  it("gives every missing point a reason instead of a zero", () => {
    const data = ready();
    const missing = [...data.organic.trend.flatMap((s) => s.points), ...data.firstParty.requests.points].filter(
      (p) => p.value === null,
    );
    expect(missing.length).toBeGreaterThan(0);
    for (const point of missing) expect(point.missingReason).toBeTruthy();
  });
});

describe("metric contract", () => {
  const base = { id: "mention-rate", name: "n", definition: "d", unit: "answers", evidenceClass: "F1", version: "v1" };

  it("rejects a withheld metric without a reason", () => {
    expect(metricResultSchema.safeParse({ ...base, status: "SUPPRESSED", reasons: [] }).success).toBe(false);
  });
  it("rejects a value without a denominator", () => {
    expect(metricResultSchema.safeParse({ ...base, status: "PUBLISHED", value: 0 }).success).toBe(false);
  });
  it("drops a value sent with a withheld metric", () => {
    const parsed = metricResultSchema.parse({ ...base, status: "SUPPRESSED", reasons: ["r"], value: 0 });
    expect(parsed).not.toHaveProperty("value");
  });
});

describe("chart geometry", () => {
  it("breaks the line at a gap", () => {
    const path = linePath([1, 2, null, 3, 4], (i) => i, (v) => v);
    expect(path.match(/M/g)).toHaveLength(2);
  });
  it("covers the maximum with round steps", () => {
    for (const max of [0.58, 0.7, 1, 2180, 14_900]) {
      const { step, top } = niceScale(max);
      expect(top).toBeGreaterThanOrEqual(max);
      expect(top / step).toBeLessThanOrEqual(6);
    }
  });
});
