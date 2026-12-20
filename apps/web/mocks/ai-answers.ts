import {
  ANSWER_FILTER_KEYS,
  ANSWER_FILTERS,
  RESULT_FILTERS,
  type Analysis,
  type AnswerCitation,
  type AnswerDetail,
  type AnswerFilter,
  type AnswerFilters,
  type AnswerQuery,
  type AnswerResponse,
  type Answers,
  type AnswerSummary,
  type CountLine,
} from "@/lib/answers";
import type { Scope, SurfaceCapability, SurfaceId } from "@/lib/scope";
import { dailySurfaces, dayDate, FIRST_DAY, LAST_DAY, PERIODS, type CompetitorId, type DayCounts } from "./ai-search";
import { brandContext } from "./brand-context";
import { mockEvidence, mockEvidenceList } from "./evidence";
import { INTENTS, QUESTIONS, TOPICS, type Question } from "./questions";
import { DEFAULT_SCOPE, scopeCatalog } from "./scope";

/**
 * Synthetic answers for Example Brand, one for each captured answer in the
 * daily counts. Every text, page and source is invented. Because the answers
 * are built from the counts, any figure leads to exactly its answers.
 */
const PAGE_SIZE = 25;
const requestId = "req_syn_answers";
const meta = { synthetic: true, requestId };
const HIDDEN = "hidden";
const COMPETITORS: CompetitorId[] = ["cmp_a", "cmp_b", "cmp_c"];
const { brand, competitors } = brandContext(DEFAULT_SCOPE);
const OWN_SITE = brand.domain!;
const competitorName = (id: string) => competitors.find((c) => c.id === id)?.name ?? id;

interface Answer {
  id: string;
  market: string;
  surface: SurfaceCapability;
  day: number;
  capturedAt: string;
  question: Question;
  complete: boolean;
  named: boolean;
  recommended: boolean;
  /** The brand page it cites. */
  page: string | null;
  competitors: CompetitorId[];
  nameUsed: string;
  /** The brand's place among the names in the answer, from 1. */
  order: number | null;
  /** Other sites it cites. */
  sources: string[];
  warranty: 12 | 24 | null;
  records: string[];
  seed: number;
}

/** Repeatable numbers that look unordered. */
function mix(...parts: number[]) {
  let h = 2166136261;
  for (const part of parts) {
    h = Math.imul(h ^ part, 0x5bd1e995);
    h ^= h >>> 15;
  }
  h = Math.imul(h, 0x27d4eb2d);
  return (h ^ (h >>> 13)) >>> 0;
}

/** A fixed shuffle of 0..size-1, so exactly `n` slots have a rank below `n`. */
function ranks(size: number, seed: number) {
  const rank = new Array<number>(size);
  Array.from({ length: size }, (_, slot) => ({ slot, key: mix(slot, seed) }))
    .sort((a, b) => a.key - b.key)
    .forEach(({ slot }, i) => (rank[slot] = i));
  return rank;
}

const OTHER_SITES = ["publisher.example", "guides.example", "forum.example", "magazine.example", "testlab.example"];
const OWN_PAGES = ["/guides/choosing", "/guides/care", "/support/warranty", "/about/materials", "/compare"];
const NAMES = [brand.name, brand.name, brand.name, brand.name, ...brand.otherNames];
const ENGINES: Record<SurfaceId, string> = { "chatgpt-search": "chatgpt", "gemini-app": "gemini", "google-ai-mode": "aimode", "copilot-api": "copilot" };

