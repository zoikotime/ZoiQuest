import AxeBuilder from "@axe-core/playwright";
import { expect, test } from "@playwright/test";
import { PENDING } from "../../lib/modules";
import { MOVED_PAGES, NAV_PAGES } from "../../lib/navigation";

// This run has no ZoiQuest API. Pages whose data source is not connected must say so and show no
// figures; nothing anywhere may be labelled or presented as sample data.
const ROUTES = [...NAV_PAGES.map(({ href }) => [href, href] as const), ["/observations/obs_201", "/observations"] as const, ["/ai-search/answers/a1", "/ai-search/answers"] as const];

for (const [path, module] of ROUTES) {
  test(`${path} is usable and accessible`, async ({ page, request }) => {
    const problems: string[] = [];
    page.on("console", (m) => m.type() === "error" && problems.push(m.text()));
    page.on("pageerror", (e) => problems.push(e.message));

    await page.goto(path);
    await expect(page.getByRole("heading", { level: 1 })).toBeVisible();
    await expect(page.getByText(/synthetic|sample data|example brand/i)).toHaveCount(0);
    await expect(page.locator("main [role=status]")).toHaveCount(0);
    if (PENDING[module]) {
      await expect(page.getByRole("heading", { level: 1 })).toHaveText(PENDING[module].title);
      await expect(page.getByRole("heading", { name: "No data yet" })).toBeVisible();
      await expect(page.locator("main .tabular-nums")).toHaveCount(0);
    }

    // The menu's own links are covered by the list of routes.
    const links = await page.locator("main a[href^='/']").evaluateAll((as) => as.map((a) => a.getAttribute("href")!));
    for (const href of new Set(links)) expect((await request.get(href)).status(), href).toBe(200);

    const { violations } = await new AxeBuilder({ page }).withTags(["wcag2a", "wcag2aa", "wcag21aa", "wcag22aa"]).analyze();
    expect(violations.map((v) => `${v.id}: ${v.nodes[0].target}`)).toEqual([]);

    // 320 px also stands in for 400% zoom on a 1280 px screen.
    for (const width of [320, 834, 1280]) {
      await page.setViewportSize({ width, height: 900 });
      const overflow = await page.evaluate(() => document.documentElement.scrollWidth - window.innerWidth);
      expect(overflow, `overflow at ${width}px`).toBeLessThanOrEqual(0);
    }
    expect(problems).toEqual([]);
  });
}

test("the overview shows what has been measured, and no figures without data", async ({ page }) => {
  await page.goto("/overview");
  await expect(page.getByRole("link", { name: "Analyze a website" })).toHaveAttribute("href", "/website");
  await expect(page.getByRole("alert").first()).toContainText("Website data is not connected");
  for (const href of ["/ai-search", "/search", "/backlinks", "/competitors", "/content-optimization", "/website/agent-traffic"]) {
    await expect(page.locator(`main a[href="${href}"]`).first()).toBeVisible();
  }
  await expect(page.locator("main .tabular-nums")).toHaveCount(0);
});

test("old addresses still work", async ({ page }) => {
  for (const [from, to] of MOVED_PAGES) {
    await page.goto(from);
    expect(new URL(page.url()).pathname, from).toBe(to);
  }
});
