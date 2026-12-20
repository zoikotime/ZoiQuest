import { overviewSchema, type CorePanel } from "@/features/overview/schema";
import { PREVIOUS, type Comparison, type Comparisons, type CompareWith } from "@/lib/comparison";
import type { Scope } from "@/lib/scope";
import type { UiStatus } from "@/lib/status";
import type { WorkspaceId } from "@/lib/workspaces";
import { brandContext } from "./brand-context";
import { PERIODS } from "./ai-search";
import { mockOverview } from "./overview";

/** Synthetic comparisons, worked out from the same figures as the Overview. */
const CHANCE = "A small difference may be chance. No interval is shown, because the interval method is not approved.";

export function mockComparisons(scope: Scope, compareWith: CompareWith): Comparisons {
  const overview = overviewSchema.parse(mockOverview(scope));
  if (overview.kind !== "ready") return overview;
  const panels = Object.fromEntries(overview.panels.map((p) => [p.id, p])) as Record<WorkspaceId, CorePanel>;
  const compare = (id: WorkspaceId): Comparison => {
    const { figure, label } = panels[id];
    if (figure.status === "NO_VALUE") return not(label, figure.reason, `There is no value to compare. ${figure.explanation}`);
    return compareWith === PREVIOUS ? withPrevious(scope, panels, id) : withCompetitor(scope, panels, id, compareWith);
  };
  return {
    kind: "ready",
    comparisons: {
      "ai-search": compare("ai-search"),
      search: compare("search"),
      website: compare("website"),
      backlinks: compare("backlinks"),
      competitors: compare("competitors"),
      "content-optimization": compare("content-optimization"),
    },
  };
}

const not = (measure: string, reason: UiStatus, explanation: string): Comparison => ({ status: "NOT_COMPARABLE", measure, reason, explanation });
const measured = (panel: CorePanel) => {
  if (panel.figure.status !== "MEASURED") throw new Error("Expected a value");
  return panel.figure;
};

/** The brand's own row and the others, all on the same answers. */
const positions = (panels: Record<WorkspaceId, CorePanel>) => {
  const { chart } = panels.competitors;
  if (chart?.kind !== "position") throw new Error("Expected positions");
  return chart.rows;
};
const answers = (numerator: number, denominator: number) => `${numerator.toLocaleString("en-US")} of ${denominator.toLocaleString("en-US")} answers`;

function withPrevious(scope: Scope, panels: Record<WorkspaceId, CorePanel>, id: WorkspaceId): Comparison {
  const panel = panels[id];
  const figure = measured(panel);
  const base = { status: "COMPARABLE", measure: panel.label, format: figure.format } as const;
  const current = { label: "This period", value: figure.value, context: figure.context };

  switch (id) {
    case "ai-search":
    case "competitors": {
      const { chart } = panels["ai-search"];
      const missing = chart?.kind === "trend" ? chart.series.filter((s) => s.points.some((p) => p.value === null)) : [];
      if (missing.length) {
        return not(
          panel.label,
          "NON_COMPARABLE",
          `Captures failed on some days for ${missing.map((s) => s.label).join(" and ")}, so the two periods do not cover the same questions. Choose an engine without gaps to compare.`,
        );
      }
      const own = positions(panels).find((r) => r.own)!;
      const denominator = Math.round(own.denominator * 0.98);
      const numerator = Math.round(denominator * (own.value - 0.014));
      const basis = "Same question set, engines and market in both periods";
      if (id === "ai-search") {
        return { ...base, current, basis, caveat: CHANCE, other: { label: "Previous period", value: numerator / denominator, context: answers(numerator, denominator) } };
      }
      const leader = Math.round(numerator * 1.1);
      return { ...base, current, basis, caveat: CHANCE, other: { label: "Previous period", value: (numerator - leader) / denominator, context: figure.context } };
    }
    case "search": {
      const { buckets, bucket } = PERIODS[scope.period];
      const reported = bucket === "day" ? buckets - 2 : buckets;
      return {
        ...base,
        current,
        other: { label: "Previous period", value: Math.round(figure.value * 0.94), context: `first ${reported} ${bucket}s` },
        basis: `The first ${reported} ${bucket}s of each period, because the newest data arrives late`,
        caveat: "Clicks also change with season and demand. This does not show why they changed.",
      };
    }
    case "website":
      return {
        ...base,
        current: { label: "Latest crawl, Dec 16", value: 22, context: "of 389 pages" },
        other: { label: "Previous crawl, Dec 9", value: 27, context: "of 389 pages" },
        basis: "Only the 389 pages checked in both crawls, so the count differs from the 412 pages above",
        caveat: "Pages checked in only one of the crawls are left out.",
      };
    case "backlinks": {
      const { chart } = panel;
      if (chart?.kind !== "gain-loss") throw new Error("Expected link changes");
      const change = chart.points.reduce((n, p) => n + p.gained - p.lost, 0);
      return {
        ...base,
        current: { ...current, label: "End of this period" },
        other: { label: "Start of this period", value: figure.value - change, context: "referring domains" },
        basis: "The same link source at both dates",
        caveat: "One source, not complete. A link can be found or lost by the source without changing on the web.",
      };
    }
    case "content-optimization":
      return not(panel.label, "UNAVAILABLE", "Earlier recommendation counts were not recorded, so there is nothing to compare with.");
  }
}

function withCompetitor(scope: Scope, panels: Record<WorkspaceId, CorePanel>, id: WorkspaceId, competitorId: string): Comparison {
  const { label } = panels[id];
  const competitor = brandContext(scope).competitors.find((c) => c.id === competitorId);
  if (!competitor) return not(label, "UNSUPPORTED", "This competitor is not set up for the current brand.");
  switch (id) {
    case "ai-search":
    case "competitors": {
      const rows = positions(panels);
      const side = (row: (typeof rows)[number]) => ({ label: row.name, value: row.value, context: answers(row.numerator, row.denominator) });
      return {
        status: "COMPARABLE",
        measure: "Observed mention rate",
        format: "percent",
        current: side(rows.find((r) => r.own)!),
        other: side(rows.find((r) => r.name === competitor.name)!),
        basis: "The same answers for both brands",
        caveat: `${CHANCE} Being named more often does not show that a product is better.`,
      };
    }
    case "search":
      return not(label, "UNAVAILABLE", `Search Console covers the customer's own site only. Rankings for ${competitor.name} need licensed data, and none is connected.`);
    case "website":
      return not(label, "RIGHTS_BLOCKED", `The site of ${competitor.name} is not crawled. That needs a rights review first.`);
    case "backlinks":
      return not(label, "UNAVAILABLE", `The link source in use covers the customer's own site only, not ${competitor.name}.`);
    case "content-optimization":
      return not(label, "UNSUPPORTED", "Recommendations are for the customer's own content, so there is no competitor figure.");
  }
}
