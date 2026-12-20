import { expect, test, type Page } from "@playwright/test";

const pick = async (page: Page, label: string, option: string | RegExp) => {
  await page.getByRole("combobox", { name: label }).click();
  await page.getByRole("option", { name: option }).click();
};
const preview = async (page: Page, state: string) => {
  await page.getByRole("button", { name: "Synthetic data" }).click();
  await page.getByRole("radio", { name: state }).click();
  await page.keyboard.press("Escape");
};

test.beforeEach(async ({ page }) => {
  await page.goto("/ai-search");
  await expect(page.getByText("Withheld", { exact: true })).toBeVisible();
});

test("withholds the score and explains why", async ({ page }) => {
  await page.getByRole("button", { name: "Why?: Discovery Presence Index" }).click();
  const panel = page.getByRole("dialog", { name: "Discovery Presence Index" });
  await expect(panel.getByText("No value shown")).toBeVisible();
  await expect(panel.getByText("Coverage is below the 75% proposed floor")).toBeVisible();
  await page.keyboard.press("Escape");
  await expect(page.getByRole("button", { name: "Why?: Discovery Presence Index" })).toBeFocused();
});

test("filters change the figures", async ({ page }) => {
  const coverage = page.getByRole("region", { name: "Evidence coverage" });
  const before = await coverage.innerText();
  await pick(page, "Market", "Germany");
  await expect(page.getByRole("combobox", { name: "Language" })).toContainText("German");
  await expect.poll(() => coverage.innerText()).not.toBe(before);
  await pick(page, "Engine", "Copilot API (F2)");
  await expect(page.getByRole("region", { name: "Observed sample" })).toContainText("Grounded API");
});

test("blocked options cannot be chosen and say why", async ({ page }) => {
  await page.getByRole("combobox", { name: "Engine" }).click();
  const option = page.getByRole("option", { name: /Google AI Mode/ });
  await expect(option).toHaveAttribute("aria-disabled", "true");
  await expect(option).toContainText("No active source grant");
});

test("changing organization clears the previous results", async ({ page }) => {
  await pick(page, "Organization", "Sample Tenant");
  await expect(page.getByText("2,329")).toHaveCount(0);
  await expect(page.getByRole("heading", { name: "No observations in this workspace yet" })).toBeVisible();
  await expect(page.getByRole("combobox", { name: "Brand" })).toContainText("Sample Brand");
});

test("shows loading, empty, blocked and error states without zeros", async ({ page }) => {
  const main = page.getByRole("main");
  await preview(page, "Loading");
  await expect(main.getByRole("status")).toContainText("Loading AI Search");
  await preview(page, "No data yet");
  await expect(main.getByText("which is not the same as having no visibility")).toBeVisible();
  await preview(page, "Rights blocked");
  await expect(main.getByText("Evidence for Example Home cannot be shown")).toBeVisible();
  await preview(page, "Service error");
  await expect(main.getByRole("alert")).toContainText("req_syn_error_504");
  await expect(main.getByText(/^0%?$/)).toHaveCount(0);
  await preview(page, "Normal");
  await expect(main.getByText("Withheld", { exact: true })).toBeVisible();
});

test("charts can be read by keyboard and as tables", async ({ page }) => {
  const chart = page.getByRole("img", { name: /Observed mention rate by day/ });
  await chart.focus();
  await page.keyboard.press("Home");
  await expect(page.getByText(/^Nov 19\. ChatGPT Search: \d+%/)).toBeAttached();
  const card = page.locator("section").filter({ has: page.getByRole("heading", { name: "Organic answer presence", level: 3 }) }).last();
  await card.getByRole("button", { name: "Show table" }).click();
  await expect(card.getByRole("cell", { name: "No data" })).toHaveCount(4);
});
