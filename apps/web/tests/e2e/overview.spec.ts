import { expect, test, type Page } from "@playwright/test";
import { WORKSPACE_LIST } from "../../lib/workspaces";

const pick = async (page: Page, label: string, option: string | RegExp) => {
  await page.getByRole("combobox", { name: label }).click();
  await page.getByRole("option", { name: option }).click();
};
const preview = async (page: Page, state: string) => {
  await page.getByRole("button", { name: "Synthetic data" }).click();
  await page.getByRole("radio", { name: state }).click();
  await page.keyboard.press("Escape");
};

const panel = (page: Page, name: string) => page.getByRole("region", { name, exact: true });

test.beforeEach(async ({ page }) => {
  await page.goto("/overview");
  await expect(panel(page, WORKSPACE_LIST[0].short)).toBeVisible();
});

test("every core panel shows its limits and opens its workspace", async ({ page }) => {
  for (const { name, short, href } of WORKSPACE_LIST) {
    const card = panel(page, short);
    for (const fact of ["Source", "Period", "Coverage", "Updated"]) {
      await expect(card.getByRole("term").filter({ hasText: new RegExp(`^${fact}$`) })).toBeVisible();
    }
    await expect(card.getByText(/^Real data not connected/)).toBeVisible();
    await card.getByRole("link", { name: `Open ${name}` }).click();
    await expect(page).toHaveURL(href);
    await expect(page.getByRole("heading", { level: 1, name })).toBeVisible();
    await expect(page.getByText("In development", { exact: true })).toBeVisible();
    if (href === "/website") {
      // Website Intelligence reads ZoiQuest's own API; without it the page says so and shows no figures.
      await expect(page.getByText("Live data", { exact: true })).toBeVisible();
      await expect(page.getByRole("alert").getByText("Website data is not connected")).toBeVisible();
    } else {
      await expect(page.getByText("No real data is connected.")).toBeVisible();
    }
    await page.goBack();
  }
});

test("a market without coverage shows no value, not zero", async ({ page }) => {
  await pick(page, "Market", "Germany");
  const card = panel(page, "Backlinks");
  await expect(card.getByText(/does not cover Germany/)).toBeVisible();
  await expect(card.getByText("0", { exact: true })).toHaveCount(0);
});

test("filters that a source cannot apply are named", async ({ page }) => {
  await pick(page, "Engine", "Copilot API (F2)");
  await expect(panel(page, "Search").getByText("The Engine filter does not apply here.")).toBeVisible();
  await expect(panel(page, "AI Search").getByText("The Engine filter does not apply here.")).toHaveCount(0);
});

test("shows loading, empty, blocked and error states", async ({ page }) => {
  const main = page.getByRole("main");
  await preview(page, "Loading");
  await expect(main.getByRole("status")).toContainText("Loading the overview");
  await preview(page, "No data yet");
  await expect(main.getByRole("heading", { name: "No data in this workspace yet" })).toBeVisible();
  await preview(page, "Rights blocked");
  await expect(panel(page, "AI Search").getByText(/has been withdrawn/)).toBeVisible();
  await preview(page, "Service error");
  await expect(main.getByRole("alert")).toBeVisible();
});

test("a recommendation shows evidence for and against, with its action turned off", async ({ page }) => {
  await page.getByRole("listitem").getByRole("button", { name: /Answers repeat an outdated warranty term/ }).click();
  const drawer = page.getByRole("dialog");
  await expect(drawer.getByText("Evidence against it")).toBeVisible();
  await expect(drawer.getByText("Basis for impact")).toBeVisible();
  await expect(drawer.getByRole("button", { name: "Propose change" })).toBeDisabled();
});

test("a closed menu group still shows the current page", async ({ page }) => {
  await page.goto("/observations");
  const menu = page.getByRole("navigation", { name: "Main" });
  await menu.getByRole("button", { name: "Evidence" }).click();
  await expect(menu.getByRole("link", { name: "Observations" })).toBeVisible();
  await expect(menu.getByRole("link", { name: "Question Cohorts" })).toHaveCount(0);
});

test("the phone menu and scope panel work", async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 844 });
  await page.getByRole("button", { name: "Open menu" }).click();
  await page.getByRole("dialog").getByRole("link", { name: "Question Cohorts" }).click();
  await expect(page).toHaveURL(/question-cohorts/);
  await expect(page.getByRole("dialog")).toHaveCount(0);
  await page.getByRole("button", { name: /Change scope/ }).click();
  await expect(page.getByRole("dialog").getByRole("combobox")).toHaveCount(5);
});

test("tables can be filtered and sorted", async ({ page }) => {
  await page.goto("/content-optimization/opportunities");
  const rows = page.getByRole("table").getByRole("row");
  await expect(rows).toHaveCount(9);
  await page.getByRole("searchbox").fill("links point");
  await expect(rows).toHaveCount(2);
  await page.getByRole("searchbox").fill("");
  await page.getByRole("table").getByRole("button", { name: "Evidence" }).click();
  await expect(rows.nth(1)).toContainText("2 products");
});
