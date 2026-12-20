export const INTENTS = { compare: "Compare", purchase: "Purchase", learn: "Learn", support: "Support" } as const;
type Intent = keyof typeof INTENTS;

/** Plural names, so one sentence pattern fits every topic. */
export const TOPICS = [
  { id: "kettles", label: "Kettles", de: "Wasserkocher" },
  { id: "toasters", label: "Toasters", de: "Toaster" },
  { id: "coffee-makers", label: "Coffee makers", de: "Kaffeemaschinen" },
  { id: "blenders", label: "Blenders", de: "Mixer" },
  { id: "air-fryers", label: "Air fryers", de: "Heißluftfritteusen" },
  { id: "rice-cookers", label: "Rice cookers", de: "Reiskocher" },
  { id: "food-processors", label: "Food processors", de: "Küchenmaschinen" },
  { id: "hand-mixers", label: "Hand mixers", de: "Handrührgeräte" },
  { id: "microwaves", label: "Microwaves", de: "Mikrowellen" },
  { id: "induction-hobs", label: "Induction hobs", de: "Induktionskochfelder" },
];

const EN: [Intent, string][] = [
  ["compare", "Which brands make the best {x}?"],
  ["purchase", "Which {x} are good value for money?"],
  ["learn", "What should I look for in {x}?"],
  ["support", "How do I clean {x}?"],
  ["compare", "Which {x} are best for a small kitchen?"],
  ["purchase", "Which {x} should I buy this year?"],
  ["learn", "How long do {x} usually last?"],
  ["support", "What warranty do {x} come with?"],
  ["compare", "Are expensive {x} better than cheap ones?"],
  ["purchase", "Which {x} make a good gift?"],
  ["learn", "How much energy do {x} use?"],
  ["support", "How do I set up new {x}?"],
  ["compare", "Which {x} are the quietest?"],
  ["purchase", "Which {x} can be repaired easily?"],
  ["learn", "Which materials are best for {x}?"],
  ["support", "Why do {x} stop working?"],
  ["compare", "Which {x} do reviewers recommend?"],
  ["purchase", "Where can I find reliable {x}?"],
  ["learn", "Which features matter most in {x}?"],
  ["support", "Can {x} be recycled?"],
];
const DE: [Intent, string][] = [
  ["compare", "Welche Marken stellen die besten {x} her?"],
  ["purchase", "Welche {x} bieten ein gutes Preis-Leistungs-Verhältnis?"],
  ["learn", "Worauf sollte ich bei {x} achten?"],
  ["support", "Wie reinige ich {x}?"],
  ["compare", "Welche {x} eignen sich für kleine Küchen?"],
  ["purchase", "Welche {x} sollte ich dieses Jahr kaufen?"],
  ["learn", "Wie lange halten {x} normalerweise?"],
  ["support", "Welche Garantie gibt es für {x}?"],
  ["compare", "Welche {x} sind am leisesten?"],
  ["purchase", "Welche {x} lassen sich leicht reparieren?"],
  ["learn", "Wie viel Strom verbrauchen {x}?"],
];

export interface Question {
  id: string;
  text: string;
  intent: Intent;
  topic: (typeof TOPICS)[number];
}

/** The size of each frozen question set, version 3. */
const SIZE = { US: 200, GB: 120, DE: 110 };

/** Synthetic questions, written for this example. They are not user searches and carry no volume. */
export const QUESTIONS: Record<string, Question[]> = Object.fromEntries(
  Object.entries(SIZE).map(([market, size]) => [
    market,
    (market === "DE" ? DE : EN).slice(0, size / TOPICS.length).flatMap(([intent, pattern], p) =>
      TOPICS.map((topic, t) => ({
        id: `q_${market.toLowerCase()}_${String(p * TOPICS.length + t + 1).padStart(3, "0")}`,
        text: pattern.replace("{x}", market === "DE" ? topic.de : topic.label.toLowerCase()),
        intent,
        topic,
      })),
    ),
  ]),
);
