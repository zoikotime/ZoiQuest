import { readFile } from "node:fs/promises";
import AxeBuilder from "@axe-core/playwright";
import { expect, test, type Locator, type Page } from "@playwright/test";

// Search Intelligence against a running ZoiQuest API and worker, as an admin test identity: one
// project from its first keyword ideas to exports. Synthetic, fictional keywords; nothing leaves the
// computer. The project is deleted at the end, so no test data stays in the console.
// Run: LIVE_PORT=3220 pnpm exec playwright test --config playwright.live.config.ts search-journey
// With LIVE_SHOTS set to a folder, every checked page is also saved there, as a desktop and a phone show it.

test.describe.configure({ mode: "serial" });

const PORT = Number(process.env.LIVE_PORT ?? 3200);
const SHOTS = process.env.LIVE_SHOTS;

const NAME = `Live journey ${new Date().toISOString().slice(0, 16).replace("T", " ")} (synthetic)`;
const SEEDS = "trail running shoes\nwaterproof hiking boots";
const IMPORT = [
  "Keyword,Search Volume,Keyword Difficulty,CPC,Source",
  "trail running shoes,2400,38,$1.20,Synthetic tool export",
  "best trail running shoes,1300,45,$1.45,Synthetic tool export",
  "waterproof hiking boots,1900,41,$1.10,Synthetic tool export",
  "trail shoes for women,880,29,$0.95,Synthetic tool export",
  ",500,10,$0.10,Synthetic tool export",
].join("\n");
// The same tool's next export: one value up, one down in another currency, one keyword gone, one new.
const NEXT_IMPORT = [
  "Keyword,Search Volume,Keyword Difficulty,CPC,Source",
  "trail running shoes,2900,38,$1.20,Synthetic tool export",
  "best trail running shoes,1100,45,€1.45,Synthetic tool export",
  "waterproof hiking boots,1900,41,$1.10,Synthetic tool export",
  "trail running socks,320,12,$0.40,Synthetic tool export",
].join("\n");
// Search performance a month apart, as a tool states it: one query up, one gone, one new, one too small to compare.
const PERFORMANCE_NOVEMBER = [
  "Query,Date,Clicks,Impressions,Position",
  "trail running shoes,2026-11-03,12,500,5.5",
  "trail running shoes,2026-11-10,14,520,5.1",
  "trail running shoes,2026-11-17,14,580,4.9",
  "waterproof hiking boots,2026-11-10,12,900,7.5",
  "best trail running shoes,2026-11-17,0,4,18",
].join("\n");
const PERFORMANCE_DECEMBER = [
  "Query,Date,Clicks,Impressions,Position",
  "trail running shoes,2026-12-01,20,640,4.4",
  "trail running shoes,2026-12-08,22,660,4.1",
  "trail running shoes,2026-12-15,22,700,3.9",
  "best trail running shoes,2026-12-08,1,6,16",
  "trail running socks,2026-12-15,9,300,9",
].join("\n");

/** What has too little room in the page's main part: words broken in two, buttons and choices narrower than their words, and tables cut off at their side. */
function squeezed() {
  const main = document.querySelector("main")!;
  const shown = (el: Element) => el.getClientRects().length > 0;
  const broken = new Set<string>();
  const texts = document.createTreeWalker(main, NodeFilter.SHOW_TEXT);
  for (let node = texts.nextNode() as Text | null; node; node = texts.nextNode() as Text | null) {
    if (!shown(node.parentElement!) || node.parentElement!.closest(".sr-only, select, svg")) continue;
    for (const { 0: word, index } of node.data.matchAll(/\S{4,}/g)) {
      const range = document.createRange();
      range.setStart(node, index);
      range.setEnd(node, index + word.length);
      const lines = new Set([...range.getClientRects()].map((r) => Math.round(r.top))).size;
      // An address or a file name may break, but not into a column of letters.
      if (lines > (/^[a-z]+$/i.test(word) ? 1 : 3)) broken.add(word);
    }
  }
  const wider = (el: Element) => shown(el) && el.scrollWidth > el.clientWidth + 1;
  // A long name, such as a file's, may be cut off in a choice: the list it opens shows it in full.
  const clipped = [...main.querySelectorAll("select")].filter(shown).flatMap((select) => {
    const words = select.selectedOptions[0]?.textContent ?? "";
    if (words.length > 30 || /\.(csv|xlsx)/.test(words)) return [];
    const copy = select.cloneNode(false) as HTMLSelectElement;
    copy.append(new Option(words));
    copy.style.cssText = "position:absolute;visibility:hidden;width:max-content;min-width:0;max-width:none";
    select.after(copy);
    const needs = copy.getBoundingClientRect().width;
    copy.remove();
    return needs > select.getBoundingClientRect().width + 1 ? [words] : [];
  });
  return {
    clipped,
    broken: [...broken],
    spilled: [...main.querySelectorAll("button")].filter((el) => wider(el) && getComputedStyle(el).overflowX === "visible").map((el) => el.textContent),
    cut: [...main.querySelectorAll("[role=region]")].filter((el) => el.querySelector("table") && wider(el)).map((el) => el.getAttribute("aria-label")),
  };
}

