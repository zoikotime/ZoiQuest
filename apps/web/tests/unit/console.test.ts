import { existsSync } from "node:fs";
import { describe, expect, it } from "vitest";
import { findNavItem, findSection, MOVED_PAGES, NAV_PAGES, NAVIGATION } from "@/lib/navigation";
import { isBeyondTarget } from "@/lib/release";
import { CAPTURE_STATUSES, CAPTURE_TO_UI } from "@/lib/status";
import { changeScope, DEFAULT_SCOPE, scopeCatalog } from "@/mocks/scope";
import * as screens from "@/mocks/screens";

describe("navigation", () => {
  it("has exactly the approved menu, in order", () => {
    expect(NAVIGATION.map((g) => [g.label, g.items.map((i) => i.label)])).toEqual([
      [null, ["Overview"]],
      ["Core Intelligence", ["AI Search", "Search", "Website", "Backlinks", "Competitors", "Content Optimization"]],
      ["Evidence", ["Observations", "Authority & Citations", "Question Cohorts"]],
      ["Operate", ["Actions", "AI Missions", "Experiments & Reports"]],
      ["Govern", ["Connections & Rights", "Account & Billing"]],
    ]);
  });
  it("has a page behind every menu item, section and tab", () => {
    for (const { href } of NAV_PAGES) expect(existsSync(`app/(console)${href}/page.tsx`), href).toBe(true);
  });
  it("sends every old address to a page in the menu", () => {
    for (const [from, to] of MOVED_PAGES) {
      expect(existsSync(`app/(console)${from}/page.tsx`), from).toBe(false);
      expect(NAV_PAGES.map((p) => p.href), from).toContain(to);
    }
  });
  it("finds the most specific section", () => {
    const at = (path: string) => findSection(findNavItem(path), path)?.label;
    expect(at("/ai-search")).toBe("Overview");
    expect(at("/ai-search/paid/parity")).toBe("Shopping & paid");
  });
  it("finds the menu item for a page below it", () => {
    expect(findNavItem("/observations/obs_201")?.label).toBe("Observations");
  });
});

describe("release gates", () => {
  it("treats everything after G1 as not yet available", () => {
    expect(isBeyondTarget("G1")).toBe(false);
    expect((["G2", "G3", "G4", "G5"] as const).every(isBeyondTarget)).toBe(true);
  });
});

describe("scope", () => {
  it("resets everything when the organization changes", () => {
    const custom = changeScope(DEFAULT_SCOPE, { market: "DE", surface: "gemini-app", period: "7d" });
    expect(changeScope(custom, { organizationId: "org_sample" })).toEqual({
      ...DEFAULT_SCOPE,
      organizationId: "org_sample",
      brandId: "brand_sample",
    });
  });
  it("picks a valid language for a new market", () => {
    expect(changeScope(DEFAULT_SCOPE, { market: "DE" }).locale).toBe("de-DE");
  });
  it("gives a reason for every option that cannot be chosen", () => {
    const { markets, surfaces } = scopeCatalog(DEFAULT_SCOPE);
    expect(markets.filter((m) => m.disabledReason)).toHaveLength(2);
    for (const s of surfaces) expect(s.reason).toBeTruthy();
  });
});

describe("status vocabulary", () => {
  it("only calls a completed capture absent", () => {
    const absent = CAPTURE_STATUSES.filter((s) => CAPTURE_TO_UI[s] === "OBSERVED_ABSENT");
    expect(absent).toEqual(["OBSERVED_ABSENT"]);
  });
});

describe("screens", () => {
  it.each(Object.entries(screens))("%s has complete rows", (_, screen) => {
    for (const row of screen.table.rows) expect(row).toHaveLength(screen.table.columns.length);
    expect(screen.kpis).toHaveLength(4);
    expect(screen.actions.length).toBeGreaterThan(0);
  });
});
