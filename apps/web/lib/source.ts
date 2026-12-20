import { z } from "zod";
import type { Tone } from "./status";
import { WORKSPACE_IDS } from "./workspaces";

export const SOURCE_STATUSES = ["REPORTING", "PARTIAL", "RIGHTS_BLOCKED", "NOT_CONNECTED"] as const;
export type SourceStatus = (typeof SOURCE_STATUSES)[number];

export const SOURCE_STATUS: Record<SourceStatus, { label: string; tone: Tone }> = {
  REPORTING: { label: "Reporting", tone: "positive" },
  PARTIAL: { label: "Partial", tone: "caution" },
  RIGHTS_BLOCKED: { label: "Rights blocked", tone: "critical" },
  NOT_CONNECTED: { label: "Not connected", tone: "neutral" },
};

/** One data source and how far it reaches. Every workspace uses this shape. */
export const sourceSchema = z
  .object({
    id: z.string(),
    name: z.string(),
    feeds: z.array(z.enum(WORKSPACE_IDS)).min(1),
    status: z.enum(SOURCE_STATUSES),
    coverage: z.string().min(1),
    /** Null when nothing has been collected. */
    updatedAt: z.string().nullable(),
  })
  .refine((s) => (s.status === "REPORTING" || s.status === "PARTIAL") === (s.updatedAt !== null), {
    message: "Only a source that reports data has an update time",
  });
export type Source = z.infer<typeof sourceSchema>;