function answersOfDay(market: string, surface: SurfaceCapability, counts: DayCounts, day: number): Answer[] {
  const { valid, partial, planned, mention, citation, recommendation } = counts;
  const questions = QUESTIONS[market];
  const salt = mix(market.charCodeAt(0), Object.keys(ENGINES).indexOf(surface.id), day + 100);
  const brandRank = ranks(valid, salt);
  const rivalRanks = COMPETITORS.map((_, i) => ranks(valid, salt + i + 1));
  const date = dayDate(day);
  return Array.from({ length: valid + partial }, (_, slot): Answer => {
    const seed = mix(salt, slot);
    const complete = slot < valid;
    const named = complete && brandRank[slot] < mention;
    const rivals = complete ? COMPETITORS.filter((id, i) => rivalRanks[i][slot] < counts[id]) : [];
    const start = mix(seed, 3) % OTHER_SITES.length;
    return {
      id: `ans_${market.toLowerCase()}_${ENGINES[surface.id]}_${date.slice(0, 10).replace(/-/g, "")}_${String(slot + 1).padStart(2, "0")}`,
      market,
      surface,
      day,
      complete,
      named,
      seed,
      capturedAt: new Date(Date.parse(date) + Math.round(((slot + 0.5) / (valid + partial)) * 86_000) * 1000).toISOString(),
      question: questions[((day - FIRST_DAY) * planned + slot) % questions.length],
      // The last of the named answers are the recommendations, the first the citations.
      recommended: named && brandRank[slot] >= mention - recommendation,
      page: named && brandRank[slot] < citation ? OWN_PAGES[mix(seed, 5) % OWN_PAGES.length] : null,
      competitors: rivals,
      nameUsed: NAMES[mix(seed, 7) % NAMES.length],
      order: named ? (mix(seed, 11) % (rivals.length + 1)) + 1 : null,
      sources: complete ? OTHER_SITES.slice(start, start + (mix(seed, 13) % 3)) : [],
      warranty: null,
      records: [],
    };
  });
}

/** Ties answers to the evidence records that were built from them. */
function attachRecords(answers: Answer[]) {
  const recent = answers.filter((a) => a.complete && a.day >= 0).sort((a, b) => a.seed - b.seed);
  const free = (id: SurfaceId) => recent.filter((a) => a.surface.id === id && a.records.length === 0 && !a.warranty);
  const cite = (a: Answer, site: string) => (a.sources = [site, ...a.sources.filter((s) => s !== site)]);

  const chatgpt = free("chatgpt-search").filter((a) => a.named);
  chatgpt.slice(0, 38).forEach((a) => {
    a.warranty = 12;
    a.records.push("ev_warranty");
    cite(a, "publisher.example");
  });
  chatgpt.slice(38, 43).forEach((a) => (a.warranty = 24));

  [...free("chatgpt-search"), ...free("gemini-app")]
    .filter((a) => !a.named && a.competitors.includes("cmp_a"))
    .sort((a, b) => a.seed - b.seed)
    .slice(0, 24)
    .forEach((a, i) => {
      a.records.push("ev_review_sites");
      cite(a, i < 15 ? "reviews-one.example" : "reviews-two.example");
    });

  free("gemini-app")
    .filter((a) => a.day === 10 || a.day === 14)
    .slice(0, 61)
    .forEach((a) => a.records.push("ev_gemini_gap"));

  // Only Gemini answers cite the publisher that must stay hidden.
  for (const [group, site] of [[free("gemini-app").slice(0, 8), HIDDEN], [free("chatgpt-search").slice(0, 9), "publisher.example"]] as const) {
    group.forEach((a) => {
      a.records.push("ev_compatibility");
      cite(a, site);
    });
  }
}

const cache = new Map<string, Answer[]>();
function marketAnswers(market: string) {
  let answers = cache.get(market);
  if (!answers) {
    answers = dailySurfaces(market).flatMap(({ surface, days }) =>
      (days ?? []).flatMap((counts, i) => answersOfDay(market, surface, counts, i + FIRST_DAY)),
    );
    if (market === "US") attachRecords(answers);
    cache.set(market, answers);
  }
  return answers;
}

const periodDays = (period: Scope["period"]) => PERIODS[period].buckets * PERIODS[period].days;
const inEngine = (scope: Scope, id: SurfaceId) => scope.surface === "all" || scope.surface === id;
const inScope = (scope: Scope) =>
  marketAnswers(scope.market).filter((a) => a.day > LAST_DAY - periodDays(scope.period) && inEngine(scope, a.surface.id));

