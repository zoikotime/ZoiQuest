import { z } from "zod";
import { EVIDENCE_CLASSES, UI_STATUSES } from "./status";

export const evidenceClass = z.enum(EVIDENCE_CLASSES);
export const uiStatus = z.enum(UI_STATUSES);

const metricBase = z.object({
  id: z.string(),
  name: z.string(),
  definition: z.string(),
  unit: z.string(),
  evidenceClass,
  version: z.string(),
});

/** A metric either has a value with its denominator, or a status with reasons. */
export const metricResultSchema = z.discriminatedUnion("status", [
  metricBase.extend({
    status: z.enum(["PUBLISHED", "DESCRIPTIVE_ONLY"]),
    value: z.number(),
    numerator: z.number().int().nonnegative(),
    denominator: z.number().int().positive(),
    interval: z.tuple([z.number(), z.number()]).nullable(),
    note: z.string(),
  }),
  metricBase.extend({
    status: z.enum(["SUPPRESSED", "NOT_OBSERVED", "RIGHTS_INVALIDATED"]),
    reasons: z.array(z.string()).min(1),
  }),
]);
export type MetricResult = z.infer<typeof metricResultSchema>;

/** `value` is null when there is no observation. A reason is then required. */
const pointSchema = z
  .object({
    date: z.string(),
    value: z.number().nullable(),
    numerator: z.number().int().nullable(),
    denominator: z.number().int().nullable(),
    missingReason: z.string().nullable(),
  })
  .refine((p) => p.value !== null || p.missingReason !== null, {
    message: "A missing point needs a reason",
  });
export type Point = z.infer<typeof pointSchema>;

export const seriesSchema = z.object({ id: z.string(), label: z.string(), points: z.array(pointSchema) });
export type Series = z.infer<typeof seriesSchema>;
