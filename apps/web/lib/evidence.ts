import { z } from "zod";
import { evidenceClass, uiStatus } from "./metric";
import { sourceSchema } from "./source";
import { WORKSPACE_IDS } from "./workspaces";

const text = z.string().min(1);
const workspaceId = z.enum(WORKSPACE_IDS);

const base = z.object({
  id: z.string().regex(/^ev_[a-z0-9_]+$/),
  title: text,
  /** The workspace whose data this is. */
  area: workspaceId,
  /** Every workspace that relies on this record, including its own. */
  usedIn: z.array(workspaceId).min(1),
  sourceName: text,
  /** Null for data that is not an AI answer, a publisher total or a log. */
  evidenceClass: evidenceClass.nullable(),
  status: uiStatus,
  /** When the first and last item in the record were collected. */
  collected: z.object({ from: z.string(), to: z.string() }).nullable(),
  /** An empty list means the source is not split this way. */
  markets: z.array(z.string()),
  engines: z.array(z.string()),
  /** True when the record was built from answers that can be listed. */
  hasAnswers: z.boolean(),
  count: z.object({ value: z.number().int().nonnegative(), unit: text }).nullable(),
});

/** One line in an evidence table. */
export const evidenceSummarySchema = base.extend({ access: z.enum(["AVAILABLE", "PARTLY_HIDDEN", "HIDDEN"]) });
export type EvidenceSummary = z.infer<typeof evidenceSummarySchema>;

const hidden = z.object({ what: text, reason: text });
const related = z.object({ id: z.string(), title: text, relation: text });
const common = base.extend({
  limits: z.array(text).min(1),
  provenance: z.array(z.object({ step: text, detail: text })).min(1),
  related: z.array(related),
  sources: z.array(sourceSchema).min(1),
});
const content = {
  summary: text,
  excerpt: z.object({ label: text, text }).nullable(),
  facts: z.array(z.object({ term: text, value: text })),
  /** Required. "None found" must be said, and how it was looked for. */
  counterEvidence: text,
};

/**
 * One evidence record. Hidden content is never sent to the browser: a hidden
 * record has no content fields at all, only what was hidden and why.
 */
export const evidenceRecordSchema = z.discriminatedUnion("access", [
  common.extend({ access: z.literal("AVAILABLE"), ...content }).strict(),
  common.extend({ access: z.literal("PARTLY_HIDDEN"), ...content, hidden: z.array(hidden).min(1) }).strict(),
  common.extend({ access: z.literal("HIDDEN"), hidden: z.array(hidden).min(1) }).strict(),
]);
export type EvidenceRecord = z.infer<typeof evidenceRecordSchema>;

const stopped = [
  z.object({ kind: z.literal("empty"), title: text, reason: text, requestId: z.string() }),
  z.object({ kind: z.literal("unavailable"), status: uiStatus, title: text, reason: text, requestId: z.string() }),
] as const;
const meta = z.object({ synthetic: z.boolean(), requestId: z.string() });

export const evidenceResponseSchema = z.discriminatedUnion("kind", [
  z.object({ kind: z.literal("ready"), meta, record: evidenceRecordSchema }),
  ...stopped,
]);
export type EvidenceResponse = z.infer<typeof evidenceResponseSchema>;

export const evidenceListSchema = z.discriminatedUnion("kind", [
  z.object({ kind: z.literal("ready"), meta, records: z.array(evidenceSummarySchema) }),
  ...stopped,
]);
export type EvidenceList = z.infer<typeof evidenceListSchema>;

/** The open record is kept in the address, so it can be reached from any page. */
export const EVIDENCE_PARAM = "evidence";

export function evidenceUrl(href: string, id: string | null) {
  const url = new URL(href);
  if (id) url.searchParams.set(EVIDENCE_PARAM, id);
  else url.searchParams.delete(EVIDENCE_PARAM);
  return `${url.pathname}${url.search}${url.hash}`;
}

export const showEvidence = (id: string | null) => window.history.replaceState(null, "", evidenceUrl(window.location.href, id));
