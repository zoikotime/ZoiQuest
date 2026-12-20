import AxeBuilder from "@axe-core/playwright";
import { expect, test, type Page } from "@playwright/test";

const pick = async (page: Page, label: string, option: string | RegExp) => {
  await page.getByRole("combobox", { name: label, exact: true }).click();
  await page.getByRole("option", { name: option }).click();
};
const preview = async (page: Page, state: string) => {
  await page.getByRole("button", { name: "Synthetic data" }).click();
  await page.getByRole("radio", { name: state }).click();
  await page.keyboard.press("Escape");
};
const inspector = (page: Page) => page.getByRole("dialog", { name: "Evidence Inspector" });
const comparison = (page: Page) => page.getByRole("region", { name: "Comparison" });
const RECORD = "403 responses to verified AI agents on product pages";

test("the scope filters stay on one line on a laptop", async ({ page }) => {
  await page.goto("/overview");
  const tops = await page.getByRole("group", { name: "Scope" }).getByRole("combobox").evaluateAll((els) => els.map((el) => el.getBoundingClientRect().top));
  expect(new Set(tops).size).toBe(1);
});

const OPENINGS: [from: string, path: string, open: (page: Page) => Promise<void>][] = [
  ["the Website evidence table", "/website", (page) => page.getByRole("button", { name: RECORD }).click()],
  ["the AI Search evidence table", "/ai-search", (page) => page.getByRole("button", { name: RECORD }).click()],
  ["an AI Search finding", "/ai-search", (page) => page.getByRole("button", { name: /Verified agents got 403 errors/ }).click()],
  ["an Overview panel", "/overview", (page) => page.getByRole("button", { name: /AI agents get 403 errors on product pages/ }).click()],
  [
    "a recommendation",
    "/content-optimization",
    async (page) => {
      await page.getByRole("button", { name: /Verified agents receive 403 errors/ }).click();
      await page.getByRole("button", { name: /^View evidence 1 of 2/ }).click();
    },
  ],
];
for (const [from, path, open] of OPENINGS) {
  test(`evidence opened from ${from} is identical to the record at its own address`, async ({ page }) => {
    const record = inspector(page).getByRole("article", { name: RECORD });
    await page.goto("/observations?evidence=ev_agent_403");
    await expect(record).toContainText("412 requests");
    const expected = await record.innerText();

    await page.goto(path);
    await open(page);
    await expect(page).toHaveURL(/evidence=ev_agent_403/);
    await expect(record).toContainText("412 requests");
    expect(await record.innerText()).toBe(expected);
  });
}

test("the inspector works by keyboard and returns focus", async ({ page }) => {
  await page.goto("/website");
  const link = page.getByRole("button", { name: RECORD });
  await link.focus();
  await page.keyboard.press("Enter");
  await expect(inspector(page).getByRole("article")).toBeVisible();
  await page.keyboard.press("Escape");
  await expect(inspector(page)).toHaveCount(0);
  await expect(link).toBeFocused();
  await expect(page).toHaveURL(/\/website$/);
});

test("closing evidence returns to the recommendation behind it", async ({ page }) => {
  await page.goto("/content-optimization");
  const row = page.getByRole("button", { name: /Answers repeat an outdated warranty term/ });
  await row.click();
  const view = page.getByRole("button", { name: /^View evidence/ });
  await view.click();
  await expect(inspector(page).getByRole("article")).toBeVisible();
  await page.keyboard.press("Escape");
  await expect(inspector(page)).toHaveCount(0);
  await expect(view).toBeFocused();
  await page.keyboard.press("Escape");
  await expect(row).toBeFocused();
});

test("related evidence and workspaces open from a record", async ({ page }) => {
  await page.goto("/ai-search?evidence=ev_compatibility");
  const drawer = inspector(page);
  await expect(drawer.getByText("The source grant does not allow it to be shown.")).toBeVisible();
  await drawer.getByRole("button", { name: "Second publisher of a compatibility list" }).click();
  await expect(drawer.getByText("The content of this record is hidden")).toBeVisible();
  await expect(drawer.getByText("What was observed")).toHaveCount(0);
  await drawer.getByRole("link", { name: "Content Optimization" }).click();
  await expect(page).toHaveURL(/\/content-optimization$/);
  await expect(drawer).toHaveCount(0);
});

for (const id of ["ev_warranty", "ev_masked_source", "ev_nothing"]) {
  test(`the inspector is accessible and fits every width, ${id}`, async ({ page }) => {
    await page.goto(`/website?evidence=${id}`);
    await expect(inspector(page).getByRole("status")).toHaveCount(0);
    await expect(inspector(page).getByRole("heading", { level: id === "ev_nothing" ? 2 : 3 }).last()).toBeVisible();
    const { violations } = await new AxeBuilder({ page }).withTags(["wcag2a", "wcag2aa", "wcag21aa", "wcag22aa"]).analyze();
    expect(violations.map((v) => `${v.id}: ${v.nodes[0].target}`)).toEqual([]);
    for (const width of [320, 834, 1280]) {
      await page.setViewportSize({ width, height: 900 });
      const body = inspector(page).locator("> div");
      expect(await body.evaluate((el) => el.scrollWidth - el.clientWidth), `${id} at ${width}px`).toBeLessThanOrEqual(0);
    }
  });
}