/** Nothing is returned for another tenant, or for a brand whose grant was withdrawn. */
function stopped({ organizationId, brandId }: Pick<Scope, "organizationId" | "brandId">) {
  if (organizationId === "org_demo" && brandId === brand.id) return null;
  if (organizationId === "org_demo" && brandId === "brand_example_home") {
    return {
      kind: "unavailable",
      status: "RIGHTS_BLOCKED",
      title: "Answers for Example Home cannot be shown",
      reason: "The source grant for this brand has been withdrawn, so its earlier answers are hidden.",
      requestId,
    } as const;
  }
  return {
    kind: "empty",
    title: "No answers yet",
    reason: "Nothing has been collected for this organization. That is not the same as having no visibility.",
    requestId,
  } as const;
}

const ORDERS: Record<string, string> = { "1": "First", "2": "Second", "3": "Third or later" };
const BRAND_RESULTS = { named: "Named", not_named: "Not named", recommended: "Recommended", cited: "Brand page cited" };
const CAPTURES = { complete: "Complete", incomplete: "Incomplete" };

/** The values one answer has for each filter. Nothing is claimed for an incomplete answer. */
const VALUES: Record<AnswerFilter, (a: Answer) => string[]> = {
  class: (a) => [a.surface.evidenceClass],
  engine: (a) => [a.surface.id],
  status: (a) => [a.complete ? "complete" : "incomplete"],
  brand: (a) => {
    if (!a.complete) return [];
    if (!a.named) return ["not_named"];
    return ["named", ...(a.recommended ? ["recommended"] : []), ...(a.page ? ["cited"] : [])];
  },
  competitor: (a) => a.competitors,
  order: (a) => (a.order ? [String(Math.min(a.order, 3))] : []),
  name: (a) => (a.named ? [a.nameUsed] : []),
  intent: (a) => [a.question.intent],
  topic: (a) => [a.question.topic.id],
  source: (a) => (a.page ? [OWN_SITE, ...a.sources] : a.sources),
  page: (a) => (a.page ? [a.page] : []),
  question: (a) => [a.question.id],
  record: (a) => a.records,
};

const matches = (a: Answer, filters: AnswerFilters) =>
  ANSWER_FILTER_KEYS.every((key) => {
    const value = filters[key];
    return !value || VALUES[key](a).includes(value);
  });

function choicesFor(scope: Scope): Partial<Record<AnswerFilter, Record<string, string>>> {
  // Engine is chosen in the scope, so it is not offered here a second time.
  return {
    brand: BRAND_RESULTS,
    ...(scope.surface === "all" && { class: { F1: "F1 Consumer interface", F2: "F2 Grounded API" } }),
    status: CAPTURES,
    intent: INTENTS,
    topic: Object.fromEntries(TOPICS.map((t) => [t.id, t.label])),
  };
}

function valueLabel(scope: Scope, key: AnswerFilter, value: string): string {
  switch (key) {
    case "question":
      return QUESTIONS[scope.market].find((q) => q.id === value)?.text ?? value;
    case "engine":
      return scopeCatalog(scope).surfaces.find((s) => s.id === value)?.label ?? value;
    case "competitor":
      return competitorName(value);
    case "order":
      return ORDERS[value] ?? value;
    case "source":
      return value === HIDDEN ? "A hidden source" : value;
    case "record": {
      const found = mockEvidence(scope, value);
      return found.kind === "ready" ? found.record.title : value;
    }
    default:
      return choicesFor({ ...scope, surface: "all" })[key]?.[value] ?? value;
  }
}

function summarize(a: Answer): AnswerSummary {
  return {
    id: a.id,
    question: { id: a.question.id, text: a.question.text },
    engine: a.surface.label,
    evidenceClass: a.surface.evidenceClass,
    capturedAt: a.capturedAt,
    status: !a.complete ? "PARTIAL" : a.named ? "OBSERVED_PRESENT" : "OBSERVED_ABSENT",
    result: a.complete
      ? { named: a.named, recommended: a.recommended, citesBrand: a.page !== null, citations: VALUES.source(a).length }
      : null,
  };
}

