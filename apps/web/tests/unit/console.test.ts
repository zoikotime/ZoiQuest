import { existsSync, readdirSync, readFileSync, statSync } from "node:fs";
import { join } from "node:path";
import { describe, expect, it } from "vitest";
import { PENDING } from "@/lib/modules";
import { findNavItem, findSection, MOVED_PAGES, NAV_PAGES, NAVIGATION } from "@/lib/navigation";
import { CAPTURE_STATUSES, CAPTURE_TO_UI } from "@/lib/status";

describe("navigation", () => {
  it("has exactly the approved menu, in order", () => {
    expect(NAVIGATION.map((g) => [g.label, g.items.map((i) => i.label)])).toEqual([
      [null, ["Overview"]],
      ["Website Intelligence", ["Analyze a website", "Websites"]],
      ["Search Intelligence", ["Search overview", "Keyword research", "Import data", "Performance", "Opportunities", "Content planning", "Reports", "Settings"]],
      ["Coming soon", ["AI Search Intelligence", "Backlink Intelligence", "Competitor Intelligence", "Content Intelligence"]],
    ]);
  });
  it("groups the Search pages by the job they are for, each in the menu once", () => {
    const sections = NAVIGATION.find((g) => g.label === "Search Intelligence")!.items.filter((i) => i.sections).map((i) => [i.label, i.sections!.map((s) => s.label)]);
    expect(sections).toEqual([
      ["Keyword research", ["My keywords", "Discover keywords", "Keyword lists", "Search intent"]],
      ["Content planning", ["Keyword groups", "Topics", "Page mapping"]],
      ["Reports", ["Reports and exports", "History"]],
    ]);
    const hrefs = NAV_PAGES.map((p) => p.href);
    expect(new Set(hrefs).size).toBe(hrefs.length);
    // Every Search page is in the menu, apart from the page of one keyword.
    const pages = readdirSync("app/(console)/search", { withFileTypes: true }).filter((d) => d.isDirectory()).map((d) => `/search/${d.name}`);
    expect(hrefs.filter((href) => href.startsWith("/search/")).sort()).toEqual(pages.sort());
  });
  it("marks every planned capability, and only those, as coming soon", () => {
    for (const group of NAVIGATION) {
      for (const item of group.items) expect(Boolean(item.soon), item.href).toBe(group.label === "Coming soon");
    }
  });
  it("has a page behind every menu item, section and tab", () => {
    for (const { href } of NAV_PAGES) expect(existsSync(`app/(console)${href}/page.tsx`), href).toBe(true);
  });
  it("sends every old address to a page that exists", () => {
    for (const [from, to] of MOVED_PAGES) {
      expect(existsSync(`app/(console)${from}/page.tsx`), from).toBe(false);
      expect(existsSync(`app/(console)${to}/page.tsx`), to).toBe(true);
    }
  });
  it("finds the most specific menu item and section for a page below it", () => {
    const at = (path: string) => [findNavItem(path)?.label, findSection(findNavItem(path), path)?.label];
    expect(at("/overview")).toEqual(["Overview", undefined]);
    expect(findNavItem("/overview")?.href).toBe("/overview");
    expect(findNavItem("/search")?.href).toBe("/search");
    expect(at("/search")).toEqual(["Search overview", undefined]);
    expect(at("/search/keywords/k1")).toEqual(["Keyword research", "My keywords"]);
    expect(at("/search/lists")).toEqual(["Keyword research", "Keyword lists"]);
    expect(at("/search/mapping")).toEqual(["Content planning", "Page mapping"]);
    expect(at("/search/history")).toEqual(["Reports", "History"]);
    expect(at("/search/settings")).toEqual(["Settings", undefined]);
    expect(findNavItem("/website/sites/s1/crawls/c1/issues")?.label).toBe("Websites");
    expect(findNavItem("/website/public")?.label).toBe("Analyze a website");
    expect(findNavItem("/website")?.label).toBe("Analyze a website");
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
    for (const [href, pending] of Object.entries(PENDING)) {
      const page = readFileSync(`app/(console)${href}/page.tsx`, "utf8");
      const component = pending.features ? "CapabilityPreview" : "ModulePending";
      expect(page, href).toContain(`<${component} href="${href}" />`);
    }
  });
  it("are in the menu only as planned capabilities, which say what they will provide", () => {
    for (const { href, soon } of NAVIGATION.flatMap((g) => g.items)) {
      if (soon) expect(PENDING[href]?.features?.length, href).toBeGreaterThan(0);
      else expect(PENDING[href], href).toBeUndefined();
    }
    for (const { href } of NAV_PAGES) {
      if (PENDING[href]) expect(NAVIGATION.flatMap((g) => g.items).find((i) => i.href === href)?.soon, href).toBe(true);
    }
  });
  it("have a page only in the menu when they are planned capabilities", () => {
    const soon = new Set(NAVIGATION.flatMap((g) => g.items).filter((i) => i.soon).map((i) => i.href));
    for (const [href, pending] of Object.entries(PENDING)) expect(Boolean(pending.features), href).toBe(soon.has(href));
  });
  it("point only to pages that work today", () => {
    for (const [href, { instead }] of Object.entries(PENDING)) {
      if (!instead) continue;
      expect(existsSync(`app/(console)${instead.href}/page.tsx`), href).toBe(true);
      expect(PENDING[instead.href], href).toBeUndefined();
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
