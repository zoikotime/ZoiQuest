import { z } from "zod";
import { evidenceClass, metricResultSchema, seriesSchema, uiStatus } from "@/lib/metric";
import { CAPTURE_STATUSES } from "@/lib/status";

/**
 * AI Search overview read-model contract. The browser validates every response against
 * this schema, and only displays results. It never recomputes a metric.
 */
const releaseRuleSchema = z.object({
  id: z.string(),
  label: z.string(),
  observed: z.string(),
  required: z.string(),
  /** Observed as a share of the requirement's scale, for the meter. */
  position: z.number().min(0).max(1).nullable(),
  threshold: z.number().min(0).max(1).nullable(),
  passed: z.boolean(),
});
export type ReleaseRule = z.infer<typeof releaseRuleSchema>;

const segmentSchema = z.object({
  surfaceId: z.string(),
  label: z.string(),
  evidenceClass,
  status: uiStatus,
  planned: z.number().int().nonnegative(),
  valid: z.number().int().nonnegative(),
  partial: z.number().int().nonnegative(),
  unavailable: z.number().int().nonnegative(),
  blocked: z.number().int().nonnegative(),
  reason: z.string().nullable(),
});
export type Segment = z.infer<typeof segmentSchema>;

const railItemSchema = z.object({
  id: z.string(),
  tone: z.enum(["critical", "caution", "info"]),
  title: z.string(),
  detail: z.string(),
  href: z.string(),
  action: z.string(),
});
export type RailItem = z.infer<typeof railItemSchema>;

const runSchema = z.object({
  id: z.string(),
  surface: z.string(),
  evidenceClass,
  finishedAt: z.string(),
  planned: z.number().int(),
  valid: z.number().int(),
  status: z.enum(CAPTURE_STATUSES),
  note: z.string(),
});
export type Run = z.infer<typeof runSchema>;

export const aiSearchSchema = z.discriminatedUnion("kind", [
  z.object({
    kind: z.literal("ready"),
    status: uiStatus,
    meta: z.object({
      synthetic: z.boolean(),
      asOf: z.string(),
      lastBatchAt: z.string(),
      cohort: z.string(),
      methodVersion: z.string(),
      parserVersion: z.string(),
      rightsSnapshot: z.string(),
      requestId: z.string(),
      bucket: z.enum(["day", "week"]),
    }),
    dpi: z.object({ metric: metricResultSchema, rules: z.array(releaseRuleSchema) }),
    coverage: z.object({
      evidenceClass,
      ratio: z.number().min(0).max(1),
      valid: z.number().int(),
      planned: z.number().int(),
      floor: z.number().min(0).max(1),
    }),
    sample: z.object({
      evidenceClass,
      valid: z.number().int(),
      effective: z.number().int(),
      otherClass: z.object({ evidenceClass, valid: z.number().int() }).nullable(),
      publisher: z.object({ status: uiStatus, reason: z.string() }),
    }),
    actions: z.object({ awaitingReview: z.number().int(), investigating: z.number().int(), draft: z.number().int() }),
    segments: z.array(segmentSchema),
    rail: z.array(railItemSchema),
    organic: z.object({ metrics: z.array(metricResultSchema), trend: z.array(seriesSchema) }),
    sponsored: metricResultSchema,
    commerce: metricResultSchema,
    firstParty: z.object({
      requests: seriesSchema,
      requestTotal: z.number().int(),
      missingPeriods: z.number().int(),
      referrals: metricCount(),
      conversions: metricCount(),
    }),
    runs: z.array(runSchema),
    regions: z.array(z.object({ market: z.string(), status: z.string(), tone: z.string() })),
  }),
  z.object({ kind: z.literal("empty"), title: z.string(), reason: z.string(), requestId: z.string() }),
  z.object({
    kind: z.literal("unavailable"),
    status: uiStatus,
    title: z.string(),
    reason: z.string(),
    requestId: z.string(),
  }),
]);

function metricCount() {
  return z.object({
    id: z.string(),
    name: z.string(),
    unit: z.string(),
    observed: z.number().int(),
    modeled: z.number().int().nullable(),
    caveat: z.string(),
  });
}

export type AiSearch = z.infer<typeof aiSearchSchema>;
export type AiSearchReady = Extract<AiSearch, { kind: "ready" }>;