export function mockAnswers(scope: Scope, { filters, search, sort, page }: AnswerQuery): Answers {
  const none = stopped(scope);
  if (none) return none;
  const needle = search.trim().toLowerCase();
  const searched = inScope(scope).filter((a) => !needle || a.question.text.toLowerCase().includes(needle) || a.id.includes(needle));
  const found = searched
    .filter((a) => matches(a, filters))
    .sort((a, b) => (a.capturedAt.localeCompare(b.capturedAt) || a.id.localeCompare(b.id)) * (sort === "oldest" ? 1 : -1));

  const base: AnswerFilters = { ...filters };
  for (const key of RESULT_FILTERS) delete base[key];
  const whole = searched.filter((a) => a.complete && matches(a, base));
  const classes = [...new Set(whole.map((a) => a.surface.evidenceClass))];
  const asked = RESULT_FILTERS.some((key) => filters[key]);

  const missing = { unavailable: 0, blocked: 0 };
  for (const { surface, days } of dailySurfaces(scope.market)) {
    if (!days || !inEngine(scope, surface.id)) continue;
    const lost = days.slice(-periodDays(scope.period)).reduce((n, d) => n + d.planned - d.valid - d.partial, 0);
    missing[surface.availability === "RIGHTS_BLOCKED" ? "blocked" : "unavailable"] += lost;
  }

  const current = Math.min(page, Math.max(1, Math.ceil(found.length / PAGE_SIZE)));
  return {
    kind: "ready",
    meta,
    rows: found.slice((current - 1) * PAGE_SIZE, current * PAGE_SIZE).map(summarize),
    total: found.length,
    page: current,
    pageSize: PAGE_SIZE,
    rate: asked && classes.length === 1 ? { evidenceClass: classes[0], numerator: found.length, denominator: whole.length } : null,
    choices: Object.entries(choicesFor(scope)).map(([key, options]) => ({
      key: key as AnswerFilter,
      options: Object.entries(options).map(([value, label]) => ({ value, label })),
    })),
    active: ANSWER_FILTER_KEYS.flatMap((key) => {
      const value = filters[key];
      return value ? [{ key, label: ANSWER_FILTERS[key], value: valueLabel(scope, key, value) }] : [];
    }),
    missing,
  };
}

const PHRASES = {
  en: {
    intro: (topic: string) => `There is no single best choice of ${topic.toLowerCase()}. It depends on size, price and how often you use them.`,
    brand: [" is one of the options mentioned most often.", " is known for solid build quality.", " is a common mid-priced choice."],
    rival: [" is also worth a look.", " offers a similar range.", " is often compared on price."],
    recommended: " is a sensible first choice for most homes.",
    warranty: (months: number) => `It comes with a ${months}-month warranty.`,
    none: " Compare capacity, materials and repair options before choosing a brand.",
    own: " The maker's own site gives more detail.",
    other: " Other sites describe the main differences.",
  },
  de: {
    intro: (topic: string) => `Bei ${topic} gibt es keine beste Wahl für alle. Es kommt auf Größe, Preis und Nutzung an.`,
    brand: [" wird häufig genannt.", " ist für solide Verarbeitung bekannt.", " liegt im mittleren Preisbereich."],
    rival: [" ist ebenfalls einen Blick wert.", " bietet ein ähnliches Sortiment.", " wird oft beim Preis verglichen."],
    recommended: " ist für die meisten Haushalte eine gute erste Wahl.",
    warranty: (months: number) => `Die Garantie beträgt ${months} Monate.`,
    none: " Vergleichen Sie Größe, Material und Reparaturmöglichkeiten, bevor Sie sich entscheiden.",
    own: " Die Website des Herstellers nennt weitere Einzelheiten.",
    other: " Andere Websites beschreiben die wichtigsten Unterschiede.",
  },
};

/** The names in an answer, in the order they appear. */
function namesIn(a: Answer) {
  const names = a.competitors.map((id) => ({ own: false, name: competitorName(id) }));
  if (a.order) names.splice(a.order - 1, 0, { own: true, name: a.nameUsed });
  return names;
}

