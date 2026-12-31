import AxeBuilder from "@axe-core/playwright";
import { expect, test, type Page } from "@playwright/test";
import { answer, IDENTIFIED, me, measured, NORTH, organization, project, Refused, research, site, unmeasured, websites, type Answers } from "./answers";

// The Overview: Website and Search Intelligence side by side, each from its own answers. They come from the test.
test.use({ baseURL: IDENTIFIED });

const website = (page: Page) => page.getByRole("main").getByRole("region", { name: "Website Intelligence" });
const search = (page: Page) => page.getByRole("main").getByRole("region", { name: "Search Intelligence" });

const SITES = `/orgs/${NORTH.id}/website/overview`;
const shop = project("Outdoor shop", 210);
const RESEARCH = `/orgs/${NORTH.id}/search/projects/${shop.id}/overview`;
const FIGURES = `${RESEARCH}/performance`;

const filled = (): Answers => ({
  "/me": me(NORTH),
  ...organization(NORTH.id, {
    sites: websites(
      site("trails.example", { day: "2026-12-18", score: 88, critical: 0, high: 4, issues: 51 }),
      site("boots.example", { day: "2026-12-20", score: null, critical: 2, high: 7, issues: 130 }),
    ),
    projects: [shop],
  }),
  [RESEARCH]: research(shop, [{ code: "review_opportunities", count: 6 }, { code: "map_pages" }]),
  [FIGURES]: measured(1240, 1000),
});

test("the Overview shows Website and Search figures, each area with its own way on", async ({ page, context }) => {
  await answer(context, filled());
  await page.goto("/overview");
  await expect(page.getByRole("heading", { level: 1 })).toHaveText("Overview");
  await expect(page.getByRole("main").getByRole("heading", { level: 2, name: /Intelligence$/ })).toHaveText(["Website Intelligence", "Search Intelligence"]);

  await expect(website(page)).toContainText(/Websites\s*2/);
  await expect(website(page)).toContainText(/Critical issues\s*2/);
  await expect(website(page)).toContainText(/High issues\s*11/);
  await expect(website(page).getByRole("link", { name: /^trails\.example/ }).first()).toContainText("88");
  // A score that was withheld is said to be missing.
  await expect(website(page).getByRole("link", { name: /^boots\.example/ }).first()).toContainText("Not scored");
  await expect(website(page).getByRole("link", { name: "Analyze a website" })).toHaveAttribute("href", "/website");

  await expect(search(page)).toContainText(/Clicks.*1,240/);
  await expect(search(page)).toContainText("+240 (+24%)");
  await expect(search(page)).toContainText(/Impressions.*24,800/);
  await expect(search(page)).toContainText(/Keywords tracked.*210/);
  await expect(search(page)).toContainText("Imported file december.csv");
  await expect(search(page).getByText("Review 6 opportunities")).toBeVisible();
  await search(page).getByRole("link", { name: "Open Search overview" }).click();
  await expect(page).toHaveURL(/\/search$/);
});

test("one area that cannot be read leaves the other as it is, and can be tried again", async ({ page, context }) => {
  const answers = filled();
  const sites = answers[SITES];
  answers[SITES] = new Refused(500, "The websites could not be read.");
  await answer(context, answers);
  await page.goto("/overview");
  await expect(website(page).getByRole("alert")).toContainText("The websites could not be read.", { timeout: 15_000 });
  await expect(website(page).locator(".tabular-nums")).toHaveCount(0);
  await expect(search(page)).toContainText(/Clicks.*1,240/);
  answers[SITES] = sites;
  await website(page).getByRole("button", { name: "Try again" }).click();
  await expect(website(page)).toContainText(/High issues\s*11/);

  // The other way round, for the list of projects and for the project in use.
  for (const path of [`/orgs/${NORTH.id}/search/projects`, RESEARCH]) {
    const known = answers[path];
    answers[path] = new Refused(500, "The project could not be read.");
    await page.reload();
    await expect(search(page).getByRole("alert")).toContainText("The project could not be read.", { timeout: 15_000 });
    await expect(search(page).locator(".tabular-nums")).toHaveCount(0);
    await expect(website(page)).toContainText(/High issues\s*11/);
    answers[path] = known;
    await search(page).getByRole("button", { name: "Try again" }).click();
    await expect(search(page)).toContainText(/Clicks.*1,240/);
  }
});

test("an area still being read does not hold up the other", async ({ page, context }) => {
  const answers = filled();
  const figures = answers[FIGURES];
  let arrive: (answer: unknown) => void = () => {};
  answers[FIGURES] = new Promise((resolve) => (arrive = resolve));
  await answer(context, answers);
  await page.goto("/overview");
  await expect(website(page)).toContainText(/High issues\s*11/);
  await expect(search(page).getByRole("status")).toHaveText("Loading your search figures");
  arrive(figures);
  await expect(search(page)).toContainText(/Clicks.*1,240/);
  await expect(search(page).getByRole("status")).toHaveCount(0);
});

test("without websites and projects the Overview says how to begin, and shows no figures", async ({ page, context }) => {
  await answer(context, { "/me": me(NORTH), ...organization(NORTH.id) });
  await page.goto("/overview");
  await expect(website(page)).toContainText("No website analysed yet");
  await expect(website(page).getByRole("link", { name: "Analyze a website" })).toHaveAttribute("href", "/website");
  await expect(search(page)).toContainText("No search project yet");
  await expect(search(page).getByRole("link", { name: "Start a project" })).toHaveAttribute("href", "/search");
  await expect(page.getByRole("main")).not.toContainText(/\d/);
});

