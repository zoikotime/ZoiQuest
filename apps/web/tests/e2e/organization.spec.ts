import AxeBuilder from "@axe-core/playwright";
import { expect, test, type Page } from "@playwright/test";
import { answer, IDENTIFIED, me, measured, NORTH, organization, project, research, site, SOUTH, websites } from "./answers";

// Changing the organization the console shows. The API's answers come from the test.
test.use({ baseURL: IDENTIFIED });

const switcher = (page: Page) => page.getByRole("banner").getByRole("button", { name: /^Organization: / });
const shows = (page: Page, name: string) => expect(switcher(page)).toHaveAccessibleName(`Organization: ${name}. Change organization`);

async function choose(page: Page, name: string) {
  await switcher(page).click();
  await page.getByRole("menuitemradio", { name }).click();
}

const both = () => ({
  "/me": me(NORTH, SOUTH),
  ...organization(NORTH.id, { sites: websites(site("north.example", { day: "2026-12-20", score: 91, critical: 0, high: 1, issues: 12 })) }),
  ...organization(SOUTH.id, { sites: websites(site("south.example", { day: "2026-12-21", score: 64, critical: 3, high: 2, issues: 40 })) }),
});

test("the top bar changes the organization, and the choice is kept", async ({ page, context }) => {
  const asked = await answer(context, both());
  await page.goto("/website/sites");
  await expect(page.getByRole("link", { name: "north.example" })).toBeVisible();
  await shows(page, "North Outdoor");

  await switcher(page).click();
  const offered = page.getByRole("menuitemradio");
  await expect(offered).toHaveText([/^North Outdoor\s*Admin$/, /^South Travel\s*Member$/]);
  await expect(offered.nth(0)).toBeChecked();
  await expect(offered.nth(1)).not.toBeChecked();

  // Choosing the one in use leaves the page as it is.
  await offered.nth(0).click();
  await expect(offered).toHaveCount(0);
  await expect(page).toHaveURL(/\/website\/sites$/);
  await switcher(page).click();

  const before = asked.length;
  await offered.nth(1).click();
  await expect(page).toHaveURL(/\/overview$/);
  await shows(page, "South Travel");
  await expect(page.getByText("south.example").first()).toBeVisible();
  await expect(page.getByText("north.example")).toHaveCount(0);

  await page.reload();
  await shows(page, "South Travel");
  await expect(page.getByText("south.example").first()).toBeVisible();
  const later = await context.newPage();
  await later.goto("/website/sites");
  await expect(later.getByRole("link", { name: "south.example" })).toBeVisible();
  // Nothing of the organization left behind was asked for again.
  expect(asked.slice(before).filter((path) => path.includes(NORTH.id))).toEqual([]);
});

test("an open tab stays in its organization when another tab changes to one", async ({ page, context }) => {
  const asked = await answer(context, both());
  await page.goto("/overview");
  await shows(page, "North Outdoor");
  const other = await context.newPage();
  await other.goto("/overview");
  await choose(other, "South Travel");
  await shows(other, "South Travel");

  const before = asked.length;
  await page.getByRole("navigation", { name: "Main" }).getByRole("link", { name: "Websites" }).click();
  await expect(page.getByRole("heading", { level: 1 })).toHaveText("Websites");
  await expect(page.getByRole("link", { name: "north.example" })).toBeVisible();
  await page.reload();
  await expect(page.getByRole("link", { name: "north.example" })).toBeVisible();
  await shows(page, "North Outdoor");
  expect(asked.slice(before).filter((path) => path.includes(SOUTH.id))).toEqual([]);
});

test("a page the back button brings back shows the tab's present organization, not the one it was left in", async ({ page, context }) => {
  await answer(context, both());
  await page.goto("/overview");
  await shows(page, "North Outdoor");
  // Browsers under test do not keep left pages, so the tab's later choice and the return are played here.
  await page.evaluate((id) => {
    window.sessionStorage.setItem("zq.organization", id);
    window.dispatchEvent(new PageTransitionEvent("pageshow", { persisted: true }));
  }, SOUTH.id);
  await shows(page, "South Travel");
  await expect(page.getByText("south.example").first()).toBeVisible();
  await expect(page.getByText("north.example")).toHaveCount(0);
});

