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
const found = (page: Page, count: string) => expect(page.getByText(new RegExp(`^${count} answers?$`))).toBeVisible();
const rows = (page: Page) => page.getByRole("region", { name: "Captured answers" }).getByRole("rowheader");
const inspector = (page: Page) => page.getByRole("dialog", { name: "Evidence Inspector" });

test("a mention rate leads to its answers and their evidence", async ({ page }) => {
  await page.goto("/ai-search");
  await page.getByRole("link", { name: "1,277 of 2,329 answers" }).click();
  await expect(page.getByRole("heading", { level: 1, name: "Answers" })).toBeVisible();
  await found(page, "1,277");
  await expect(page.getByText("54.8% of 2,329 complete answers")).toBeVisible();

  await page.goto("/ai-search/answers?record=ev_warranty");
  await found(page, "38");
  await rows(page).first().getByRole("link").click();
  await expect(page.getByRole("heading", { name: "Captured text" })).toBeVisible();
  await expect(page.locator("mark", { hasText: "It comes with a 12-month warranty." })).toBeVisible();
  await page.getByRole("button", { name: "Answers that state a 12-month warranty" }).click();
  await inspector(page).getByRole("link", { name: "Read its answers" }).click();
  await expect(inspector(page)).toHaveCount(0);
  await found(page, "38");
});

test("the Overview figure leads to the same answers", async ({ page }) => {
  await page.goto("/overview");
  await page.getByRole("region", { name: "AI Search" }).getByRole("link", { name: "1,277 of 2,329 answers" }).click();
  await found(page, "1,277");
});

test("every line on Mentions and Citations states the number of answers it opens", async ({ page }) => {
  for (const [path, title] of [["mentions", "By engine"], ["mentions", "Brands in the same answers"], ["citations", "Sites cited"], ["citations", "Your pages"]]) {
    await page.goto(`/ai-search/${path}`);
    const card = page.locator("section").filter({ has: page.getByRole("heading", { name: title, level: 3 }) }).last();
    const line = card.getByRole("link").last();
    const count = /([\d,]+) of /.exec(await line.innerText())![1];
    await line.click();
    await found(page, count);
  }
});

test("a question leads to its own answers", async ({ page }) => {
  await page.goto("/ai-search/questions");
  await page.getByRole("searchbox", { name: "Filter Monitored questions" }).fill("quietest");
  const link = page.getByRole("link", { name: /^\d+ answers: Which kettles are the quietest\?$/ });
  const count = await link.innerText();
  await link.click();
  await found(page, count);
  await expect(page.getByText("Question: Which kettles are the quietest?")).toBeVisible();
});

test("filters, search and pages are kept in the address", async ({ page }) => {
  await page.goto("/ai-search/answers");
  await expect(rows(page)).toHaveCount(25);
  await pick(page, "Brand result", /^Named$/);
  await expect(page.getByText(/No rate is shown, because F1 and F2/)).toBeVisible();
  await pick(page, "Class", /^F1/);
  await found(page, "1,277");
  await page.getByRole("button", { name: "Next page" }).click();
  await expect(page.getByText("Page 2 of 52")).toBeVisible();
  await page.getByRole("searchbox", { name: "Search questions and answer IDs" }).fill("warranty");
  await expect(rows(page).first()).toContainText("warranty");
  await expect(page).toHaveURL(/class=F1&brand=named&search=warranty$/);

  // The last list stays on screen, dimmed, until the new one arrives.
  await expect(page.getByText("1,277 answers", { exact: true })).toHaveCount(0);
  const url = page.url();
  const first = await rows(page).first().innerText();
  await rows(page).first().getByRole("link").click();
  await expect(page.getByRole("heading", { name: "Captured text" })).toBeVisible();
  await page.goBack();
  await expect(page).toHaveURL(url);
  await expect(rows(page).first()).toHaveText(first);

  await page.getByRole("button", { name: "Clear all" }).click();
  await expect(page.getByRole("searchbox", { name: "Search questions and answer IDs" })).toHaveValue("");
  await expect(page).toHaveURL(/\/ai-search\/answers$/);
});

test("filters that came from a link can be removed by keyboard", async ({ page }) => {
  await page.goto("/ai-search/answers?source=hidden");
  await found(page, "8");
  await page.getByRole("button", { name: "Remove filter Cites: A hidden source" }).focus();
  await page.keyboard.press("Enter");
  await expect(page).toHaveURL(/\/ai-search\/answers$/);
  await expect(page.getByText("Page 1 of")).toBeVisible();
});

test("hidden sources stay hidden and incomplete answers claim nothing", async ({ page }) => {
  await page.goto("/ai-search/answers?source=hidden");
  await rows(page).first().getByRole("link").click();
  await expect(page.getByText("The source grant does not allow this source to be shown.")).toBeVisible();

  await page.goto("/ai-search/answers?status=incomplete");
  await expect(rows(page).first()).toBeVisible();
  await expect(page.getByRole("cell", { name: "Not known" })).toHaveCount(50);
  await rows(page).first().getByRole("link").click();
  await expect(page.getByText("What it lacks is unknown, not absent").first()).toBeVisible();
  await expect(page.getByRole("heading", { name: "Names mentioned" })).toHaveCount(0);
});

test("an answer from another market says so, and another tenant sees nothing", async ({ page }) => {
  await page.goto("/ai-search/answers/ans_us_chatgpt_20261210_01");
  await pick(page, "Market", "Germany");
  await expect(page.getByText("This answer is from United States. The page is set to Germany.")).toBeVisible();
  await pick(page, "Organization", "Sample Tenant");
  await expect(page.getByRole("heading", { name: "This answer was not found" })).toBeVisible();
});

for (const path of ["/ai-search/answers", "/ai-search/mentions", "/ai-search/citations", "/ai-search/questions"]) {
  test(`${path} shows empty, blocked and error states without zeros`, async ({ page }) => {
    const main = page.getByRole("main");
    await page.goto(path);
    await expect(main.getByRole("status")).toHaveCount(0);
    await preview(page, "No data yet");
    await expect(main.getByText("That is not the same as having no visibility.")).toBeVisible();
    await preview(page, "Rights blocked");
    await expect(main.getByText("Answers for Example Home cannot be shown")).toBeVisible();
    await preview(page, "Service error");
    await expect(main.getByRole("alert")).toContainText("req_syn_error_504");
    await expect(main.getByText(/^0%?$/)).toHaveCount(0);
  });
}
