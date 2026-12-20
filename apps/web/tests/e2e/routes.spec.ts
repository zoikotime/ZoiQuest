import AxeBuilder from "@axe-core/playwright";
import { expect, test } from "@playwright/test";
import { MOVED_PAGES, NAV_PAGES } from "../../lib/navigation";
import { isBeyondTarget } from "../../lib/release";

const ROUTES = [...NAV_PAGES.map(({ href, gate }) => [href, gate] as const), ["/observations/obs_201", "G1"] as const, ["/ai-search/answers/ans_us_chatgpt_20261210_01", "G1"] as const];

for (const [path, gate] of ROUTES) {
  test(`${path} is usable and accessible`, async ({ page, request }) => {
    const problems: string[] = [];
    page.on("console", (m) => m.type() === "error" && problems.push(m.text()));
    page.on("pageerror", (e) => problems.push(e.message));

    await page.goto(path);
    await expect(page.getByRole("heading", { level: 1 })).toBeVisible();
    await expect(page.getByRole("button", { name: "Synthetic data" })).toBeVisible();
    await expect(page.locator("main [role=status]")).toHaveCount(0);

    if (isBeyondTarget(gate)) {
      await expect(page.getByText("Not yet available.", { exact: true })).toBeVisible();
    }
    if (path !== "/overview") {
      const note = page.getByText("Actions are turned off. Nothing on this page is live.");
      const actions = note.locator("xpath=preceding-sibling::div").getByRole("button");
      for (const action of await actions.all()) await expect(action).toBeDisabled();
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

test("old addresses still work", async ({ page }) => {
  for (const [from, to] of MOVED_PAGES) {
    await page.goto(from);
    expect(new URL(page.url()).pathname, from).toBe(to);
  }
});
