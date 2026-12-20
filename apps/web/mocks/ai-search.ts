import { RECOMMENDATIONS } from "./recommendations";
import { DEFAULT_SCOPE, scopeCatalog } from "./scope";
import type { Scope, SurfaceId } from "@/lib/scope";

/**
 * Synthetic AI Search responses. This file stands in for the reporting service
 * until it exists. Every number is invented, deterministic and internally
 * consistent: totals are sums of the buckets, and rates are numerator over
 * denominator.
 */
const AS_OF = "2026-12-17T06:00:00Z";
const DAY = 86_400_000;

interface SurfaceProfile {
  planned: number; // per day
  validShare: number;
  partialShare: number;
  mention: number;
  citation: number;
  recommendation: number;
}

const PROFILES: Record<string, Partial<Record<SurfaceId, SurfaceProfile>>> = {
  US: {
    "chatgpt-search": { planned: 60, validShare: 0.885, partialShare: 0.05, mention: 0.58, citation: 0.29, recommendation: 0.19 },
    "gemini-app": { planned: 44, validShare: 0.8, partialShare: 0.08, mention: 0.49, citation: 0.23, recommendation: 0.14 },
    "google-ai-mode": { planned: 18, validShare: 0, partialShare: 0, mention: 0, citation: 0, recommendation: 0 },
    "copilot-api": { planned: 30, validShare: 0.93, partialShare: 0.02, mention: 0.46, citation: 0.35, recommendation: 0.16 },
  },
  GB: {
    "chatgpt-search": { planned: 36, validShare: 0.87, partialShare: 0.05, mention: 0.44, citation: 0.21, recommendation: 0.13 },
    "gemini-app": { planned: 26, validShare: 0.79, partialShare: 0.09, mention: 0.39, citation: 0.18, recommendation: 0.11 },
    "copilot-api": { planned: 18, validShare: 0.92, partialShare: 0.03, mention: 0.37, citation: 0.26, recommendation: 0.12 },
  },
  DE: {
    "chatgpt-search": { planned: 40, validShare: 0.9, partialShare: 0.04, mention: 0.36, citation: 0.24, recommendation: 0.1 },
    "gemini-app": { planned: 32, validShare: 0.86, partialShare: 0.06, mention: 0.33, citation: 0.2, recommendation: 0.08 },
    "copilot-api": { planned: 16, validShare: 0.94, partialShare: 0.02, mention: 0.31, citation: 0.28, recommendation: 0.09 },
  },
};

/** Effective sample after allowing for repeated, related questions. */
const EFFECTIVE: Record<string, Record<Scope["period"], number>> = {
  US: { "7d": 41, "28d": 88, "12w": 96 },
  GB: { "7d": 24, "28d": 64, "12w": 78 },
  DE: { "7d": 47, "28d": 121, "12w": 143 },
};

export const PERIODS: Record<Scope["period"], { buckets: number; days: number; bucket: "day" | "week" }> = {
  "7d": { buckets: 7, days: 1, bucket: "day" },
  "28d": { buckets: 28, days: 1, bucket: "day" },
  "12w": { buckets: 12, days: 7, bucket: "week" },
};

/** Smooth, repeatable variation between -1 and 1. */
export const wobble = (i: number, seed: number) =>
  (Math.sin(i * 0.9 + seed) + Math.sin(i * 0.37 + seed * 2.1) + Math.sin(i * 2.3 + seed * 0.7) * 0.6) / 2.6;

export const bucketDate = (index: number, period: Scope["period"]) => {
  const { buckets, days } = PERIODS[period];
  const end = Date.parse("2026-12-16T00:00:00Z");
  return new Date(end - (buckets - 1 - index) * days * DAY).toISOString();
};

/** Days are counted from the first day of the 28-day view. The longest view starts 56 days earlier. */
export const FIRST_DAY = -56;
export const LAST_DAY = 27;
export const dayDate = (day: number) => new Date(Date.parse("2026-12-16T00:00:00Z") - (LAST_DAY - day) * DAY).toISOString();

/** Gemini captures failed on these days, so the trend has a real gap. */
const OUTAGE = [11, 12, 13, 25];