test("a project without keywords shows what to do first, and no zeros", async ({ page, context }) => {
  const empty = project("New shop", 0);
  await answer(context, {
    "/me": me(NORTH),
    ...organization(NORTH.id, { projects: [empty] }),
    [`/orgs/${NORTH.id}/search/projects/${empty.id}/overview`]: research(empty, [{ code: "add_keywords" }, { code: "add_performance" }]),
    [`/orgs/${NORTH.id}/search/projects/${empty.id}/overview/performance`]: unmeasured,
  });
  await page.goto("/overview");
  await expect(search(page).getByText("Add your first keywords")).toBeVisible();
  await expect(search(page).getByText("See your clicks and rankings")).toBeVisible();
  await expect(search(page)).not.toContainText("Keywords tracked");
  await expect(search(page)).not.toContainText(/\b0\b/);
});

test("search figures that cannot be read are said to be missing, and what is known stays", async ({ page, context }) => {
  const answers = filled();
  const figures = answers[FIGURES];
  answers[FIGURES] = new Refused(500, "The figures could not be read.");
  await answer(context, answers);
  await page.goto("/overview");
  await expect(search(page).getByRole("alert")).toContainText("Could not load your clicks and rankings.", { timeout: 15_000 });
  await expect(search(page)).toContainText(/Keywords tracked.*210/);
  await expect(search(page).getByText("Review 6 opportunities")).toBeVisible();
  await expect(search(page).getByText("Clicks", { exact: true })).toHaveCount(0);
  answers[FIGURES] = figures;
  await search(page).getByRole("button", { name: "Try again" }).click();
  await expect(search(page)).toContainText(/Clicks.*1,240/);
});

test("of many websites the ones analysed last are shown, with a way to all of them", async ({ page, context }) => {
  const days = ["2026-12-03", "2026-12-21", "2026-12-07", "2026-12-19", "2026-12-20", "2026-12-05"];
  const sites = days.map((day, i) => site(`shop${i + 1}.example`, { day, score: 80, critical: 0, high: 0, issues: 3 }));
  await answer(context, { "/me": me(NORTH), ...organization(NORTH.id, { sites: websites(...sites) }) });
  await page.goto("/overview");
  await expect(website(page).getByRole("list", { name: "Your websites" }).getByRole("listitem")).toHaveText([/^shop2/, /^shop5/, /^shop4/, /^shop3/]);
  await expect(website(page)).toContainText(/Websites\s*6/);
  await expect(website(page).getByRole("link", { name: "See all 6 websites" })).toHaveAttribute("href", "/website/sites");
});

test("the results that follow a crawl's end appear by themselves, on the Overview and wherever websites are listed", async ({ page, context }) => {
  const checked = site("trails.example", { day: "2026-12-18", score: 88, critical: 0, high: 4, issues: 51 });
  checked.latestCrawl!.finishedAt = new Date().toISOString();
  const waiting = websites({ ...checked, latestChecked: null });
  const answers: Answers = { "/me": me(NORTH), ...organization(NORTH.id, { sites: waiting }) };
  const asked = await answer(context, answers);
  await page.goto("/overview");
  const card = website(page).getByRole("list", { name: "Your websites" }).getByRole("listitem");
  await expect(card).toContainText("Analysing");
  answers[SITES] = websites(checked);
  await expect(card).toContainText("88");
  await expect(card).toContainText(/All issues\s*51/);
  // With the results there, it is not read again.
  const reads = () => asked.filter((path) => path === SITES).length;
  const before = reads();
  await page.waitForTimeout(4_000);
  expect(reads()).toBe(before);

  answers[SITES] = waiting;
  await page.goto("/website");
  const row = page.getByRole("region", { name: "Websites" }).getByRole("row").filter({ hasText: "trails.example" });
  await expect(row).toContainText("Analysing");
  answers[SITES] = websites(checked);
  await expect(row).toContainText("88");

  answers[SITES] = waiting;
  await page.goto("/website/sites");
  const entry = page.getByRole("main").getByRole("listitem").filter({ hasText: "trails.example" });
  await expect(entry).toContainText("Last analysed");
  await expect(entry).not.toContainText("issues");
  answers[SITES] = websites(checked);
  await expect(entry).toContainText("51 issues");
});

test("the Overview is readable and accessible at every width", async ({ page, context }) => {
  const problems: string[] = [];
  page.on("console", (m) => m.type() === "error" && problems.push(m.text()));
  page.on("pageerror", (e) => problems.push(e.message));
  await answer(context, filled());
  await page.goto("/overview");
  await expect(search(page)).toContainText(/Clicks.*1,240/);
  for (const width of [320, 390, 834, 1280, 1440, 1920]) {
    await page.setViewportSize({ width, height: 900 });
    const { violations } = await new AxeBuilder({ page }).withTags(["wcag2a", "wcag2aa", "wcag21aa", "wcag22aa"]).analyze();
    expect(violations.map((v) => `${v.id}: ${v.nodes[0].target}`), `${width}px`).toEqual([]);
    expect(await page.evaluate(() => document.documentElement.scrollWidth - window.innerWidth), `overflow at ${width}px`).toBeLessThanOrEqual(0);
    // Both areas can be seen at once where there is room for them side by side, and follow each other where not.
    const [left, right] = [(await website(page).boundingBox())!, (await search(page).boundingBox())!];
    if (width >= 1280) expect(right.y, `${width}px`).toBe(left.y);
    else expect(right.y, `${width}px`).toBeGreaterThanOrEqual(left.y + left.height);
  }
  expect(problems).toEqual([]);
});