/** Accessibility rules, and room for everything at four widths, on a page showing real results. Reported together at the end. */
async function checkPage(page: Page, label: string) {
  const picture = async (kind: string) => {
    if (!SHOTS) return;
    await page.evaluate(() => window.scrollTo(0, 0));
    await page.screenshot({ path: `${SHOTS}/${label.replaceAll(/\W+/g, "-")}${kind}.png`, fullPage: true });
  };
  await picture("");
  const { violations } = await new AxeBuilder({ page }).withTags(["wcag2a", "wcag2aa", "wcag21aa", "wcag22aa"]).analyze();
  expect.soft(violations.map((v) => `${v.id}: ${v.nodes[0].target}`), label).toEqual([]);
  for (const width of [320, 390, 834, 1280]) {
    await page.setViewportSize({ width, height: 900 });
    const overflow = await page.evaluate(() => document.documentElement.scrollWidth - window.innerWidth);
    expect.soft(overflow, `${label}: overflow at ${width}px`).toBeLessThanOrEqual(0);
    const { broken, spilled, clipped, cut } = await page.evaluate(squeezed);
    expect.soft(broken, `${label}: words broken in two at ${width}px`).toEqual([]);
    expect.soft(spilled, `${label}: buttons too narrow for their words at ${width}px`).toEqual([]);
    expect.soft(clipped, `${label}: choices whose words are cut off at ${width}px`).toEqual([]);
    // A phone may scroll a wide table sideways; a laptop has room for the columns it is given.
    if (width === 1280) expect.soft(cut, `${label}: tables cut off at ${width}px`).toEqual([]);
    if (width === 390) await picture("-phone");
  }
  await page.setViewportSize({ width: 1440, height: 900 });
}

/** Opens a page from the side menu, as a person would: first its section, then the page in it. */
async function fromMenu(page: Page, section: string, title: string, sub?: string) {
  const menu = page.getByRole("navigation", { name: "Main" }).getByRole("group", { name: "Search Intelligence" });
  await menu.getByRole("link", { name: section, exact: true }).click();
  if (sub) await menu.getByRole("link", { name: sub, exact: true }).click();
  await expect(page.getByRole("heading", { level: 1, name: title })).toBeVisible();
}

/** The text of the CSV file an export button makes. */
async function exported(page: Page, button: Locator) {
  await button.click();
  const downloading = page.waitForEvent("download");
  await page.getByRole("menuitem", { name: /^CSV file/ }).click();
  const download = await downloading;
  const text = (await readFile((await download.path())!, "utf-8")).replace(/^\uFEFF/, "");
  return { name: download.suggestedFilename(), text, rows: text.trim().split(/\r?\n/) };
}

/** Takes a file through the three steps of the import page, up to its summary. A file whose columns are all known is checked by itself. */
async function importFile(page: Page, kind: "Keywords" | "Search performance", name: string, content: string, source?: string) {
  await page.goto("/search/import");
  await page.getByRole("radio", { name: new RegExp(`^${kind}`) }).check();
  await page.getByLabel(/^Choose a CSV or Excel file/).setInputFiles({ name, mimeType: "text/csv", buffer: Buffer.from(content) });
  await expect(page.getByRole("heading", { name: "Match your columns" })).toBeVisible();
  if (source) await page.getByLabel("Which tool or report is it from? (optional)").fill(source);
  await page.getByRole("button", { name: /^Import \d+ rows?$/ }).click();
  await expect(page.getByRole("heading", { name: `${name} is imported` })).toBeVisible();
  await expect(page.getByText(/^\d+ new keywords?, \d+ were already in your project$/)).toBeVisible();
}