/** Invented mention rates, as a share of the brand's own. */
const COMPETITOR_SHARE = { cmp_a: 1.12, cmp_b: 0.86, cmp_c: 0.57 };
export type CompetitorId = keyof typeof COMPETITOR_SHARE;

export interface DayCounts extends Record<CompetitorId, number> {
  planned: number;
  valid: number;
  partial: number;
  mention: number;
  citation: number;
  recommendation: number;
}

function dayCounts(id: SurfaceId, profile: SurfaceProfile, seed: number, blocked: boolean, day: number): DayCounts {
  const { planned } = profile;
  if (blocked || (id === "gemini-app" && OUTAGE.includes(day))) {
    return { planned, valid: 0, partial: 0, mention: 0, citation: 0, recommendation: 0, cmp_a: 0, cmp_b: 0, cmp_c: 0 };
  }
  const valid = Math.round(planned * (profile.validShare + wobble(day, seed) * 0.03));
  const drift = Math.max(-0.04, (day / 28 - 0.5) * 0.05);
  const rate = (base: number, k: number) => Math.round(valid * Math.max(0, base + drift + wobble(day, seed + k) * 0.05));
  const mention = rate(profile.mention, 1);
  const named = (competitor: CompetitorId) => Math.min(valid, Math.round(mention * COMPETITOR_SHARE[competitor]));
  return {
    planned,
    valid,
    partial: Math.min(Math.round(planned * profile.partialShare), planned - valid),
    mention,
    citation: Math.min(rate(profile.citation, 2), mention),
    recommendation: Math.min(rate(profile.recommendation, 3), mention),
    cmp_a: named("cmp_a"),
    cmp_b: named("cmp_b"),
    cmp_c: named("cmp_c"),
  };
}

/**
 * Daily counts for every engine in a market. Each period is a part of these
 * days, and the individual answers are built from them, so all totals agree.
 */
export function dailySurfaces(market: string) {
  const profiles = PROFILES[market] ?? PROFILES.US;
  return scopeCatalog({ organizationId: DEFAULT_SCOPE.organizationId, market }).surfaces.map((surface, index) => {
    const profile = profiles[surface.id];
    const blocked = surface.availability === "RIGHTS_BLOCKED";
    const seed = index + market.charCodeAt(0);
    return {
      surface,
      days: profile
        ? Array.from({ length: LAST_DAY - FIRST_DAY + 1 }, (_, i) => dayCounts(surface.id, profile, seed, blocked, i + FIRST_DAY))
        : null,
    };
  });
}

const add = (rows: DayCounts[], key: keyof DayCounts) => rows.reduce((total, row) => total + row[key], 0);

function inPeriod(all: DayCounts[], period: Scope["period"]) {
  const { buckets, days } = PERIODS[period];
  const recent = all.slice(-buckets * days);
  const rows = Array.from({ length: buckets }, (_, i) => {
    const part = recent.slice(i * days, (i + 1) * days);
    return Object.fromEntries((Object.keys(part[0]) as (keyof DayCounts)[]).map((key) => [key, add(part, key)])) as unknown as DayCounts;
  });
  return { rows, sum: (key: keyof DayCounts) => add(rows, key) };
}

/** Competitor mentions on exactly the answers behind the brand's own mention rate. */
export function competitorMentions(scope: Scope): DayCounts {
  const lead = scope.surface === "copilot-api" ? "F2" : "F1";
  const rows = dailySurfaces(scope.market)
    .filter(({ surface }) => surface.evidenceClass === lead && (scope.surface === "all" || scope.surface === surface.id))
    .flatMap(({ days }) => (days ? inPeriod(days, scope.period).rows : []));
  return Object.fromEntries((Object.keys(rows[0]) as (keyof DayCounts)[]).map((key) => [key, add(rows, key)])) as unknown as DayCounts;
}

const METRICS = {
  mention: ["mention-rate", "Observed mention rate", "Answers that name the brand, out of all eligible valid answers."],
  citation: ["citation-rate", "Observed citation rate", "Answers that cite a page the brand owns, out of all eligible valid answers."],
  recommendation: ["recommendation-rate", "Explicit recommendation rate", "Answers that recommend the brand, out of all eligible valid answers."],
} as const;

