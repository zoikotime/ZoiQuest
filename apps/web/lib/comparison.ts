import { z } from "zod";
import { uiStatus } from "./metric";
import { WORKSPACE_IDS } from "./workspaces";

/** "previous", or the ID of a competitor in the brand context. */
export type CompareWith = string;
export const PREVIOUS: CompareWith = "previous";

const side = z.object({ label: z.string().min(1), value: z.number(), context: z.string().min(1) });

/** Two sides are only compared on a shared basis. Otherwise the reason is given. */
const comparisonSchema = z.discriminatedUnion("status", [
  z.object({
    status: z.literal("COMPARABLE"),
    measure: z.string().min(1),
    format: z.enum(["percent", "count", "points"]),
    current: side,
    other: side,
    /** What both sides share. */
    basis: z.string().min(1),
    caveat: z.string().min(1),
  }),
  z.object({
    status: z.literal("NOT_COMPARABLE"),
    measure: z.string().min(1),
    reason: uiStatus,
    explanation: z.string().min(1),
  }),
]);
export type Comparison = z.infer<typeof comparisonSchema>;

export const comparisonsSchema = z.discriminatedUnion("kind", [
  z.object({ kind: z.literal("ready"), comparisons: z.record(z.enum(WORKSPACE_IDS), comparisonSchema) }),
  z.object({ kind: z.literal("empty"), title: z.string(), reason: z.string(), requestId: z.string() }),
]);
export type Comparisons = z.infer<typeof comparisonsSchema>;
