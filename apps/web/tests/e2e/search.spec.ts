import AxeBuilder from "@axe-core/playwright";
import { expect, test } from "@playwright/test";

// This run has no ZoiQuest API and no development identity. The Search pages must say that no data
// is connected, without requesting anything, and never show figures of their own.
const PAGES = [
  "/search",
  "/search/discover",
  "/search/import",
  "/search/keywords",
  "/search/keywords/k1",
  "/search/lists",
  "/search/intent",
  "/search/clusters",
  "/search/topics",
  "/search/mapping",
  "/search/opportunities",
  "/search/performance",
  "/search/history",
  "/search/reports",
  "/search/settings",
  "/search/settings?tab=search-console",
];

for (const path of PAGES) {
  test(`${path} says search data is not connected, and shows no figures`, async ({ page }) => {
    const requests: string[] = [];
    page.on("request", (r) => /\/api\/(zq|search)\//.test(r.url()) && requests.push(r.url()));
    const problems: string[] = [];
    page.on("console", (m) => m.type() === "error" && problems.push(m.text()));

    await page.goto(path);
    const alert = page.getByRole("alert").first();
    await expect(alert).toContainText("Search data is not connected");
    await expect(alert).toContainText("no development identity is set");
    await expect(page.getByRole("button", { name: "Try again" })).toHaveCount(0);
    await expect(page.locator("main .tabular-nums")).toHaveCount(0);

    const { violations } = await new AxeBuilder({ page }).withTags(["wcag2a", "wcag2aa", "wcag21aa", "wcag22aa"]).analyze();
    expect(violations.map((v) => `${v.id}: ${v.nodes[0].target}`)).toEqual([]);
    expect(requests).toEqual([]);
    expect(problems).toEqual([]);
  });
}

test("on a phone, the tab of the page shown is in view among the section's tabs", async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 844 });
  for (const [path, section, tab] of [
    ["/search/intent", "Keyword research", "Search intent"],
    ["/search/keywords", "Keyword research", "My keywords"],
    ["/search/mapping", "Content planning", "Page mapping"],
  ]) {
    await page.goto(path);
    const current = page.getByRole("navigation", { name: `${section} sections` }).getByRole("link", { name: tab });
    await expect(current).toHaveAttribute("aria-current", "page");
    // Not the whole of it: its underline lies 1 px over the row's border.
    await expect(current, path).toBeInViewport({ ratio: 0.95 });
    // Only the row of tabs moves for it, not the page.
    expect(await page.evaluate(() => window.scrollY), path).toBe(0);
  }
});

const ORG = "0b5c4a8e-58a7-4c2f-9d07-6a1e8f3c2b11";
const PROJECT = "7f3e2d1c-0b9a-4c8d-8e7f-6a5b4c3d2e1f";

test("the upload route takes files only from the console's own pages", async ({ request }) => {
  const url = `/api/search/upload?org=${ORG}&project=${PROJECT}`;
  const file = { "content-type": "application/octet-stream", "x-zoiquest-file-name": "keywords.csv" };
  const cross = await request.post(url, { headers: { ...file, origin: "https://elsewhere.example" }, data: "keyword\n" });
  expect(cross.status()).toBe(403);
  // A form or text/plain post needs no preflight, so only raw bytes are taken.
  const plain = await request.post(url, { headers: { ...file, "content-type": "text/plain" }, data: "keyword\n" });
  expect(plain.status()).toBe(415);
  const unnamed = await request.post(url, { headers: { "content-type": "application/octet-stream" }, data: "keyword\n" });
  expect(unnamed.status()).toBe(422);
  const elsewhere = await request.post(`/api/search/upload?org=${ORG}&project=..%2F..%2Fme`, { headers: file, data: "keyword\n" });
  expect(elsewhere.status()).toBe(404);
  // Without an identity nothing is forwarded.
  const own = await request.post(url, { headers: file, data: "keyword\n" });
  expect(own.status()).toBe(503);
  expect((await own.json()).error.code).toBe("sign_in_unavailable");
});

test("the download route gives only exports and the template, to the console's own pages", async ({ request }) => {
  const url = `/api/search/download/v1/orgs/${ORG}/search/projects/${PROJECT}/exports/keywords?format=csv`;
  expect((await request.get(url, { headers: { origin: "https://elsewhere.example" } })).status()).toBe(403);
  expect((await request.get(`/api/search/download/v1/orgs/${ORG}/search/projects/${PROJECT}/keywords`)).status()).toBe(404);
  expect((await request.get(`/api/search/download/v1/orgs/${ORG}/sites`)).status()).toBe(404);
  // Without an identity nothing is forwarded.
  const own = await request.get(url);
  expect(own.status()).toBe(503);
  expect((await own.json()).error.code).toBe("sign_in_unavailable");
});

test("Google's return goes back to Search settings, with the outcome", async ({ request }) => {
  const response = await request.get(`/api/search/gsc-callback?state=${"s".repeat(43)}&code=x`, { maxRedirects: 0 });
  expect(response.status()).toBe(303);
  expect(new URL(response.headers().location).pathname).toBe("/search/settings");
  expect(response.headers().location).toContain("gsc=sign_in_unavailable");
});
