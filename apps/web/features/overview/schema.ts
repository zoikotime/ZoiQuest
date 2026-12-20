import { z } from "zod";
import { evidenceClass, seriesSchema, uiStatus } from "@/lib/metric";
import { recommendationSchema } from "@/lib/recommendation";
import { WORKSPACE_IDS } from "@/lib/workspaces";

/**
 * Core overview contract: one panel for each core capability. The browser only
 * displays these results and never recomputes them.
 */
const workspaceId = z.enum(WORKSPACE_IDS);
const bucket = z.enum(["day", "week"]);
const count = z.number().int().nonnegative();

const figureSchema = z.discriminatedUnion("status", [
  z.object({
    status: z.literal("MEASURED"),
    value: z.number(),
    format: z.enum(["percent", "count", "points"]),
    /** Completes the figure, such as "1,277 of 2,329 answers". */
    context: z.string().min(1),
  }),
  z.object({ status: z.literal("NO_VALUE"), reason: uiStatus, explanation: z.string().min(1) }),
]);
export type Figure = z.infer<typeof figureSchema>;

const chartSchema = z.discriminatedUnion("kind", [
  z.object({
    kind: z.literal("trend"),
    title: z.string(),
    unit: z.enum(["percent", "count"]),
    bucket,
    series: z.array(seriesSchema).min(1),
  }),
  z.object({
    kind: z.literal("severity"),
    title: z.string(),
    total: z.number().int().positive(),
    parts: z.array(
      z.object({ id: z.enum(["critical", "major", "minor", "clear", "unchecked"]), label: z.string(), value: count }),
    ),
  }),
  z.object({
    kind: z.literal("gain-loss"),
    title: z.string(),
    bucket,
    points: z.array(z.object({ date: z.string(), gained: count, lost: count })),
  }),
  z.object({
    kind: z.literal("position"),
    title: z.string(),
    rows: z.array(
      z.object({
        name: z.string(),
        own: z.boolean(),
        value: z.number().min(0).max(1),
        numerator: count,
        denominator: z.number().int().positive(),
      }),
    ),
  }),
  z.object({
    kind: z.literal("types"),
    title: z.string(),
    rows: z.array(z.object({ label: z.string(), count })),
  }),
]);
export type CoreChart = z.infer<typeof chartSchema>;

const panelSchema = z
  .object({
    id: workspaceId,
    label: z.string(),
    definition: z.string(),
    /** Where the definition comes from, or that it is only proposed. */
    definitionStatus: z.string(),
    figure: figureSchema,
    source: z.string(),
    evidenceClass: evidenceClass.nullable(),
    period: z.string(),
    coverage: z.string(),
    /** Null when nothing has been collected. */
    updatedAt: z.string().nullable(),
    /** Scope filters that this source cannot apply. */
    ignoredFilters: z.array(z.enum(["Period", "Market", "Language", "Engine"])),
    chart: chartSchema.nullable(),
    finding: z.object({ title: z.string(), detail: z.string() }).nullable(),
  })
  .refine((p) => p.figure.status === "NO_VALUE" || (p.updatedAt !== null && p.chart !== null), {
    message: "A measured figure needs a capture time and a chart",
  });
export type CorePanel = z.infer<typeof panelSchema>;

const insightSchema = z
  .object({
    id: z.string(),
    title: z.string(),
    evidence: z.array(z.object({ area: workspaceId, text: z.string() })).min(2),
    caveat: z.string(),
  })
  .refine((i) => new Set(i.evidence.map((e) => e.area)).size >= 2, {
    message: "A cross-source finding needs evidence from two areas",
  });
export type Insight = z.infer<typeof insightSchema>;

const activitySchema = z.object({
  id: z.string(),
  area: workspaceId,
  title: z.string(),
  detail: z.string(),
  at: z.string(),
  status: z.enum(["COMPLETED", "PARTIAL", "FAILED", "BLOCKED"]),
});
export type Activity = z.infer<typeof activitySchema>;

const sourceSchema = z.object({
  id: z.string(),
  name: z.string(),
  feeds: z.array(workspaceId).min(1),
  status: z.enum(["REPORTING", "PARTIAL", "RIGHTS_BLOCKED", "NOT_CONNECTED"]),
  coverage: z.string(),
  updatedAt: z.string().nullable(),
});
export type Source = z.infer<typeof sourceSchema>;

export const overviewSchema = z.discriminatedUnion("kind", [
  z.object({
    kind: z.literal("ready"),
    meta: z.object({ synthetic: z.boolean(), asOf: z.string(), requestId: z.string() }),
    panels: z.array(panelSchema).length(WORKSPACE_IDS.length),
    insights: z.array(insightSchema),
    recommendations: z.array(recommendationSchema),
    rankingRule: z.string(),
    activity: z.array(activitySchema),
    sources: z.array(sourceSchema),
  }),
  z.object({ kind: z.literal("empty"), title: z.string(), reason: z.string(), requestId: z.string() }),
]);
export type Overview = z.infer<typeof overviewSchema>;
export type OverviewReady = Extract<Overview, { kind: "ready" }>;
