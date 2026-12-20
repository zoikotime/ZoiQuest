import { z } from "zod";
import { evidenceClass, uiStatus } from "./metric";

const text = z.string().min(1);
const count = z.number().int().nonnegative();

/**
 * Filters for a list of answers. They are kept in the page address, so any
 * figure can link to exactly the answers behind it.
 */
export const ANSWER_FILTERS = {
  class: "Class",
  engine: "Engine",
  status: "Capture",
  brand: "Brand result",
  competitor: "Names competitor",
  order: "Brand named",
  name: "Name used",
  intent: "Intent",
  topic: "Topic",
  source: "Cites",
  page: "Cites page",
  question: "Question",
  record: "Evidence record",
} as const;
export type AnswerFilter = keyof typeof ANSWER_FILTERS;
export type AnswerFilters = Partial<Record<AnswerFilter, string>>;
export const ANSWER_FILTER_KEYS = Object.keys(ANSWER_FILTERS) as [AnswerFilter, ...AnswerFilter[]];

/** Filters on what an answer says. The others only choose which answers to look at. */
export const RESULT_FILTERS: AnswerFilter[] = ["brand", "competitor", "order", "name", "source", "page", "record"];

export interface AnswerQuery {
  filters: AnswerFilters;
  search: string;
  sort: "newest" | "oldest";
  /** Counted from 1. */
  page: number;
}
export const ANSWERS_PATH = "/ai-search/answers";
const PAGE_PARAM = "p";

export function answersHref(query: Partial<AnswerQuery>) {
  const params = new URLSearchParams();
  for (const key of ANSWER_FILTER_KEYS) {
    const value = query.filters?.[key];
    if (value) params.set(key, value);
  }
  if (query.search) params.set("search", query.search);
  if (query.sort === "oldest") params.set("sort", "oldest");
  if (query.page && query.page > 1) params.set(PAGE_PARAM, String(query.page));
  const search = params.toString();
  return search ? `${ANSWERS_PATH}?${search}` : ANSWERS_PATH;
}

/** The answers counted by a rate, such as the mention rate. */
export const rateHref = (evidenceClass: string, brand: "named" | "recommended" | "cited") =>
  answersHref({ filters: { class: evidenceClass, status: "complete", brand } });

export function readAnswerQuery(params: Pick<URLSearchParams, "get">): AnswerQuery {
  const page = Number(params.get(PAGE_PARAM));
  return {
    filters: Object.fromEntries(ANSWER_FILTER_KEYS.map((key) => [key, params.get(key)]).filter(([, value]) => value)),
    search: params.get("search") ?? "",
    sort: params.get("sort") === "oldest" ? "oldest" : "newest",
    page: Number.isInteger(page) && page > 0 ? page : 1,
  };
}

export const answerSummarySchema = z
  .object({
    id: z.string().regex(/^ans_[a-z0-9_]+$/),
    question: z.object({ id: z.string(), text }),
    engine: text,
    evidenceClass,
    capturedAt: z.string(),
    status: z.enum(["OBSERVED_PRESENT", "OBSERVED_ABSENT", "PARTIAL"]),
    /** Null for an incomplete capture: what it lacks is unknown, not absent. */
    result: z.object({ named: z.boolean(), recommended: z.boolean(), citesBrand: z.boolean(), citations: count }).nullable(),
  })
  .refine((a) => (a.status === "PARTIAL") === (a.result === null), { message: "Only an incomplete capture has no result" });
export type AnswerSummary = z.infer<typeof answerSummarySchema>;

const meta = z.object({ synthetic: z.boolean(), requestId: z.string() });
const stopped = [
  z.object({ kind: z.literal("empty"), title: text, reason: text, requestId: z.string() }),
  z.object({ kind: z.literal("unavailable"), status: uiStatus, title: text, reason: text, requestId: z.string() }),
] as const;

