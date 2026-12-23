import AxeBuilder from "@axe-core/playwright";
import { expect, test } from "@playwright/test";

// This run has no ZoiQuest API and no development identity. The Website pages must say that no
// data is connected, without requesting anything, and never show figures of their own.
const REPORT = ["", "/audit", "/pages", "/content", "/structure", "/issues", "/history"].map((tab) => `/website/sites/s1/crawls/c1${tab}`);
const PAGES = ["/website", "/website/sites", "/website/public", "/website/sites/s1", "/website/sites/s1/compare", ...REPORT];

for (const path of PAGES) {
  test(`${path} says website data is not connected, and shows no figures`, async ({ page }) => {
    const requests: string[] = [];
    page.on("request", (r) => r.url().includes("/api/zq/") && requests.push(r.url()));
    const problems: string[] = [];
    page.on("console", (m) => m.type() === "error" && problems.push(m.text()));

    await page.goto(path);
    const alert = page.getByRole("alert").first();
    await expect(alert).toContainText("Website data is not connected");
    await expect(alert).toContainText("no development identity is set");
    await expect(page.getByRole("button", { name: "Try again" })).toHaveCount(0);
    await expect(page.getByText("Live data", { exact: true })).toBeVisible();
    await expect(page.getByText("Synthetic example")).toHaveCount(0);
    await expect(page.locator("main .tabular-nums")).toHaveCount(0);

    const { violations } = await new AxeBuilder({ page }).withTags(["wcag2a", "wcag2aa", "wcag21aa", "wcag22aa"]).analyze();
    expect(violations.map((v) => `${v.id}: ${v.nodes[0].target}`)).toEqual([]);
    expect(requests).toEqual([]);
    expect(problems).toEqual([]);
  });
}

test("the API proxy forwards only API paths, and no change from another site", async ({ request }) => {
  expect((await request.get("/api/zq/health")).status()).toBe(404);
  expect((await request.get("/api/zq/v1")).status()).toBe(404);
  // An encoded slash cannot add path segments. Dot segments are refused too (unit tests); clients
  // remove them before sending, so they cannot be sent from here.
  expect((await request.get("/api/zq/v1/orgs/x%2F..%2F..%2Fhealth")).status()).toBe(404);
  const json = { "content-type": "application/json" };
  const cross = await request.post("/api/zq/v1/orgs/x/sites", { headers: { ...json, origin: "https://elsewhere.example" }, data: {} });
  expect(cross.status()).toBe(403);
  const plain = await request.post("/api/zq/v1/orgs/x/sites", { headers: { "content-type": "text/plain" }, data: "{}" });
  expect(plain.status()).toBe(403);
  // Without an identity the proxy forwards nothing at all.
  const own = await request.get("/api/zq/v1/me");
  expect(own.status()).toBe(503);
  expect((await own.json()).error.code).toBe("sign_in_unavailable");
});

for (const colorScheme of ["light", "dark"] as const) {
  test(`the crawler's information page is a labelled draft, accessible in ${colorScheme} mode`, async ({ page }) => {
    const requests: string[] = [];
    page.on("request", (r) => requests.push(new URL(r.url()).pathname));
    await page.emulateMedia({ colorScheme });
    await page.goto("/zoiquestbot.html");

    await expect(page.getByRole("note", { name: "Draft notice" })).toContainText("Draft, not published.");
    await expect(page.getByRole("heading", { level: 1 })).toHaveText("ZoiQuestBot");
    await expect(page.locator("pre code")).toHaveText([
      "ZoiQuestBot/1.0 (+address of this page)",
      "User-agent: ZoiQuestBot Disallow: /",
      "User-agent: ZoiQuestBot Disallow: /private/ Crawl-delay: 5",
    ]);
    await expect(page.getByRole("heading", { name: "Text and data mining reservations" })).toBeVisible();
    await expect(page.getByRole("heading", { name: "Opting out" })).toBeVisible();
    // A draft must not be indexed if it is ever served by mistake.
    await expect(page.locator('meta[name="robots"]')).toHaveAttribute("content", "noindex");

    const { violations } = await new AxeBuilder({ page }).withTags(["wcag2a", "wcag2aa", "wcag21aa", "wcag22aa"]).analyze();
    expect(violations.map((v) => `${v.id}: ${v.nodes[0].target}`)).toEqual([]);
    // One self-contained file: nothing else is fetched.
    expect(requests).toEqual(["/zoiquestbot.html"]);
  });
}

test("the crawler's information page fits a narrow phone and works by keyboard", async ({ page }) => {
  await page.setViewportSize({ width: 320, height: 800 });
  await page.goto("/zoiquestbot.html");
  const overflow = await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth);
  expect(overflow).toBeLessThanOrEqual(0);
  await page.keyboard.press("Tab");
  await expect(page.getByRole("link", { name: "Skip to the content" })).toBeFocused();
  await page.keyboard.press("Enter");
  await expect(page).toHaveURL(/#main$/);
});
