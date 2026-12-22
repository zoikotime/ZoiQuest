import AxeBuilder from "@axe-core/playwright";
import { expect, test, type Page } from "@playwright/test";

// The two local journey sites (apps/backend: python -m tests.support.journey_site), crawled by a
// running API and worker that know them as local test sites. Fictional content, on 127.0.0.1 only.
const OWNED = "http://shop.test:18791";
const PUBLIC = "http://public.test:18792";
const PUBLISH_TOKEN = "http://127.0.0.1:18790/token";
const CRAWL_TIME = 300_000;

test.describe.configure({ mode: "serial" });

const UUID = "[0-9a-f-]{36}";

/** Accessibility rules and page width on a page showing real results, reported together at the end. */
async function checkPage(page: Page, label: string) {
  const { violations } = await new AxeBuilder({ page }).withTags(["wcag2a", "wcag2aa", "wcag21aa", "wcag22aa"]).analyze();
  expect.soft(violations.map((v) => `${v.id}: ${v.nodes[0].target}`), label).toEqual([]);
  // 320 px also stands in for 400% zoom on a 1280 px screen.
  for (const width of [320, 834, 1280]) {
    await page.setViewportSize({ width, height: 900 });
    const overflow = await page.evaluate(() => document.documentElement.scrollWidth - window.innerWidth);
    expect.soft(overflow, `${label}: overflow at ${width}px`).toBeLessThanOrEqual(0);
  }
  await page.setViewportSize({ width: 1440, height: 900 });
}

/** Console errors of the whole journey, checked at its end. */
function consoleErrors(page: Page) {
  const problems: string[] = [];
  page.on("console", (m) => m.type() === "error" && problems.push(m.text()));
  return problems;
}

/** Waits on the analysis page for the crawl to end and its checks to finish, as the page polls. */
async function waitForChecks(page: Page) {
  await expect(page.getByRole("heading", { name: "Findings by severity" })).toBeVisible({ timeout: CRAWL_TIME });
  await expect(page.getByRole("heading", { name: "What the checks covered" })).toBeVisible();
}

async function startCrawl(page: Page, pages: string, delay: string) {
  await page.getByLabel("Page limit").fill(pages);
  await page.getByLabel("Delay (ms)").fill(delay);
  await page.getByRole("button", { name: "Start crawl" }).click();
  await expect(page).toHaveURL(new RegExp(`/website/sites/${UUID}/crawls/${UUID}$`));
}

