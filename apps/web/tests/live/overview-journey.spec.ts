import AxeBuilder from "@axe-core/playwright";
import { expect, test, type Page } from "@playwright/test";

// Both parts of ZoiQuest in one console, against a running API and website worker, as an admin test
// identity of two new organizations: a website and a Search project of the second one are on its
// Overview, and nowhere in the first. Fictional content, on 127.0.0.1 only. It analyses another test
// website than the website walk-through does, because a public website may be analysed only a few
// times a day.
// Run: LIVE_PORT=3220 pnpm exec playwright test --config playwright.live.config.ts overview-journey

const SITE = "http://shop.test:18791";
const HOST = /shop\.test/;
const PROJECT = "Overview journey (synthetic)";
const NOVEMBER = ["Query,Date,Clicks,Impressions,Position", "trail running shoes,2026-11-10,40,1600,5.2", "waterproof hiking boots,2026-11-10,12,900,7.5"].join("\n");
const DECEMBER = ["Query,Date,Clicks,Impressions,Position", "trail running shoes,2026-12-08,64,2000,4.1", "waterproof hiking boots,2026-12-08,10,800,7.9"].join("\n");

const area = (page: Page, name: string) => page.getByRole("main").getByRole("region", { name, exact: true });
const switcher = (page: Page) => page.getByRole("banner").getByRole("button", { name: /^Organization: / });

/** Accessibility rules and page width on the Overview, reported together at the end. */
async function checkPage(page: Page, label: string) {
  const { violations } = await new AxeBuilder({ page }).withTags(["wcag2a", "wcag2aa", "wcag21aa", "wcag22aa"]).analyze();
  expect.soft(violations.map((v) => `${v.id}: ${v.nodes[0].target}`), label).toEqual([]);
  for (const width of [320, 834, 1280]) {
    await page.setViewportSize({ width, height: 900 });
    const overflow = await page.evaluate(() => document.documentElement.scrollWidth - window.innerWidth);
    expect.soft(overflow, `${label}: overflow at ${width}px`).toBeLessThanOrEqual(0);
  }
  await page.setViewportSize({ width: 1440, height: 900 });
}

async function changeTo(page: Page, name: string) {
  await switcher(page).click();
  await page.getByRole("menuitemradio", { name }).click();
  await expect(switcher(page)).toHaveAccessibleName(`Organization: ${name}. Change organization`);
  await expect(page.getByRole("heading", { level: 1, name: "Overview" })).toBeVisible();
}

/** Neither part has anything yet, and each leads to its start. */
async function expectEmpty(page: Page) {
  await expect(area(page, "Website Intelligence").getByText("No website analysed yet")).toBeVisible();
  await expect(area(page, "Search Intelligence").getByText("No search project yet")).toBeVisible();
}

async function importPerformance(page: Page, name: string, content: string) {
  await page.goto("/search/import");
  await page.getByRole("radio", { name: /^Search performance/ }).check();
  await page.getByLabel(/^Choose a CSV or Excel file/).setInputFiles({ name, mimeType: "text/csv", buffer: Buffer.from(content) });
  await page.getByRole("button", { name: "Import 2 rows" }).click();
  await expect(page.getByRole("heading", { name: `${name} is imported` })).toBeVisible();
}