test("an organization the person no longer belongs to is not asked for", async ({ page, context }) => {
  const asked = await answer(context, { "/me": me(SOUTH), ...organization(SOUTH.id) });
  await page.addInitScript((id) => window.localStorage.setItem("zq.organization", id), NORTH.id);
  await page.goto("/overview");
  await expect(page.getByRole("banner")).toContainText("South Travel");
  await expect(page.getByRole("main").getByRole("region", { name: "Website Intelligence" })).toContainText("No website analysed yet");
  expect(asked.filter((path) => path.includes(NORTH.id))).toEqual([]);
});

test("with one organization its name is shown and there is nothing to change; with none the pages say so", async ({ page, context }) => {
  const answers = { "/me": me(NORTH), ...organization(NORTH.id) };
  await answer(context, answers);
  await page.goto("/overview");
  await expect(page.getByRole("banner").getByText("North Outdoor")).toBeVisible();
  await expect(switcher(page)).toHaveCount(0);

  answers["/me"] = me();
  await page.reload();
  await expect(page.getByRole("main").getByRole("alert").first()).toContainText("This identity belongs to no organization.");
  await expect(page.getByRole("banner")).not.toContainText("North Outdoor");
});

test("a Search project stays chosen in its organization when one is chosen in another", async ({ page, context }) => {
  const [boots, tents, trains, flights] = [project("Boots", 12), project("Tents", 30), project("Trains", 8), project("Flights", 45)];
  const answers = { "/me": me(NORTH, SOUTH), ...organization(NORTH.id, { projects: [boots, tents] }), ...organization(SOUTH.id, { projects: [trains, flights] }) };
  for (const [{ id }, of] of [[NORTH, boots], [NORTH, tents], [SOUTH, trains], [SOUTH, flights]] as const) {
    Object.assign(answers, {
      [`/orgs/${id}/search/projects/${of.id}/overview`]: research(of, [{ code: "map_pages" }]),
      [`/orgs/${id}/search/projects/${of.id}/overview/performance`]: measured(120, 100),
    });
  }
  await answer(context, answers);
  const inUse = page.getByRole("main").getByRole("button", { name: /^Project: / });
  const change = async (name: string) => {
    await inUse.click();
    await page.getByRole("menuitemradio", { name }).click();
    await expect(inUse).toHaveAccessibleName(`Project: ${name}. Change project`);
  };
  await page.goto("/overview");
  await expect(inUse).toHaveAccessibleName("Project: Boots. Change project");
  await change("Tents");
  await choose(page, "South Travel");
  await expect(inUse).toHaveAccessibleName("Project: Trains. Change project");
  await change("Flights");
  await choose(page, "North Outdoor");
  await expect(inUse).toHaveAccessibleName("Project: Tents. Change project");
});

test("the organization can be changed by keyboard, on a phone and with a long name", async ({ page, context }) => {
  const long = { ...SOUTH, name: "South Travel and Accommodation Holdings International" };
  await answer(context, { ...both(), "/me": me(NORTH, long) });
  for (const width of [320, 834, 1440]) {
    await page.setViewportSize({ width, height: 844 });
    await page.goto("/overview");
    await shows(page, "North Outdoor");
    await switcher(page).focus();
    await page.keyboard.press("Enter");
    await expect(page.getByRole("menuitemradio", { name: "North Outdoor" })).toBeVisible();
    const { violations } = await new AxeBuilder({ page }).withTags(["wcag2a", "wcag2aa", "wcag21aa", "wcag22aa"]).analyze();
    expect(violations.map((v) => `${v.id}: ${v.nodes[0].target}`), `${width}px`).toEqual([]);
    await page.keyboard.press("End");
    await page.keyboard.press("Enter");
    await shows(page, long.name);
    for (const part of [switcher(page), page.getByRole("button", { name: /^Profile/ }), page.getByRole("link", { name: "ZoiQuest, go to Overview" })]) {
      await expect(part, `${width}px`).toBeInViewport({ ratio: 1 });
    }
    expect(await page.evaluate(() => document.documentElement.scrollWidth - window.innerWidth), `overflow at ${width}px`).toBeLessThanOrEqual(0);
    await choose(page, "North Outdoor");
    await shows(page, "North Outdoor");
  }
});