test("an owned website, from adding it to comparing two crawls", async ({ page, request }) => {
  const problems = consoleErrors(page);
  await page.goto("/website/sites");
  await page.getByLabel("Website address").fill(OWNED);
  await page.getByRole("button", { name: "Add website" }).click();
  await expect(page).toHaveURL(new RegExp(`/website/sites/${UUID}$`));
  const siteUrl = page.url();

  // The owner publishes the token the console shows, then ZoiQuest checks it on the site.
  const token = (await page.locator("span.truncate", { hasText: /^zq-site-/ }).innerText()).trim();
  expect((await request.post(PUBLISH_TOKEN, { data: token, headers: { "content-type": "text/plain" } })).status()).toBe(204);
  await expect(page.getByRole("button", { name: "Start crawl" })).toBeDisabled();
  await page.getByRole("button", { name: "Check the token" }).click();
  await expect(page.getByText("Ownership proven. An admin can now authorize crawling.")).toBeVisible();
  await page.getByRole("button", { name: "Authorize crawling" }).click();
  await expect(page.getByText("Crawling is authorized.")).toBeVisible();
  await checkPage(page, "site");

  await startCrawl(page, "40", "500");
  await expect(page.getByRole("heading", { name: "Crawl in progress" })).toBeVisible();
  await waitForChecks(page);
  const analysis = page.url();
  // The site is served over http and has an endless archive, so the crawl is partial and has findings.
  await expect(page.getByText(/Partial coverage/).first()).toBeVisible();
  await expect(page.getByRole("heading", { name: "Fix first" })).toBeVisible();
  await expect(page.getByRole("heading", { name: "Not covered by these checks" })).toBeVisible();
  await expect(page.getByText("Core Web Vitals")).toBeVisible();
  await checkPage(page, "analysis");

  // Recommendations, then the evidence of one finding.
  await page.getByRole("link", { name: "Issues & recommendations" }).click();
  await expect(page.getByRole("heading", { name: "Recommendations", exact: true })).toBeVisible();
  await expect(page.getByText("Why it matters").first()).toBeVisible();
  await checkPage(page, "recommendations");
  await page.getByRole("list", { name: /^Evidence for / }).first().getByRole("link").first().click();
  await expect(page).toHaveURL(new RegExp(`/issues/\\d+$`));
  await expect(page.getByRole("heading", { name: "Evidence observed" })).toBeVisible();
  await expect(page.getByRole("heading", { name: "About this rule" })).toBeVisible();
  await checkPage(page, "evidence");

  // Every finding, filtered by severity, 50 at a time.
  await page.goto(`${analysis}/issues?view=findings&severity=critical`);
  await expect(page.getByRole("heading", { name: "All findings" })).toBeVisible();
  // Served over http, the site has at least this critical finding.
  await expect(page.getByRole("region", { name: "Findings" })).toBeVisible();
  await checkPage(page, "findings");

  // Pages and one page's details.
  await page.goto(`${analysis}/pages`);
  const table = page.getByRole("region", { name: "Pages" });
  await expect(table).toBeVisible();
  await checkPage(page, "pages");
  await table.getByRole("link").first().click();
  await expect(page.getByRole("heading", { name: "Place in the site" })).toBeVisible();
  await expect(page.getByRole("heading", { name: "Links to this page" })).toBeVisible();
  await checkPage(page, "page");

  // Structure: depth is an upper bound here, because coverage is partial.
  await page.goto(`${analysis}/structure`);
  await expect(page.getByRole("heading", { name: "Pages by click depth" })).toBeVisible();
  await expect(page.getByText(/depths are upper bounds/)).toBeVisible();
  await checkPage(page, "structure");

  // A second crawl, then the comparison of the two.
  await page.goto(siteUrl);
  await startCrawl(page, "40", "500");
  await waitForChecks(page);
  await page.goto(siteUrl);
  await page.getByRole("link", { name: "Compare crawls" }).click();
  await expect(page.getByRole("heading", { name: "Crawls compared" })).toBeVisible();
  await expect(page.getByText(/persisting/).first()).toBeVisible();
  await checkPage(page, "comparison");
  await page.goto("/website");
  await expect(page.getByRole("heading", { name: "Recent crawls" })).toBeVisible();
  await checkPage(page, "overview");
  expect(problems).toEqual([]);
});

test("a public website, analysed without ownership", async ({ page }) => {
  const problems = consoleErrors(page);
  await page.goto("/website/public");
  await checkPage(page, "public");
  await page.getByLabel("Website address").fill(PUBLIC);
  await page.getByLabel(/I confirm the organization has a lawful purpose/).check();
  await page.getByRole("button", { name: "Add public analysis" }).click();
  await expect(page).toHaveURL(new RegExp(`/website/sites/${UUID}$`));
  await expect(page.getByText("Public analysis, not owned").first()).toBeVisible();
  await expect(page.getByRole("heading", { name: "Ownership" })).toHaveCount(0);

  await page.getByRole("button", { name: "Start crawl" }).click();
  await expect(page).toHaveURL(new RegExp(`/crawls/${UUID}$`));
  await waitForChecks(page);
  await page.getByRole("link", { name: "Issues & recommendations" }).click();
  // The content site has thin and near-duplicate pages.
  await expect(page.getByRole("heading", { name: /^(Thin content|Near-duplicate content)$/ }).first()).toBeVisible();
  await checkPage(page, "public recommendations");

  // Owned sites and public analyses are listed apart.
  await page.goto("/website/sites");
  await expect(page.getByRole("heading", { name: "Public analyses" })).toBeVisible();
  await expect(page.getByRole("link", { name: PUBLIC })).toBeVisible();
  await checkPage(page, "sites");
  expect(problems).toEqual([]);
});