export function mockAiSearch(scope: Scope): unknown {
  const requestId = `req_syn_${scope.market.toLowerCase()}_${scope.period}_${scope.surface.replace(/-/g, "")}`;

  if (scope.organizationId !== "org_demo") {
    return {
      kind: "empty",
      title: "No observations in this workspace yet",
      reason:
        "A question cohort must be frozen and scheduled before evidence can be collected. Until then there is nothing to measure, which is not the same as having no visibility.",
      requestId,
    };
  }
  if (scope.brandId === "brand_example_home") {
    return {
      kind: "unavailable",
      status: "RIGHTS_BLOCKED",
      title: "Evidence for Example Home cannot be shown",
      reason:
        "The source grant for this brand has been withdrawn. Nothing was collected after the withdrawal, and earlier results are hidden.",
      requestId,
    };
  }

  const catalog = scopeCatalog(scope);
  const built = dailySurfaces(scope.market)
    .filter(({ surface }) => scope.surface === "all" || surface.id === scope.surface)
    .map(({ surface, days }) => ({ surface, data: days && inPeriod(days, scope.period) }));

  const segments = built.map(({ surface, data }) => {
    if (!data) {
      return {
        surfaceId: surface.id, label: surface.label, evidenceClass: surface.evidenceClass, status: "UNSUPPORTED",
        planned: 0, valid: 0, partial: 0, unavailable: 0, blocked: 0, reason: surface.reason,
      };
    }
    const planned = data.sum("planned");
    const valid = data.sum("valid");
    const partial = data.sum("partial");
    const blocked = surface.availability === "RIGHTS_BLOCKED" ? planned : 0;
    return {
      surfaceId: surface.id, label: surface.label, evidenceClass: surface.evidenceClass,
      status: blocked ? "RIGHTS_BLOCKED" : "PARTIAL",
      planned, valid, partial, blocked,
      unavailable: planned - valid - partial - blocked,
      reason: blocked ? `${surface.reason}. Nothing was collected.` : null,
    };
  });

  // The consumer class leads. F2 is only the headline when chosen on its own.
  const leadClass = scope.surface === "copilot-api" ? "F2" : "F1";
  const lead = built.filter((b) => b.surface.evidenceClass === leadClass);
  const total = (key: "planned" | "valid" | "mention" | "citation" | "recommendation") =>
    lead.reduce((n, b) => n + (b.data?.sum(key) ?? 0), 0);
  const planned = total("planned");
  const valid = total("valid");
  const coverage = valid / planned;
  const f2 = built.find((b) => b.surface.evidenceClass === "F2");
  const fullEffective = EFFECTIVE[scope.market][scope.period];
  const effective = scope.surface === "all" ? fullEffective : Math.round(fullEffective * 0.62);

  const coverageOk = coverage >= 0.75;
  const sampleOk = effective >= 100;
  const rules = [
    { id: "coverage", label: "Evidence coverage", observed: `${(coverage * 100).toFixed(0)}%`, required: "75%", position: coverage, threshold: 0.75, passed: coverageOk },
    { id: "sample", label: "Effective sample", observed: String(effective), required: "100", position: Math.min(1, effective / 150), threshold: 100 / 150, passed: sampleOk },
    { id: "release", label: "Score method approved", observed: "Not yet", required: "Release gate G2", position: null, threshold: null, passed: false },
  ];
  const reasons = [
    ...(leadClass === "F2" ? ["Grounded API answers do not count towards the consumer score"] : []),
    ...(coverageOk ? [] : ["Coverage is below the 75% proposed floor"]),
    ...(sampleOk ? [] : ["Too few independent questions"]),
    "The score method is not approved for release",
  ];

  const metric = (key: keyof typeof METRICS) => {
    const [id, name, definition] = METRICS[key];
    const numerator = total(key);
    return {
      id, name, definition, unit: "answers", evidenceClass: leadClass, version: "v1 (proposed)",
      status: "DESCRIPTIVE_ONLY", value: numerator / valid, numerator, denominator: valid, interval: null,
      note: "Describes the monitored question set only. No interval is shown because the interval method is not approved.",
    };
  };

  const trend = lead
    .filter((b) => b.data && b.surface.availability === "SUPPORTED")
    .map(({ surface, data }) => ({
      id: surface.id,
      label: surface.label,
      points: data!.rows.map((row, i) => ({
        date: bucketDate(i, scope.period),
        value: row.valid ? row.mention / row.valid : null,
        numerator: row.valid ? row.mention : null,
        denominator: row.valid || null,
        missingReason: row.valid ? null : "Provider error. No valid captures.",
      })),
    }));

  const { buckets, days, bucket } = PERIODS[scope.period];
  const gaps = scope.period === "28d" ? [17, 18] : scope.period === "7d" ? [2] : [];
  const marketSize = { US: 1, GB: 0.55, DE: 0.48 }[scope.market] ?? 1;
  const requestPoints = Array.from({ length: buckets }, (_, i) => {
    const missing = gaps.includes(i);
    const value = Math.round((1840 + i * (340 / buckets) + wobble(i, 5) * 290) * days * marketSize);
    return {
      date: bucketDate(i, scope.period),
      value: missing ? null : value,
      numerator: null, denominator: null,
      missingReason: missing ? "No logs were delivered." : null,
    };
  });
  const requestTotal = requestPoints.reduce((n, p) => n + (p.value ?? 0), 0);
  const periodDays = buckets * days;
  const referrals = Math.round(periodDays * 41 * marketSize);

  const blockedSegment = segments.find((s) => s.status === "RIGHTS_BLOCKED");
  const geminiGap = trend.find((t) => t.id === "gemini-app")?.points.filter((p) => p.value === null).length ?? 0;

  return {
    kind: "ready",
    status: "PARTIAL",
    meta: {
      synthetic: true, asOf: AS_OF, lastBatchAt: "2026-12-17T04:42:00Z",
      cohort: `${scope.market} category questions, version 3`,
      methodVersion: "DPI v1 (proposed)", parserVersion: "Interpreter v3", rightsSnapshot: "rgt_syn_0412",
      requestId, bucket,
    },
    dpi: {
      metric: {
        id: "discovery-presence-index", name: "Discovery Presence Index",
        definition: "A 0–100 index of mentions (25%), citations (30%) and recommendations (45%) across eligible answers. The weights are proposed and not yet validated.",
        unit: "eligible answers", evidenceClass: leadClass, version: "v1 (proposed)", status: "SUPPRESSED", reasons,
      },
      rules,
    },
    coverage: { evidenceClass: leadClass, ratio: coverage, valid, planned, floor: 0.75 },
    sample: {
      evidenceClass: leadClass, valid, effective,
      otherClass: leadClass === "F1" && f2?.data ? { evidenceClass: "F2", valid: f2.data.sum("valid") } : null,
      publisher: { status: "UNAVAILABLE", reason: "No publisher report is connected" },
    },
    actions: {
      awaitingReview: RECOMMENDATIONS.filter((c) => c.state === "Awaiting review").length,
      investigating: RECOMMENDATIONS.filter((c) => c.state === "Investigating").length,
      draft: RECOMMENDATIONS.filter((c) => c.state === "Draft").length,
    },
    segments,
    rail: [
      { id: "dpi", tone: "caution", title: "Score withheld", detail: `${reasons[0]}.`, href: "/ai-search/engines", action: "View coverage" },
      ...(blockedSegment
        ? [{ id: "blocked", tone: "critical", title: `${blockedSegment.label} is blocked`, detail: "There is no active source grant, so nothing was collected.", href: "/connections-rights", action: "View rights" }]
        : []),
      ...(geminiGap
        ? [{ id: "gap", tone: "caution", title: "Gaps in Gemini captures", detail: `${geminiGap} ${geminiGap === 1 ? "day has" : "days have"} no valid captures because of provider errors.`, href: "/observations", action: "View runs" }]
        : []),
      { id: "conflict", tone: "info", title: "Sources disagree on a product fact", detail: "Two publishers state different warranty terms.", href: "/authority-citations", action: "Compare sources" },
      { id: "grant", tone: "info", title: "A source grant expires on Jan 4", detail: "ChatGPT Search collection stops on that date unless it is renewed.", href: "/connections-rights", action: "View grant" },
    ],
    organic: { metrics: [metric("mention"), metric("citation"), metric("recommendation")], trend },
    sponsored: scope.market === "US" && leadClass === "F1"
      ? {
          id: "sponsored-presence", name: "Sponsored-unit presence", definition: "Answers with a labelled paid unit for the brand, out of answers where paid units can be captured.",
          unit: "paid-eligible answers", evidenceClass: "F1", version: "v1 (proposed)", status: "DESCRIPTIVE_ONLY",
          ...ratio(Math.round(valid * 0.18 * 0.043), Math.round(valid * 0.18)), interval: null,
          note: "Covers eligible captured sessions only. It does not measure the whole ad market.",
        }
      : {
          id: "sponsored-presence", name: "Sponsored-unit presence", definition: "Answers with a labelled paid unit for the brand, out of answers where paid units can be captured.",
          unit: "paid-eligible answers", evidenceClass: leadClass, version: "v1 (proposed)", status: "NOT_OBSERVED",
          reasons: ["Paid units cannot be captured in this scope. This does not mean there are no ads."],
        },
    commerce: {
      id: "shopping-card-share", name: "Shopping-card share", definition: "The brand's product cards, out of all classified product cards in eligible captures.",
      unit: "product cards", evidenceClass: leadClass, version: "v1 (proposed)",
      ...(leadClass === "F1"
        ? { status: "DESCRIPTIVE_ONLY", ...ratio(Math.round(valid * 0.31 * 0.117), Math.round(valid * 0.31)), interval: null, note: "A card shown in an answer is not an order." }
        : { status: "NOT_OBSERVED", reasons: ["This surface does not show product cards."] }),
    },
    firstParty: {
      requests: { id: "agent-requests", label: "Verified agent requests", points: requestPoints },
      requestTotal,
      missingPeriods: gaps.length,
      referrals: { id: "ai-referral-sessions", name: "AI referral sessions", unit: "sessions", observed: referrals, modeled: null, caveat: "Consented sessions on owned sites only." },
      conversions: { id: "attributed-conversions", name: "Attributed conversions", unit: "events", observed: Math.round(referrals * 0.028), modeled: Math.round(referrals * 0.009), caveat: "Last-click attribution. This does not show that AI answers caused the conversions." },
    },
    runs: segments
      .filter((s) => s.planned > 0)
      .flatMap((s, i) => {
        const perRun = Math.round(s.planned / (buckets * days));
        const gemini = s.surfaceId === "gemini-app";
        return [0, 1].map((n) => {
          const failed = gemini && n === 1;
          const runValid = s.blocked || failed ? 0 : Math.round((s.valid / s.planned) * perRun) - n;
          return {
            id: `run_${4182 - n * 8 - i}`, surface: s.label, evidenceClass: s.evidenceClass,
            finishedAt: new Date(Date.parse("2026-12-17T04:42:00Z") - (n * 24 * 60 + i * 23) * 60_000).toISOString(),
            planned: perRun, valid: runValid,
            status: s.blocked ? "RIGHTS_UNAVAILABLE" : failed ? "PROVIDER_ERROR" : "PARTIAL_CAPTURE",
            note: s.blocked ? "No source grant, so no captures were attempted" : failed ? "Provider returned errors" : `${perRun - runValid} captures incomplete or unavailable`,
          };
        });
      })
      .sort((a, b) => b.finishedAt.localeCompare(a.finishedAt)),
    regions: catalog.markets.map((m) => ({
      market: m.label, status: m.disabledReason ?? "Available", tone: m.disabledReason ? "neutral" : "positive",
    })),
  };
}

function ratio(numerator: number, denominator: number) {
  return { value: numerator / denominator, numerator, denominator };
}