function citationsOf(a: Answer): AnswerCitation[] {
  const { id, label } = a.question.topic;
  return VALUES.source(a).map((domain, i): AnswerCitation => {
    const n = i + 1;
    if (domain === HIDDEN) return { access: "HIDDEN", n, reason: "The source grant does not allow this source to be shown." };
    if (domain === OWN_SITE) return { access: "AVAILABLE", n, domain, path: a.page!, own: true, title: `A page on ${brand.name}'s own site` };
    return domain.startsWith("reviews-")
      ? { access: "AVAILABLE", n, domain, path: "/competitor-a", own: false, title: "Review of Competitor A" }
      : { access: "AVAILABLE", n, domain, path: `/${id}`, own: false, title: `${label} compared` };
  });
}

function write(a: Answer, citations: AnswerCitation[]) {
  const out: AnswerDetail["segments"] = [];
  if (!a.complete) return out;
  const say = (text: string, mark: (typeof out)[number]["mark"] = null) => out.push({ text, mark });
  const german = a.market === "DE";
  const t = PHRASES[german ? "de" : "en"];
  const names = namesIn(a);
  say(t.intro(german ? a.question.topic.de : a.question.topic.label));
  if (names.length === 0) say(t.none);
  names.forEach(({ own, name }, i) => {
    say(" ");
    say(name, own ? "BRAND" : "COMPETITOR");
    say(own ? (a.recommended ? t.recommended : t.brand[mix(a.seed, 17) % 3]) : t.rival[mix(a.seed, 19, i) % 3]);
    if (own && a.warranty) {
      say(" ");
      say(t.warranty(a.warranty), "CLAIM");
    }
  });
  const isOwn = (c: AnswerCitation) => c.access === "AVAILABLE" && c.own;
  for (const [sentence, group] of [[t.own, citations.filter(isOwn)], [t.other, citations.filter((c) => !isOwn(c))]] as const) {
    if (group.length) say(sentence);
    group.forEach(({ n }) => {
      say(" ");
      say(`[${n}]`, "CITATION");
    });
  }
  return out;
}

/** One answer, whatever the page filters are. A missing one and another tenant's look the same. */
export function mockAnswer(scope: Pick<Scope, "organizationId" | "brandId">, id: string): AnswerResponse {
  const blocked = stopped(scope);
  if (blocked?.kind === "unavailable") return blocked;
  const market = id.split("_")[1]?.toUpperCase() ?? "";
  const known = !blocked && Object.hasOwn(QUESTIONS, market);
  const a = known ? marketAnswers(market).find((item) => item.id === id) : undefined;
  if (!a) {
    return { kind: "empty", title: "This answer was not found", reason: "There is no answer with this ID for the current organization and brand.", requestId };
  }
  const { markets, locales } = scopeCatalog({ organizationId: DEFAULT_SCOPE.organizationId, market });
  const citations = citationsOf(a);
  const others = marketAnswers(market)
    .filter((b) => b !== a && b.question.id === a.question.id)
    .sort((x, y) => Math.abs(x.day - a.day) - Math.abs(y.day - a.day) || x.id.localeCompare(y.id));
  return {
    kind: "ready",
    meta,
    answer: {
      summary: summarize(a),
      market: markets.find((m) => m.value === market)!.label,
      language: locales[0].label,
      locale: locales[0].value,
      intent: INTENTS[a.question.intent],
      topic: a.question.topic.label,
      segments: write(a, citations),
      mentions: namesIn(a).map(({ own, name }, i) => ({
        name,
        own,
        order: i + 1,
        context: own && a.recommended ? "Recommended" : "Mentioned as an option",
      })),
      citations,
      claims: a.warranty
        ? [
            {
              text: PHRASES.en.warranty(a.warranty),
              agrees: a.warranty === 24,
              verdict: a.warranty === 24 ? "Agrees with the approved brand record" : "Conflicts with the approved brand record, which says 24 months",
            },
          ]
        : [],
      capture: [
        { term: "Question set", value: `${market} category questions, version 3` },
        { term: "Read by", value: "Interpreter v3" },
        { term: "Rights", value: "Synthetic source grant, rgt_syn_0412" },
      ],
      limits: [
        "This is one session. Other people may see a different answer.",
        ...(a.surface.evidenceClass === "F2" ? ["It came from an API, and does not stand in for the consumer app."] : []),
        a.complete
          ? "Names, sources and claims were found automatically, and can be wrong."
          : "The capture is incomplete, so it counts in no rate. What it lacks is unknown, not absent.",
      ],
      records: a.records.map((record) => ({ id: record, title: valueLabel({ ...DEFAULT_SCOPE, market }, "record", record) })),
      others: others.slice(0, 5).map(summarize),
    },
  };
}

