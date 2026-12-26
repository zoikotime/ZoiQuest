import { existsSync, readdirSync, readFileSync, statSync } from "node:fs";
import { join } from "node:path";
import { describe, expect, it } from "vitest";
import { findNavItem, MOVED_PAGES, NAV_PAGES, NAVIGATION } from "@/lib/navigation";
import { PENDING } from "@/lib/modules";
import { CAPTURE_STATUSES, CAPTURE_TO_UI } from "@/lib/status";

describe("navigation", () => {
  it("has exactly the approved menu, in order", () => {
    expect(NAVIGATION.map((g) => [g.label, g.items.map((i) => i.label)])).toEqual([
      [null, ["Overview"]],
      ["Website Intelligence", ["Analyze a website", "Websites"]],
      [
        "Coming soon",
        ["Search Intelligence", "AI Search Intelligence", "Backlink Intelligence", "Competitor Intelligence", "Content Intelligence"],
      ],
    ]);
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
  it("finds the most specific menu item for a page below it", () => {
    expect(findNavItem("/website/sites/s1/crawls/c1/issues")?.label).toBe("Websites");
    expect(findNavItem("/website")?.label).toBe("Analyze a website");
    expect(findNavItem("/website/public")?.label).toBe("Analyze a website");
    expect(findNavItem("/overview")?.label).toBe("Overview");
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