test("a project, from its first keyword ideas to exports", async ({ page }) => {
  const problems: string[] = [];
  page.on("console", (m) => m.type() === "error" && problems.push(m.text()));
  // A step that cannot find its control fails within a minute, not at the 10-minute test limit.
  page.setDefaultTimeout(45_000);

  const keywords = page.getByRole("region", { name: "Keywords", exact: true });
  const groups = page.getByRole("region", { name: "Keyword groups" });
  // The names open the groups; the other buttons of the table explain its columns.
  const firstGroup = groups.getByRole("rowheader").getByRole("button").first();
  const connection = page.getByRole("region", { name: "Search Console connection" });
  const rowOf = (table: Locator, name: string | RegExp) =>
    table.getByRole("row").filter({ has: page.getByRole("rowheader", { name, exact: typeof name === "string" }) });

  await test.step("a new project, chosen for every Search page in this browser", async () => {
    await page.goto("/search");
    // The first project's form, or the menu for another one: wait until the project list has loaded.
    const first = page.getByRole("heading", { name: "Start with a project" });
    const chosen = page.getByRole("button", { name: /^Project: / });
    await expect(first.or(chosen).first()).toBeVisible();
    // Every earlier walk-through deleted its project at its end: none is left in the console.
    if (await chosen.isVisible()) {
      await chosen.click();
      await expect(page.getByRole("menuitem", { name: "New project" })).toBeVisible();
      await expect(page.getByText(/Live journey .*\(synthetic\)/)).toHaveCount(0);
      await page.getByRole("menuitem", { name: "New project" }).click();
    }
    const form = page.getByRole("form", { name: "New project" });
    await form.getByLabel("Project name").fill(NAME);
    await form.getByLabel("Main country (optional)").selectOption({ label: "United Kingdom" });
    await form.getByText("More options").click();
    await form.getByLabel("Your brand names (optional)").fill("trailco");
    await form.getByRole("button", { name: "Create project" }).click();
    await expect(page.getByRole("button", { name: `Project: ${NAME}. Change project` })).toBeVisible();
    // With nothing in it yet, the Overview says how to begin instead of showing figures of 0.
    await expect(page.getByRole("heading", { name: "Start by adding keywords" })).toBeVisible();
    await expect(page.getByRole("region", { name: "Key figures" })).toHaveCount(0);
    await checkPage(page, "overview of an empty project");
  });

  await test.step("keyword ideas: generated ones are labelled as such, then saved", async () => {
    await fromMenu(page, "Keyword research", "Discover keywords", "Discover keywords");
    await page.getByLabel("What do you offer, or what would people search for?").fill(SEEDS);
    await page.getByRole("button", { name: "Find keywords", exact: true }).click();
    const ideas = page.getByRole("region", { name: "Keyword ideas" });
    await expect(ideas.getByText("Generated").first()).toBeVisible({ timeout: 30_000 });
    await page.getByRole("checkbox", { name: "Choose every idea shown that is not saved yet" }).check();
    await page.getByRole("button", { name: /^Save \d+ keywords$/ }).click();
    await expect(page.getByText(/^\d+ keywords saved/)).toBeVisible();
    await checkPage(page, "discover keywords");
  });

  await test.step("saved keywords are there after a reload", async () => {
    await fromMenu(page, "Keyword research", "My keywords");
    await expect(keywords).toBeVisible();
    // Nothing is known about them yet, so they open from A to Z; the search box finds one.
    await page.getByRole("searchbox", { name: "Search your keywords" }).fill("trail running shoes");
    await expect(keywords.getByRole("link", { name: "trail running shoes", exact: true })).toBeVisible();
    await expect(page).toHaveURL(/\/search\/keywords\?q=trail\+running\+shoes$/);
    await page.reload();
    await expect(keywords.getByRole("link", { name: "trail running shoes", exact: true })).toBeVisible();
    await checkPage(page, "my keywords");
  });

  await test.step("a list, filled from the keywords", async () => {
    await page.goto("/search/lists");
    await page.getByRole("button", { name: "New list" }).click();
    const form = page.getByRole("form", { name: "New list" });
    await form.getByLabel("Name", { exact: true }).fill("Priority pages");
    await form.getByRole("button", { name: "Make the list" }).click();
    await expect(page.getByRole("heading", { level: 1, name: "Priority pages" })).toBeVisible();
    await page.goto("/search/keywords?q=trail");
    await page.getByRole("checkbox", { name: "Choose every keyword on this page" }).check();
    const chosen = page.getByRole("region", { name: "Chosen keywords" });
    await chosen.getByRole("button", { name: "Add to a list" }).click();
    await chosen.getByRole("combobox", { name: "List", exact: true }).selectOption({ label: "Priority pages" });
    await checkPage(page, "adding to a list");
    await chosen.getByRole("button", { name: /^Add \d+$/ }).click();
    await expect(page.getByText(/^\d+ keywords added to the list\.$/)).toBeVisible();
    await page.goto("/search/lists");
    await page.getByRole("link", { name: "Priority pages" }).click();
    await expect(page.getByText("trail running shoes", { exact: true }).first()).toBeVisible();
    // Nothing is classified yet: said in words, not drawn as a bar that is one part of 100%.
    await expect(page.getByText("Their search intent is not classified yet.")).toBeVisible();
    await checkPage(page, "a list");
  });

  await test.step("search intent by rules that explain themselves", async () => {
    await fromMenu(page, "Keyword research", "Search intent", "Search intent");
    const classify = page.getByRole("button", { name: /^Classify \d+ keywords$/ });
    await expect(classify).toBeVisible();
    // Before that nothing is known about them: what each intent means, and no share of 0%.
    await expect(page.getByText("Informational", { exact: true })).toBeVisible();
    await expect(page.getByText(/\d%/)).toHaveCount(0);
    // Setting them one by one is offered, but does not come before the button that does it for all.
    await expect(page.getByRole("combobox", { name: /^Intent of / })).toHaveCount(0);
    await checkPage(page, "search intent, not classified");
    await page.getByRole("button", { name: "Show the keywords" }).click();
    await page.getByRole("combobox", { name: /^Intent of / }).first().selectOption({ label: "Navigational" });
    await expect(page.getByText(/^“.+” is set to Navigational\. ZoiQuest will not overwrite it\.$/)).toBeVisible();
    await expect(page.getByRole("combobox", { name: /^Intent of / }).first()).toBeVisible();
    await classify.click();
    await expect(page.getByText(/^\d+ keywords classified\. 1 set by hand was kept as it was\.$/)).toBeVisible();
    await expect(page.getByText(/\d%/).first()).toBeVisible();
    await checkPage(page, "search intent");
  });

  await test.step("similar keywords grouped, then a group renamed by hand", async () => {
    await fromMenu(page, "Content planning", "Keyword groups");
    await page.getByRole("button", { name: "Group my keywords" }).click();
    await expect(firstGroup).toBeVisible({ timeout: 60_000 });
    await firstGroup.click();
    const drawer = page.getByRole("dialog");
    await drawer.getByLabel("Name", { exact: true }).fill("Trail running, renamed");
    await drawer.getByRole("button", { name: "Rename" }).click();
    await expect(drawer.getByRole("heading", { name: "Trail running, renamed" })).toBeVisible();
    await checkPage(page, "a keyword group");
    await page.keyboard.press("Escape");
    await expect(rowOf(groups, /^Trail running, renamed/)).toContainText("Named by you");
    await checkPage(page, "keyword groups");
  });

  await test.step("topics: made from the groups, and one added by hand", async () => {
    await fromMenu(page, "Content planning", "Topics", "Topics");
    await page.getByRole("button", { name: "Add a topic" }).click();
    const form = page.getByRole("form", { name: "New topic" });
    await form.getByLabel("Name", { exact: true }).fill("Running gear");
    await form.getByRole("button", { name: "Add the topic" }).click();
    // The new topic opens, so its keyword groups can be chosen next.
    const drawer = page.getByRole("dialog");
    await expect(drawer.getByRole("heading", { name: "Running gear" })).toBeVisible();
    await expect(drawer.getByText("Added by you")).toBeVisible();
    await page.keyboard.press("Escape");
    await expect(page.getByRole("button", { name: "Running gear" })).toBeVisible();
    await checkPage(page, "topics");
  });

  await test.step("pages for keywords, and one keyword on two pages", async () => {
    await fromMenu(page, "Content planning", "Page mapping", "Page mapping");
    for (const [address, role] of [
      ["https://www.example.com/trail-running-shoes", "main"],
      ["https://www.example.com/shoes", "supporting"],
    ] as const) {
      await page.getByRole("button", { name: /^(Map a page|Map your first page)$/ }).first().click();
      const form = page.getByRole("form", { name: "Map a page" });
      await form.getByLabel("Page address").fill(address);
      await form.getByRole("searchbox", { name: "Find a keyword to add" }).fill("trail running shoes");
      await form.getByRole("button", { name: "Add “trail running shoes”", exact: true }).click();
      if (role === "supporting") await form.getByRole("button", { name: "Make supporting: “trail running shoes”" }).click();
      await form.getByRole("button", { name: "Save 1 keyword for this page" }).click();
      const drawer = page.getByRole("dialog");
      await expect(drawer.getByText(`Saved. ${address} has the keyword you chose.`)).toBeVisible();
      if (role === "supporting") {
        await expect(drawer.getByText("One of these keywords is on another page too")).toBeVisible();
        await checkPage(page, "a mapped page saved");
      }
      await page.keyboard.press("Escape");
      await expect(drawer).toHaveCount(0);
    }
    const pages = page.getByRole("region", { name: "Mapped pages" });
    await expect(rowOf(pages, "https://www.example.com/trail-running-shoes")).toContainText("trail running shoes");
    await expect(rowOf(pages, "https://www.example.com/shoes")).toContainText("Not chosen yet");
    await expect(page.getByRole("heading", { name: "Keywords on several pages" })).toBeVisible();
    // An address is only what was typed: nobody has visited it, and the page says so.
    await expect(page.getByText("ZoiQuest has not visited them")).toBeVisible();
    await pages.getByRole("button", { name: "https://www.example.com/shoes" }).click();
    await expect(page.getByRole("dialog").getByText("Address not checked").first()).toBeVisible();
    await page.keyboard.press("Escape");
    await checkPage(page, "page mapping");
  });

  await test.step("a keyword tool's file: an example, a check, then the import with its reasons", async () => {
    await fromMenu(page, "Import data", "Import data");
    await expect(page.getByRole("region", { name: "Example file" }).getByRole("columnheader").first()).toBeVisible();
    await expect(page.getByRole("button", { name: "Download the CSV template" })).toBeVisible();
    await checkPage(page, "import, choosing a file");
    await importFile(page, "Keywords", "keyword-tool-export.csv", IMPORT);
    await expect(page.getByText("1 row left out, with the reasons below")).toBeVisible();
    // The fifth row of figures has no keyword: it is left out with its row number and the reason.
    await expect(rowOf(page.getByRole("region", { name: "Rows left out" }), "6")).toContainText(/keyword/i);
    await checkPage(page, "import, done");
    // The same file again is noticed before anything is stored twice.
    await page.goto("/search/import");
    await page.getByLabel(/^Choose a CSV or Excel file/).setInputFiles({ name: "keyword-tool-export.csv", mimeType: "text/csv", buffer: Buffer.from(IMPORT) });
    await expect(page.getByText("You already imported this file")).toBeVisible();
    const importRows = page.getByRole("button", { name: /^Import \d+ rows?$/ });
    await expect(importRows).toBeDisabled();
    await checkPage(page, "import, checking a file");
    // After a change, only what was checked again can be imported.
    await page.getByLabel("Import CPC as").selectOption({ label: "Do not import" });
    await expect(page.getByText("Not imported: CPC.")).toBeVisible();
    await expect(importRows).toHaveCount(0);
    await page.getByRole("button", { name: "Check again" }).click();
    await expect(importRows).toBeDisabled();
    await page.getByLabel("Import it again anyway").check();
    await expect(importRows).toBeEnabled();
    // The list of imports answers last here, after the file itself was read again as discarded: the first
    // step comes back all the same.
    const listOfImports = /\/imports$/;
    await page.route(listOfImports, async (route) => {
      await new Promise((resolve) => setTimeout(resolve, 700));
      await route.continue();
    });
    await page.getByRole("button", { name: "Discard this file" }).click();
    await expect(page.getByRole("heading", { name: "What it should look like" })).toBeVisible();
    await expect(page.getByText("keyword-tool-export.csv was discarded. Nothing from it was saved.")).toBeVisible();
    await page.unroute(listOfImports);
    // A month later, the next export of the same tool, for the comparison in History.
    await importFile(page, "Keywords", "keyword-tool-export-next.csv", NEXT_IMPORT);
  });

  await test.step("the keywords now open with those searched most", async () => {
    await page.goto("/search/keywords");
    await expect(page.getByLabel("Sort by")).toHaveValue("volume");
    await expect(keywords.getByRole("rowheader").first()).toHaveText(/^trail running shoes/);
    // Two files state its volume: the newest is shown, and the line below the table says that there are others.
    await expect(rowOf(keywords, /^trail running shoes(?! )/).first().getByRole("cell", { name: "2,900", exact: true })).toBeVisible();
    await expect(page.getByText("Some of them have figures from more than one file")).toBeVisible();
    await checkPage(page, "my keywords, with imported figures");
  });

  await test.step("opportunities: a keyword on two pages, and imported demand without a page", async () => {
    await fromMenu(page, "Opportunities", "Opportunities");
    await page.getByRole("button", { name: "Find opportunities" }).click();
    await expect(page.getByText(/^Done: \d+ opportunities found, \d+ of them new\.$/)).toBeVisible();
    const list = page.getByRole("list", { name: "Opportunities" });
    await expect(list.getByText("“trail running shoes” is mapped to 2 pages")).toBeVisible();
    await expect(list.getByText("From your page mapping").first()).toBeVisible();
    await expect(list.getByText("Stated by an imported file").first()).toBeVisible();
    await checkPage(page, "opportunities");
    await list.getByRole("button", { name: /^Details: No page is chosen for “.*” yet$/ }).first().click();
    const drawer = page.getByRole("dialog");
    for (const part of ["What to do", "Why it matters", "The evidence", "Keep in mind", "Your decision"]) {
      await expect(drawer.getByRole("heading", { name: part })).toBeVisible();
    }
    await checkPage(page, "an opportunity");
    await page.keyboard.press("Escape");
  });

  await test.step("without performance figures, the page says so and how to get them", async () => {
    await fromMenu(page, "Performance", "Performance");
    await expect(page.getByRole("heading", { name: "See how your website does in search" })).toBeVisible();
    // The connection's state is the one this server really has: no Google OAuth client is set up here.
    await expect(connection).toContainText("Not connected");
    await expect(connection).toContainText("no Google OAuth client is configured");
    await checkPage(page, "performance without figures");
    await page.goto("/search/settings?tab=search-console");
    await expect(page.getByText("Not connected").first()).toBeVisible();
    await checkPage(page, "search console settings");
  });

  await test.step("an export holds the stored keywords", async () => {
    await fromMenu(page, "Reports", "Reports and exports");
    const file = await exported(page, page.getByRole("button", { name: "Download: Keywords", exact: true }));
    expect(file.name).toMatch(/^zoiquest-live-journey-.*-keywords-\d{4}-\d{2}-\d{2}\.csv$/);
    expect(file.text).toContain("trail running shoes");
    expect(file.text).toContain("Synthetic tool export");
    await checkPage(page, "reports");
  });

  await test.step("the Overview counts what was done, and a reload keeps it", async () => {
    await fromMenu(page, "Search overview", "Overview");
    await page.reload();
    const figures = page.getByRole("region", { name: "Key figures" });
    await expect(figures.getByText("Keywords tracked")).toBeVisible();
    await expect(figures).toContainText(/Keywords with a page\s*1\s*of \d+/);
    // Without performance figures there are no cards for them, only the step that adds them.
    await expect(figures.getByText("Clicks", { exact: true })).toHaveCount(0);
    await expect(page.getByRole("heading", { name: "What to do next" })).toHaveCount(1);
    await expect(page.getByText("See your clicks and rankings", { exact: true })).toBeVisible();
    await checkPage(page, "overview without performance");
  });

  await test.step("history, and the two files compared keyword by keyword", async () => {
    await fromMenu(page, "Reports", "History", "History");
    await expect(page.getByText(/keywords added/).first()).toBeVisible();
    await checkPage(page, "history");
    await page.getByRole("tab", { name: "Compare two files" }).click();
    const comparison = page.getByRole("region", { name: "Compared keywords" });
    const shoes = rowOf(comparison, "trail running shoes").filter({ hasText: "Search volume" });
    await expect(shoes).toContainText("Increased");
    await expect(shoes).toContainText("+500");
    // Values in other units are never turned into one.
    const best = rowOf(comparison, "best trail running shoes").filter({ hasText: "CPC" });
    await expect(best).toContainText("Different units");
    await expect(best).toContainText("Not calculated");
    await expect(comparison.getByText("Only in the base file").first()).toBeVisible();
    await page.getByLabel("Sort the comparison by").selectOption({ label: "Largest change" });
    await expect(comparison.getByRole("rowheader").first()).toBeVisible();
    const file = await exported(page, page.getByRole("button", { name: "Export: the comparison" }));
    expect(file.text).toContain("Base value (imported: keyword-tool-export.csv)");
    expect(file.text).toContain("Only in the compared file");
    await checkPage(page, "two files compared");
  });

  await test.step("one keyword: every figure a file stated, and nothing measured without a source", async () => {
    await page.goto("/search/keywords?q=trail");
    await keywords.getByRole("link", { name: "trail running shoes", exact: true }).click();
    await expect(page.getByRole("heading", { level: 1, name: "trail running shoes" })).toBeVisible();
    await page.getByText(/^Every figure your files state \(\d+\)$/).click();
    await expect(page.getByRole("region", { name: "Every figure your files state" }).getByRole("cell", { name: "Synthetic tool export", exact: true }).first()).toBeVisible();
    await expect(page.getByText("No clicks or impressions are known yet.")).toBeVisible();
    await checkPage(page, "a keyword");
  });

  await test.step("two performance files a month apart, imported", async () => {
    // A file without dates asks which days it covers, before it can be checked.
    await page.goto("/search/import?kind=performance");
    await page.getByLabel(/^Choose a CSV or Excel file/).setInputFiles({ name: "Queries.csv", mimeType: "text/csv", buffer: Buffer.from("Top queries,Clicks,Impressions,CTR,Position\ntrail running shoes,20,640,3.1%,4.4\n") });
    const checkFile = page.getByRole("button", { name: "Check the file" });
    await expect(checkFile).toBeDisabled();
    await page.getByLabel(/^First day the figures cover/).fill("2026-12-01");
    await page.getByLabel(/^Last day the figures cover/).fill("2026-12-15");
    await checkFile.click();
    await expect(page.getByRole("button", { name: "Import 1 row" })).toBeEnabled();
    await checkPage(page, "import, a performance file to check");
    await page.getByRole("button", { name: "Discard this file" }).click();
    await importFile(page, "Search performance", "performance-november.csv", PERFORMANCE_NOVEMBER, "Synthetic performance export");
    await importFile(page, "Search performance", "performance-december.csv", PERFORMANCE_DECEMBER, "Synthetic performance export");
    await page.getByRole("link", { name: "See your search performance" }).click();
    await expect(page).toHaveURL(/\/search\/performance\?source=import&file=/);
  });

  await test.step("performance: totals, what got better and worse, day by day", async () => {
    await page.goto("/search/performance");
    await expect(page.getByRole("tab", { name: "Imported file" })).toHaveAttribute("aria-selected", "true");
    const figures = page.getByRole("region", { name: "Key figures" });
    // 74 clicks in December and 52 in November: 22 more, which is 42%.
    await expect(figures).toContainText("74");
    await expect(figures).toContainText("+22 (+42%)");
    await expect(figures).toContainText("52 in the period before");
    await expect(page.getByRole("heading", { name: "Clicks over time" })).toBeVisible();
    // The file gives one date a week, so the chart says what its line joins.
    await expect(page.getByText("Every search together, on the 3 dates your file has figures for. The days between them have none.")).toBeVisible();
    // Its table has a row a date, all searches together: on December 8, 22 and 1 clicks from 660 and 6 impressions.
    await page.getByRole("button", { name: "Show Clicks over time as a table" }).click();
    const days = page.getByRole("region", { name: "Clicks over time, table" });
    for (const row of ["Dec 1, 2026 20 640 3.1% 4.4", "Dec 8, 2026 23 666 3.5% 4.2", "Dec 15, 2026 31 1,000 3.1% 5.4"]) {
      await expect(days.getByRole("row", { name: row, exact: true })).toBeVisible();
    }
    const searches = page.getByRole("region", { name: "Your searches", exact: true });
    await expect(rowOf(searches, /^trail running shoes/)).toContainText("64");
    await checkPage(page, "performance");
    await page.getByRole("radio", { name: /^Getting better/ }).click();
    await expect(page).toHaveURL(/view=improving/);
    await expect(rowOf(searches, /^trail running shoes/)).toContainText("+24");
    await expect(rowOf(searches, /^waterproof hiking boots/)).toHaveCount(0);
    await checkPage(page, "performance, getting better");
  });

  await test.step("any two periods compared", async () => {
    await page.goto("/search/performance");
    await page.getByRole("button", { name: "Show it: Compare any two periods" }).click();
    const form = page.getByRole("form", { name: "Compare two periods" });
    const totals = page.getByRole("region", { name: "Totals of the two periods" });
    const compared = page.getByRole("region", { name: "Compared rows" });
    await expect(page.getByText(/Nov 3, 2026 to Nov 17, 2026, 15 days/)).toBeVisible();
    await expect(page.getByText(/Dec 1, 2026 to Dec 15, 2026, 15 days/)).toBeVisible();
    await expect(rowOf(totals, /^Clicks/)).toContainText("+22 (+42%)");
    // The date fields hold the days that are compared, not blanks.
    await expect(form.getByLabel("Base period (before): first day")).toHaveValue("2026-11-03");
    await expect(form.getByLabel("Compared period (after): last day")).toHaveValue("2026-12-15");
    await expect(form.getByLabel("Minimum impressions")).toHaveValue("10");
    // Each file says how its rows are cut, and the days its weekly rows leave without data are named, not read as 0.
    await expect(form.getByLabel("Base file (before)")).toContainText("by search");
    await expect(page.getByText(/cover 3 of its 15 days; there are no rows for the other 12 days/)).toHaveCount(2);
    await expect(rowOf(compared, "trail running shoes")).toContainText("Increased");
    await expect(rowOf(compared, "trail running shoes")).toContainText("+24 (+60%)");
    await expect(rowOf(compared, "waterproof hiking boots")).toContainText("Gone");
    await expect(rowOf(compared, "waterproof hiking boots")).toContainText("Not in this period");
    await expect(rowOf(compared, "trail running socks")).toContainText("New");
    await expect(rowOf(compared, "best trail running shoes")).toContainText("Too few impressions");
    await expect(rowOf(compared, "best trail running shoes")).toContainText("Not calculated");
    await checkPage(page, "two periods compared");
    // Two sides that cannot be compared say why, and leave the choices there to change.
    const before = problems.length;
    await form.getByLabel("Base file (before)").selectOption({ index: 0 });
    await expect(page.getByText(/cover overlapping days/)).toBeVisible();
    await expect(form.getByLabel("Base file (before)")).toBeVisible();
    await expect(form.getByText("There are figures for Dec 1, 2026 to Dec 15, 2026.")).toHaveCount(2);
    await form.getByRole("button", { name: "Back to the latest periods" }).click();
    await expect(rowOf(totals, /^Clicks/)).toContainText("+22 (+42%)");
    // The browser logs the API's refusal of that comparison as an error: expected here, and only here.
    expect(problems.splice(before).filter((text) => !/status of 422/.test(text))).toEqual([]);
    const button = page.getByRole("button", { name: "Export: the comparison" });
    const all = await exported(page, button);
    expect(all.text).toContain("Base clicks (imported, not verified; 2026-11-03 to 2026-11-17 of performance-november.csv)");
    expect(all.text).toContain("Disappeared (not in the compared period's data)");
    // The export holds the rows the table shows: its search goes into the file, with each row's periods.
    await page.getByRole("searchbox", { name: "Find a compared search" }).fill("trail");
    await expect(rowOf(compared, "waterproof hiking boots")).toHaveCount(0);
    const found = await exported(page, button);
    expect(found.rows[0]).toContain(",Source,Base period,Compared period");
    expect(found.rows.slice(1).map((line) => line.split(",")[0]).sort()).toEqual(["best trail running shoes", "trail running shoes", "trail running socks"]);
    // With no minimum, the small row is compared too.
    await form.getByLabel("Minimum impressions").fill("0");
    await form.getByRole("button", { name: "Compare", exact: true }).click();
    await expect(rowOf(compared, "best trail running shoes")).toContainText("Increased");
  });

  await test.step("segments: brand and non-brand, and one of the user's own, matched as whole words", async () => {
    await page.goto("/search/settings?tab=segments");
    await page.getByRole("button", { name: "Add a segment" }).click();
    const form = page.getByRole("form", { name: "New segment" });
    await form.getByLabel("Name", { exact: true }).fill("Running");
    await form.getByLabel("Contains one of these words").fill("running");
    // A word on both sides is refused with the reason, and what was typed stays.
    const before = problems.length;
    await form.getByLabel("But none of these (optional)").fill("Running");
    await form.getByRole("button", { name: "Add the segment" }).click();
    await expect(form.getByRole("alert")).toContainText("“Running” is in both lists, the words to contain and the words to leave out. Keep it in one.");
    await expect(form.getByLabel("Contains one of these words")).toHaveValue("running");
    // The browser logs the refusal itself, and nothing else.
    expect(problems.splice(before).filter((text) => !/status of 422/.test(text))).toEqual([]);
    await form.getByLabel("But none of these (optional)").fill("socks");
    await form.getByRole("button", { name: "Add the segment" }).click();
    await expect(page.getByText("“Running” is saved.")).toBeVisible();
    await expect(page.getByText("Contains running, but not socks")).toBeVisible();
    await expect(page.getByText("Contains none of your brand names")).toBeVisible();
    await checkPage(page, "segments");
    // One form for the project, however often the page's data is refreshed.
    await page.getByRole("tab", { name: "Project", exact: true }).click();
    await expect.soft(page.getByLabel("Your website (optional)"), "the project's form is shown once").toHaveCount(1);
    await checkPage(page, "project settings");
    // My keywords, limited to the segment: the excluded search is left out.
    await page.goto("/search/keywords");
    await page.getByRole("button", { name: /^More filters/ }).click();
    await page.getByRole("group", { name: "More filters" }).getByLabel("Segment").selectOption({ label: "Running" });
    await expect(keywords.getByRole("link", { name: "trail running shoes", exact: true })).toBeVisible();
    await expect(keywords.getByRole("link", { name: "trail running socks", exact: true })).toHaveCount(0);
    await expect(keywords.getByRole("link", { name: "waterproof hiking boots", exact: true })).toHaveCount(0);
    await checkPage(page, "my keywords, filtered");
    await keywords.getByRole("link", { name: "trail running shoes", exact: true }).click();
    await expect(page.getByText("because of “running”")).toBeVisible();
  });

  await test.step("performance by segment, and two periods compared for one segment", async () => {
    await page.goto("/search/performance");
    await page.getByRole("button", { name: "Show it: By segment" }).click();
    const bySegment = page.getByRole("region", { name: "Performance by segment" });
    // The December file: 64 + 1 clicks for the two running-shoe searches and 74 for every search.
    await expect(rowOf(bySegment, /^Running/).getByRole("cell").nth(1)).toHaveText("65");
    await expect(rowOf(bySegment, /^Non-brand/).getByRole("cell").nth(1)).toHaveText("74");
    // No search holds "trailco": the segment has no clicks to state, which is not the same as 0 clicks.
    await expect(rowOf(bySegment, /^Brand/).getByRole("cell").nth(0)).toHaveText("0");
    await expect(rowOf(bySegment, /^Brand/).getByRole("cell").nth(1)).toHaveText("None");
    await page.getByRole("button", { name: "Show it: Compare any two periods" }).click();
    await page.getByRole("form", { name: "Compare two periods" }).getByLabel("Segment").selectOption({ label: "Running" });
    // 40 clicks, then 65.
    await expect(page.getByText("Only the searches of the")).toBeVisible();
    await expect(rowOf(page.getByRole("region", { name: "Totals of the two periods" }), /^Clicks/)).toContainText("+25");
    await expect(rowOf(page.getByRole("region", { name: "Compared rows" }), "trail running socks")).toHaveCount(0);
    await checkPage(page, "performance by segment");
  });

  await test.step("the Overview answers what happened, what got better and worse, and what is next", async () => {
    await page.goto("/search");
    const figures = page.getByRole("region", { name: "Key figures" });
    await expect(figures).toContainText("+22 (+42%)");
    for (const title of ["Doing best", "Getting better", "Getting worse", "Biggest opportunities", "What to do next", "Recent changes"]) {
      await expect(page.getByRole("heading", { name: title })).toBeVisible();
    }
    await checkPage(page, "overview");
  });

  const projectId = await page.evaluate(() => window.localStorage.getItem("zq.search.project"));
  expect(projectId).toBeTruthy();

  await test.step("opened at 127.0.0.1 rather than localhost, a file is accepted and checked", async () => {
    await page.goto(`http://127.0.0.1:${PORT}/search/import`);
    await page.evaluate((id) => window.localStorage.setItem("zq.search.project", id), projectId!);
    await page.reload();
    await page.getByLabel(/^Choose a CSV or Excel file/).setInputFiles({ name: "loopback.csv", mimeType: "text/csv", buffer: Buffer.from("Keyword\ntrail running gaiters\n") });
    await expect(page.getByRole("button", { name: "Import 1 row" })).toBeEnabled();
    await expect(page.getByText("The request did not come from the console")).toHaveCount(0);
  });

  // After a deletion the page goes on to what is left, and never asks the API for what was deleted again.
  let gone = "";
  const askedAgain: string[] = [];
  page.on("request", (r) => {
    const { pathname } = new URL(r.url());
    if (gone && r.method() === "GET" && pathname.startsWith("/api/") && r.url().includes(gone)) askedAgain.push(pathname);
  });

  await test.step("a dissolved group and a deleted keyword are gone, and never asked for again", async () => {
    await page.goto("/search/clusters");
    const opening = page.waitForRequest((r) => /\/clusters\/[0-9a-f-]{36}$/.test(r.url()));
    await firstGroup.click();
    gone = (await opening).url().split("/").at(-1)!;
    const drawer = page.getByRole("dialog");
    await drawer.getByText("Dissolve it", { exact: true }).click();
    await drawer.getByRole("button", { name: "Dissolve the group" }).click();
    await expect.soft(drawer, "a dissolved group's panel closes").toHaveCount(0);
    gone = "";
    await page.goto("/search/keywords?q=socks");
    await keywords.getByRole("link", { name: "trail running socks", exact: true }).click();
    await page.getByRole("button", { name: "Delete this keyword" }).click();
    gone = page.url().split("/").at(-1)!;
    await page.getByRole("button", { name: "Delete the keyword" }).click();
    await expect.soft(page, "a deleted keyword's page goes back to the list").toHaveURL(/\/search\/keywords$/);
    gone = "";
  });

  await test.step("the test project is deleted again, through the console, and no longer listed", async () => {
    await page.goto("/search/settings");
    await page.getByLabel(`Type “${NAME}” to confirm`).fill(NAME);
    const deleted = page.waitForResponse((r) => r.request().method() === "POST" && r.url().includes("/delete"));
    gone = projectId!;
    await page.getByRole("button", { name: "Delete the project" }).click();
    expect((await deleted).ok()).toBe(true);
    await expect(page.getByLabel(`Type “${NAME}” to confirm`)).toHaveCount(0);
    await expect(page.getByText(`The project “${NAME}” is deleted.`)).toBeVisible();
    expect.soft(askedAgain, "nothing deleted is asked for again").toEqual([]);
    await page.goto("/search");
    await expect(page.getByRole("heading", { level: 1 })).toBeVisible();
    await expect(page.getByText(NAME)).toHaveCount(0);
  });
  expect(problems).toEqual([]);
});