test("the inspector says why it cannot show a record", async ({ page }) => {
  await page.goto("/website?evidence=ev_nothing");
  await expect(inspector(page).getByRole("heading", { name: "This evidence record was not found" })).toBeVisible();
  await page.keyboard.press("Escape");

  const open = () => page.evaluate(() => window.history.replaceState(null, "", "?evidence=ev_warranty"));
  for (const [state, text] of [
    ["Loading", "Loading the evidence record"],
    ["Rights blocked", "Evidence for Example Home cannot be shown"],
    ["Service error", "This evidence could not be loaded"],
    ["No data yet", "This evidence record was not found"],
  ]) {
    await preview(page, state);
    await open();
    await expect(inspector(page)).toContainText(text);
    await expect(inspector(page).getByRole("article")).toHaveCount(0);
    await page.keyboard.press("Escape");
  }
});

test("another organization cannot open the record", async ({ page }) => {
  await page.goto("/website?evidence=ev_warranty");
  await expect(inspector(page).getByRole("article")).toBeVisible();
  await page.keyboard.press("Escape");
  await pick(page, "Organization", "Sample Tenant");
  await page.evaluate(() => window.history.replaceState(null, "", "?evidence=ev_warranty"));
  await expect(inspector(page).getByRole("heading", { name: "This evidence record was not found" })).toBeVisible();
  await expect(page.getByText("12-month warranty")).toHaveCount(0);
});

test("a record from another market says so", async ({ page }) => {
  await page.goto("/content-optimization");
  await pick(page, "Market", "Germany");
  await page.evaluate(() => window.history.replaceState(null, "", "?evidence=ev_warranty"));
  await expect(inspector(page).getByText("This record is from United States. The page is set to Germany.")).toBeVisible();
});

test("the evidence table filters, sorts and follows the scope", async ({ page }) => {
  await page.goto("/content-optimization");
  const table = page.getByRole("region", { name: "Evidence used here" });
  const rows = table.getByRole("row");
  await expect(rows).toHaveCount(13);
  await pick(page, "Source", "Server logs");
  await expect(rows).toHaveCount(2);
  await expect(page.getByText("1 of 12 rows")).toBeVisible();
  await page.getByRole("searchbox", { name: "Filter Evidence used here" }).fill("nothing like this");
  await page.getByRole("button", { name: "Clear filters" }).click();
  await expect(rows).toHaveCount(13);
  await table.getByRole("button", { name: "Amount" }).click();
  await expect(table.getByRole("columnheader", { name: "Amount" })).toHaveAttribute("aria-sort", "ascending");
  await expect(rows.last()).toContainText("Not shown");
  await table.getByRole("button", { name: "Amount" }).click();
  await expect(rows.nth(1)).toContainText("412 requests");
  await expect(rows.last()).toContainText("Not shown");
  await pick(page, "Market", "Germany");
  await expect(rows).toHaveCount(3);
});

test("a comparison is refused or explained, and kept between workspaces", async ({ page }) => {
  await page.goto("/ai-search");
  await expect(comparison(page).getByText("Not comparable")).toBeVisible();
  await expect(comparison(page)).toContainText("Captures failed on some days for Gemini app");
  await expect(comparison(page).getByRole("term")).toHaveCount(0);

  await pick(page, "Compare with", "Competitor A");
  await expect(comparison(page).getByRole("term")).toHaveText(["Example Brand", "Competitor A", "Difference"]);
  await page.getByRole("navigation", { name: "Main" }).getByRole("link", { name: "Website", exact: true }).click();
  await expect(page.getByRole("combobox", { name: "Compare with" })).toContainText("Competitor A");
  await expect(comparison(page)).toContainText("needs a rights review first");

  await pick(page, "Compare with", "Previous period");
  await expect(comparison(page)).toContainText("389 pages checked in both crawls");
});

test("competitors belong to the chosen brand", async ({ page }) => {
  await page.goto("/ai-search");
  await pick(page, "Compare with", "Competitor B");
  await page.getByRole("button", { name: "Brand and competitors: 3" }).click();
  const panel = page.getByRole("dialog", { name: "Brand and competitors" });
  await expect(panel).toContainText("brand.example");
  await expect(panel.getByRole("listitem")).toHaveCount(3);
  await expect(panel).toContainText("Their sites are not monitored");
  await page.keyboard.press("Escape");
  await pick(page, "Brand", "Example Home");
  await expect(page.getByRole("button", { name: "Brand and competitors: none" })).toBeVisible();
  await pick(page, "Brand", "Example Brand");
  await expect(page.getByRole("combobox", { name: "Compare with" })).toContainText("Previous period");
});