export const answersSchema = z.discriminatedUnion("kind", [
  z.object({
    kind: z.literal("ready"),
    meta,
    rows: z.array(answerSummarySchema),
    total: count,
    page: z.number().int().positive(),
    pageSize: z.number().int().positive(),
    /** The same answers as a rate. Null when evidence classes are mixed, or no result was asked for. */
    rate: z.object({ evidenceClass, numerator: count, denominator: z.number().int().positive() }).nullable(),
    choices: z.array(z.object({ key: z.enum(ANSWER_FILTER_KEYS), options: z.array(z.object({ value: z.string(), label: text })) })),
    /** Every filter in use, in words. */
    active: z.array(z.object({ key: z.enum(ANSWER_FILTER_KEYS), label: text, value: text })),
    /** Planned captures in this scope that produced no answer at all. */
    missing: z.object({ unavailable: count, blocked: count }),
  }),
  ...stopped,
]);
export type Answers = z.infer<typeof answersSchema>;
export type AnswersReady = Extract<Answers, { kind: "ready" }>;

/** A hidden source has no name, page or address in the data at all. */
const citationSchema = z.discriminatedUnion("access", [
  z.object({ access: z.literal("AVAILABLE"), n: count, title: text, domain: text, path: text, own: z.boolean() }).strict(),
  z.object({ access: z.literal("HIDDEN"), n: count, reason: text }).strict(),
]);
export type AnswerCitation = z.infer<typeof citationSchema>;

export const answerDetailSchema = z.object({
  summary: answerSummarySchema,
  market: text,
  language: text,
  /** A language tag, so screen readers pronounce the text correctly. */
  locale: text,
  intent: text,
  topic: text,
  /** The captured text in order. Labels sit beside the words and never change them. */
  segments: z.array(z.object({ text: z.string(), mark: z.enum(["BRAND", "COMPETITOR", "CITATION", "CLAIM"]).nullable() })),
  mentions: z.array(z.object({ name: text, own: z.boolean(), order: z.number().int().positive(), context: text })),
  citations: z.array(citationSchema),
  claims: z.array(z.object({ text, verdict: text, agrees: z.boolean() })),
  capture: z.array(z.object({ term: text, value: text })).min(1),
  limits: z.array(text).min(1),
  /** Evidence records built from this answer. */
  records: z.array(z.object({ id: z.string(), title: text })),
  /** The nearest other answers to the same question. */
  others: z.array(answerSummarySchema),
});
export type AnswerDetail = z.infer<typeof answerDetailSchema>;

export const answerResponseSchema = z.discriminatedUnion("kind", [
  z.object({ kind: z.literal("ready"), meta, answer: answerDetailSchema }),
  ...stopped,
]);
export type AnswerResponse = z.infer<typeof answerResponseSchema>;

/** One counted line. `filters` finds exactly `count` answers in the list. */
const line = {
  label: text,
  count,
  of: count,
  filters: z.partialRecord(z.enum(ANSWER_FILTER_KEYS), z.string()),
};
const lineSchema = z.object(line).refine((l) => l.count <= l.of, { message: "A part cannot be larger than its whole" });
export type CountLine = z.infer<typeof lineSchema>;

/** Counts over complete answers of one evidence class. */
export const analysisSchema = z.discriminatedUnion("kind", [
  z.object({
    kind: z.literal("ready"),
    meta,
    evidenceClass,
    engines: z.array(text).min(1),
    answers: z.number().int().positive(),
    mention: lineSchema,
    recommendation: lineSchema,
    citation: lineSchema,
    mentions: z.object({
      byEngine: z.array(lineSchema),
      byName: z.array(lineSchema),
      byOrder: z.array(lineSchema),
      byIntent: z.array(lineSchema),
      byTopic: z.array(lineSchema),
      brands: z.array(z.object({ ...line, own: z.boolean() })),
    }),
    citations: z.object({
      byEngine: z.array(lineSchema),
      pages: z.array(lineSchema),
      sources: z.array(z.object({ ...line, owner: z.enum(["BRAND", "OTHER", "HIDDEN"]) })),
      /** Answers that cite at least one source, of any kind. */
      withSource: count,
    }),
    questions: z.array(
      z.object({
        id: z.string(),
        text,
        intent: text,
        topic: text,
        answers: count,
        /** Null when the question has no complete answer. */
        result: z.object({ named: count, recommended: count, citesBrand: count }).nullable(),
        lastAnswerAt: z.string().nullable(),
      }),
    ),
    records: z.array(z.object({ id: z.string(), title: text })),
  }),
  ...stopped,
]);
export type Analysis = z.infer<typeof analysisSchema>;
export type AnalysisReady = Extract<Analysis, { kind: "ready" }>;
