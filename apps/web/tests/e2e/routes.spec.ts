import AxeBuilder from "@axe-core/playwright";
import { expect, test } from "@playwright/test";
import { PENDING } from "../../lib/modules";
import { MOVED_PAGES, NAV_PAGES, NAVIGATION } from "../../lib/navigation";

// This run has no ZoiQuest API. Pages whose data source is not connected must say so and show no
// figures; nothing anywhere may be labelled or presented as sample data. The menu lists the areas
// that work and, under "Coming soon", the planned capabilities, whose pages say what they will
// provide; the pages of areas still being built stay reachable at their addresses.
const ROUTES = [
  ...new Set([...NAV_PAGES.map(({ href }) => href), ...Object.keys(PENDING)]),
].map((href) => [href, href] as const);
ROUTES.push(["/observations/obs_201", "/observations"], ["/ai-search/answers/a1", "/ai-search/answers"]);

for (const [path, module] of ROUTES) {
  test(`${path} is usable and accessible`, async ({ page, request }) => {
    const problems: string[] = [];
    page.on("console", (m) => m.type() === "error" && problems.push(m.text()));
    page.on("pageerror", (e) => problems.push(e.message));

    await page.goto(path);
    await expect(page.getByRole("heading", { level: 1 })).toBeVisible();
    await expect(page.getByText(/synthetic|sample data|example brand/i)).toHaveCount(0);
    // No release stages, build states or test labels in the console's own frame.
    await expect(page.getByText(/\bG[1-5]\b|in development|release stage|test data/i)).toHaveCount(0);
    await expect(page.locator("main [role=status]")).toHaveCount(0);
    const pending = PENDING[module];
    if (pending) {
      await expect(page.getByRole("heading", { level: 1 })).toHaveText(pending.title);
      if (pending.features) {
        // A planned capability: what it will provide, plainly marked as not available yet.
        await expect(page.locator("main").getByText("Coming soon", { exact: true })).toBeVisible();
        await expect(page.getByRole("heading", { name: "What it will provide" })).toBeVisible();
        for (const { title } of pending.features) await expect(page.getByRole("heading", { name: title, exact: true })).toBeVisible();
        await expect(page.getByRole("heading", { name: "Not yet available" })).toBeVisible();
      } else {
        await expect(page.getByRole("heading", { name: "No data yet" })).toBeVisible();
      }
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
  await expect(page.locator("main").getByRole("link", { name: "Analyze a website" })).toHaveAttribute("href", "/website");
  await expect(page.getByRole("alert").first()).toContainText("Website data is not connected");
  await expect(page.locator("main .tabular-nums")).toHaveCount(0);
});

test("the console opens on the overview, and Search has its own", async ({ page }) => {
  await page.goto("/");
  expect(new URL(page.url()).pathname).toBe("/overview");
  await page.goto("/search");
  expect(new URL(page.url()).pathname).toBe("/search");
  await expect(page.getByRole("heading", { level: 1 })).toHaveText("Overview");
});

test("the menu lists the areas that work, then the planned ones as coming soon", async ({ page }) => {
  await page.goto("/search");
  const menu = page.getByRole("navigation", { name: "Main" });
  for (const { label, items } of NAVIGATION) {
    const group = menu.getByRole("group", { name: label ?? "Overview" });
    for (const { label: name, href } of items) await expect(group.locator(`a[href="${href}"]`).filter({ hasText: name }).first()).toBeVisible();
  }
  const planned = menu.getByRole("group", { name: "Coming soon" });
  const hrefs = ["/ai-search", "/backlinks", "/competitors", "/content-optimization"];
  for (const href of hrefs) {
    await expect(planned.locator(`a[href="${href}"]`)).toBeVisible();
    await expect(menu.locator(`a[href="${href}"]`)).toHaveCount(1);
  }
  await expect(planned.getByRole("link")).toHaveCount(hrefs.length);
  // Areas still being built, which are not planned capabilities, stay out of the menu.
  for (const [href, pending] of Object.entries(PENDING)) {
    if (!pending.features) await expect(menu.locator(`a[href="${href}"]`)).toHaveCount(0);
  }
});

test("the menu opens the pages inside the area being used, and marks the page shown", async ({ page }) => {
  await page.goto("/search");
  const menu = page.getByRole("navigation", { name: "Main" });
  await expect(menu.getByRole("link", { name: "Keyword lists" })).toHaveCount(0);
  await menu.getByRole("link", { name: "Keyword research" }).click();
  await expect(page).toHaveURL(/\/search\/keywords$/);
  await menu.getByRole("link", { name: "Keyword lists" }).click();
  await expect(page).toHaveURL(/\/search\/lists$/);
  await expect(menu.getByRole("link", { name: "Keyword lists" })).toHaveAttribute("aria-current", "page");
  await expect(page.getByRole("heading", { level: 1 })).toHaveText("Keyword lists");
});

test("on a phone the menu opens from a button, and closes once a page is chosen", async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 844 });
  await page.goto("/search");
  await page.getByRole("button", { name: "Open menu" }).click();
  const panel = page.getByRole("dialog");
  await panel.getByRole("link", { name: "Performance" }).click();
  await expect(page).toHaveURL(/\/search\/performance$/);
  await expect(panel).toHaveCount(0);
});

test("old addresses still work", async ({ page }) => {
  for (const [from, to] of MOVED_PAGES) {
    await page.goto(from);
    expect(new URL(page.url()).pathname, from).toBe(to);
  }
});
