import { existsSync, readdirSync, readFileSync, statSync } from "node:fs";
import { join } from "node:path";
import { describe, expect, it } from "vitest";
import { findNavItem, findSection, MOVED_PAGES, NAV_PAGES, NAVIGATION } from "@/lib/navigation";
import { isBeyondTarget } from "@/lib/release";
import { PENDING } from "@/lib/modules";
import { CAPTURE_STATUSES, CAPTURE_TO_UI } from "@/lib/status";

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

describe("status vocabulary", () => {
  it("only calls a completed capture absent", () => {
    const absent = CAPTURE_STATUSES.filter((s) => CAPTURE_TO_UI[s] === "OBSERVED_ABSENT");
    expect(absent).toEqual(["OBSERVED_ABSENT"]);
  });
});

describe("areas without a data source", () => {
  it("say so on their page instead of showing figures", () => {
    for (const href of Object.keys(PENDING)) {
      const page = readFileSync(`app/(console)${href}/page.tsx`, "utf8");
      expect(page, href).toContain(`<ModulePending href="${href}" />`);
    }
  });
  it("cover every page in the menu that is not built yet", () => {
    const built = (href: string) =>
      href === "/overview" || (href.startsWith("/website") && !href.startsWith("/website/agent-traffic"));
    for (const { href } of NAV_PAGES) {
      if (!built(href)) expect(PENDING[href], href).toBeDefined();
    }
  });
});

describe("the application's own code", () => {
  const files = (dir: string): string[] =>
    readdirSync(dir).flatMap((name) => {
      const path = join(dir, name);
      return statSync(path).isDirectory() ? files(path) : /\.(ts|tsx)$/.test(name) ? [path] : [];
    });
  it("holds no sample data and no test fixtures", () => {
    const forbidden = [/@\/mocks\//, /Example Brand/i, /org_sample|brand_sample/, /simulateDelay/, /synthetic data/i];
    for (const file of ["app", "components", "features", "lib"].flatMap(files)) {
      const text = readFileSync(file, "utf8");
      for (const pattern of forbidden) expect(pattern.test(text), `${file}: ${pattern}`).toBe(false);
    }
  });
});