test("two organizations, each with an Overview of its own websites and searches", async ({ page }) => {
  const problems: string[] = [];
  page.on("console", (m) => m.type() === "error" && problems.push(m.text()));
  page.setDefaultTimeout(45_000);
  const websites = area(page, "Website Intelligence");
  const searches = area(page, "Search Intelligence");
  let organizations: string[] = [];
  let report = "";

  await test.step("the menu lists the person's two organizations, and both start empty", async () => {
    await page.goto("/overview");
    await expectEmpty(page);
    await switcher(page).click();
    const offered = page.getByRole("menuitemradio");
    await expect(offered).toHaveCount(2);
    organizations = (await offered.allInnerTexts()).map((text) => text.trim().split("\n")[0]);
    await page.keyboard.press("Escape");
    await changeTo(page, organizations[1]);
    await expectEmpty(page);
    await checkPage(page, "empty overview");
  });

  await test.step("a website, analysed from its address", async () => {
    await websites.getByRole("link", { name: "Analyze a website" }).click();
    const form = page.getByRole("form", { name: "Analyze a website" });
    await form.getByLabel("Website address").fill(SITE);
    await form.getByRole("combobox", { name: "Pages to read" }).click();
    await page.getByRole("option", { name: "Up to 10", exact: true }).click();
    await form.getByLabel(/I have a lawful purpose for this analysis/).check();
    await form.getByRole("button", { name: "Analyze website" }).click();
    await expect(page).toHaveURL(/\/website\/sites\/[0-9a-f-]{36}\/crawls\/[0-9a-f-]{36}$/);
    report = page.url();

    // The Overview counts it while it runs, and shows its issues by itself when it ends.
    await page.goto("/overview");
    await expect(websites).toContainText(/Websites\s*1\s*1 public · 0 your own/);
    await expect(websites).toContainText(/Analyses running\s*0\s*None right now/, { timeout: 300_000 });
    const card = websites.getByRole("list", { name: "Your websites" }).getByRole("listitem");
    await expect(card).toHaveCount(1);
    await expect(card).toContainText(/All issues\s*[1-9]/, { timeout: 60_000 });
    const issues = (await card.innerText()).match(/All issues\s*([\d,]+)/)![1];

    // The same number as in its report.
    await card.getByRole("link").click();
    await expect(page).toHaveURL(report);
    await page.getByRole("link", { name: "Issues", exact: true }).click();
    await expect(page.getByRole("heading", { name: new RegExp(`^[\\d,]+ fix(es)? for ${issues} issues?$`) })).toBeVisible({ timeout: 60_000 });
  });

  await test.step("a Search project beside it, with two months of clicks", async () => {
    await page.goto("/overview");
    await searches.getByRole("link", { name: "Start a project" }).click();
    const form = page.getByRole("form", { name: "New project" });
    await form.getByLabel("Project name").fill(PROJECT);
    await form.getByRole("button", { name: "Create project" }).click();
    await expect(page.getByRole("button", { name: `Project: ${PROJECT}. Change project` })).toBeVisible();
    await importPerformance(page, "november.csv", NOVEMBER);
    await importPerformance(page, "december.csv", DECEMBER);
    await page.getByRole("link", { name: "ZoiQuest, go to Overview" }).click();
    // 74 clicks in December and 52 in November: 22 more, which is 42%.
    await expect(searches).toContainText(/Clicks\s*74\s*\+22 \(\+42%\), better\s*52 in the period before/);
    await expect(searches).toContainText("december.csv");
    await expect(searches.getByRole("heading", { name: "What to do next" })).toBeVisible();
    await expect(websites.getByRole("list", { name: "Your websites" })).toContainText(HOST);
    await checkPage(page, "overview of both parts");
  });

  await test.step("the other organization has none of it", async () => {
    await changeTo(page, organizations[0]);
    await expectEmpty(page);
    await page.goto("/website/sites");
    await expect(page.getByRole("main")).not.toContainText(HOST);
    await page.goto("/search");
    await expect(page.getByRole("heading", { name: "Start with a project" })).toBeVisible();
    // A kept address of the second organization's report opens nothing here.
    await page.goto(report);
    await expect(page.getByRole("main").getByRole("alert").first()).toContainText(/not found/i);
    await expect(page.getByRole("main")).not.toContainText(HOST);
  });

  await test.step("back in the second organization everything is as it was", async () => {
    await changeTo(page, organizations[1]);
    await expect(websites.getByRole("list", { name: "Your websites" })).toContainText(HOST);
    await expect(searches.getByRole("button", { name: `Project: ${PROJECT}. Change project` })).toBeVisible();
    await expect(searches).toContainText("+22 (+42%)");
    await page.goto(report);
    await expect(page.getByRole("heading", { name: "Fix these first" })).toBeVisible();
    // The browser reports each request the API refused above; anything else is a fault.
    expect(problems.filter((text) => !text.includes("404 (Not Found)"))).toEqual([]);
  });
});