/** Counts for the Mentions, Citations and Questions pages, for one evidence class at a time. */
export function mockAnalysis(scope: Scope): Analysis {
  const none = stopped(scope);
  if (none) return none;
  const lead = scope.surface === "copilot-api" ? "F2" : "F1";
  const answers = inScope(scope).filter((a) => a.complete && a.surface.evidenceClass === lead);
  const line = (label: string, filters: AnswerFilters, within: AnswerFilters = {}): CountLine => {
    const whole = answers.filter((a) => matches(a, within));
    return {
      label,
      count: whole.filter((a) => matches(a, filters)).length,
      of: whole.length,
      filters: { class: lead, status: "complete", ...within, ...filters },
    };
  };
  const named = { brand: "named" };
  const surfaces = [...new Map(answers.map((a) => [a.surface.id, a.surface])).values()];
  const byEngine = (result: string) => surfaces.map((s) => line(s.label, { brand: result }, { engine: s.id }));
  const largest = <T extends CountLine>(lines: T[]) => lines.filter((l) => l.count > 0).sort((a, b) => b.count - a.count || a.label.localeCompare(b.label));
  const sites = [...new Set(answers.flatMap(VALUES.source))];
  const evidence = mockEvidenceList(scope);

  const byQuestion = new Map<string, Answer[]>();
  for (const a of answers) {
    const own = byQuestion.get(a.question.id);
    if (own) own.push(a);
    else byQuestion.set(a.question.id, [a]);
  }

  return {
    kind: "ready",
    meta,
    evidenceClass: lead,
    engines: surfaces.map((s) => s.label),
    answers: answers.length,
    mention: line("Observed mention rate", named),
    recommendation: line("Explicit recommendation rate", { brand: "recommended" }),
    citation: line("Observed citation rate", { brand: "cited" }),
    mentions: {
      byEngine: byEngine("named"),
      byName: [brand.name, ...brand.otherNames].map((name) => line(name, { name }, named)),
      byOrder: Object.entries(ORDERS).map(([order, label]) => line(label, { order }, named)),
      byIntent: Object.entries(INTENTS).map(([intent, label]) => line(label, named, { intent })),
      byTopic: TOPICS.map((topic) => line(topic.label, named, { topic: topic.id })),
      brands: largest([
        { ...line(brand.name, named), own: true },
        ...competitors.map((c) => ({ ...line(c.name, { competitor: c.id }), own: false })),
      ]),
    },
    citations: {
      byEngine: byEngine("cited"),
      pages: largest(OWN_PAGES.map((page) => line(page, { page }, { brand: "cited" }))),
      sources: largest(
        sites.map((source) => ({
          ...line(valueLabel(scope, "source", source), { source }),
          owner: source === HIDDEN ? ("HIDDEN" as const) : source === OWN_SITE ? ("BRAND" as const) : ("OTHER" as const),
        })),
      ),
      withSource: answers.filter((a) => VALUES.source(a).length > 0).length,
    },
    questions: QUESTIONS[scope.market].map((q) => {
      const own = byQuestion.get(q.id) ?? [];
      const tally = (test: (a: Answer) => boolean) => own.filter(test).length;
      return {
        id: q.id,
        text: q.text,
        intent: INTENTS[q.intent],
        topic: q.topic.label,
        answers: own.length,
        result: own.length ? { named: tally((a) => a.named), recommended: tally((a) => a.recommended), citesBrand: tally((a) => a.page !== null) } : null,
        lastAnswerAt: own.reduce<string | null>((last, a) => (!last || a.capturedAt > last ? a.capturedAt : last), null),
      };
    }),
    records: evidence.kind === "ready" ? evidence.records.filter((r) => r.evidenceClass === lead).map(({ id, title }) => ({ id, title })) : [],
  };
}
