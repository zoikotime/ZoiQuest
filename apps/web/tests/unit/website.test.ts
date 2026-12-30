import { describe, expect, it } from "vitest";
import { acceptsChange, apiPath } from "@/lib/api-proxy";
import { formatCount } from "@/lib/format";
import { findNavItem } from "@/lib/navigation";
import {
  ANALYSIS_STATE,
  CHECK_STATE,
  PATTERN_KIND,
  availabilityNote,
  checkDetail,
  clicksText,
  coverageText,
  depthIsExact,
  depthNote,
  depthText,
  evidenceLabel,
  fixesText,
  groupText,
  isActive,
  issuesByCategory,
  linkCheckReasons,
  morePages,
  pathOf,
  publicAvailabilityText,
  query,
  scoreNotes,
  scoreOutOf,
  scoreTitle,
  siteStatusText,
  stageBar,
  subjectText,
  topTopics,
  userEvidence,
  words,
  type LinkCheckKind,
  type RuleResult,
  type Score,
} from "@/lib/website";

describe("the API proxy", () => {
  it("forwards only plain paths under v1", () => {
    expect(apiPath(["v1", "orgs", "0d1e", "sites"])).toBe("v1/orgs/0d1e/sites");
    expect(apiPath(["v1", "me"])).toBe("v1/me");
    for (const bad of [
      ["v1"],
      ["health"],
      ["v2", "me"],
      ["v1", ".."],
      ["v1", "orgs", "..", "x"],
      ["v1", "."],
      ["v1", ""],
      ["v1", "orgs/../x"],
      ["v1", "orgs%2F..%2Fx"],
      ["v1", "orgs?x=1"],
      ["v1", "ørgs"],
    ]) {
      expect(apiPath(bad), bad.join("/")).toBeNull();
    }
  });

  it("refuses changes from another site", () => {
    const url = "http://localhost:3000/api/zq/v1/orgs/a/sites";
    const json = { "content-type": "application/json" };
    expect(acceptsChange("POST", new Headers({ ...json, origin: "http://localhost:3000", "sec-fetch-site": "same-origin" }), url)).toBe(true);
    expect(acceptsChange("POST", new Headers(json), url)).toBe(true);
    expect(acceptsChange("POST", new Headers({ ...json, origin: "https://evil.example" }), url)).toBe(false);
    expect(acceptsChange("POST", new Headers({ ...json, "sec-fetch-site": "cross-site" }), url)).toBe(false);
    expect(acceptsChange("POST", new Headers({ ...json, "sec-fetch-site": "same-site" }), url)).toBe(false);
    // A form or text/plain request needs no preflight, so it is refused.
    expect(acceptsChange("POST", new Headers({ "content-type": "text/plain", origin: "http://localhost:3000" }), url)).toBe(false);
    expect(acceptsChange("POST", new Headers({ origin: "http://localhost:3000" }), url)).toBe(false);
    expect(acceptsChange("DELETE", new Headers({ origin: "http://localhost:3000" }), url)).toBe(true);
  });

  it("accepts the console's own page under every loopback name, and nothing else", () => {
    // Next.js gives the route its own host name (localhost), whatever address the browser used, so a
    // page opened at 127.0.0.1 or [::1] on the console's port is the console too.
    const url = "http://localhost:3000/api/zq/v1/orgs/a/sites";
    const json = { "content-type": "application/json", "sec-fetch-site": "same-origin" };
    for (const own of ["http://localhost:3000", "http://127.0.0.1:3000", "http://[::1]:3000"]) {
      expect(acceptsChange("POST", new Headers({ ...json, origin: own }), url), own).toBe(true);
    }
    for (const other of [
      "http://127.0.0.1:8010",
      "http://localhost:3001",
      "https://localhost:3000",
      "http://127.0.0.2:3000",
      "http://localhost.evil.example:3000",
      "http://evil.example:3000",
      "http://127.0.0.1:3001",
      "https://127.0.0.1:3000",
      "http://127.0.0.1.evil.test:3000",
      "null",
    ]) {
      expect(acceptsChange("DELETE", new Headers({ origin: other }), url), other).toBe(false);
    }
    // A console served under its own name accepts only that name.
    const named = "https://console.example/api/zq/v1/orgs/a/sites";
    expect(acceptsChange("DELETE", new Headers({ origin: "https://console.example" }), named)).toBe(true);
    expect(acceptsChange("DELETE", new Headers({ origin: "http://localhost:3000" }), named)).toBe(false);
    expect(acceptsChange("DELETE", new Headers({ origin: "https://127.0.0.1" }), named)).toBe(false);
  });
});

describe("Website Intelligence words", () => {
  it("never shows a missing coverage as complete", () => {
    expect(coverageText(null)).toBe("Not recorded yet");
    expect(coverageText({ state: null, reason: null, basis: null })).toBe("Not recorded yet");
    expect(coverageText({ state: "complete", reason: null, basis: "recorded" })).toBe("Complete");
    expect(coverageText({ state: "partial", reason: "page_limit", basis: "recorded" })).toBe("Partial: the page limit was reached");
    expect(coverageText({ state: "partial", reason: "some_new_reason", basis: "recorded" })).toBe("Partial: some new reason");
    expect(coverageText({ state: "none", reason: "site_unreachable", basis: "recorded" })).toBe("None: the site could not be reached");
    // Results shown while the crawl runs cover the pages read so far.
    expect(coverageText({ state: "partial", reason: "in_progress", basis: "recorded" })).toBe("Partial: the crawl is still running");
  });

  it("names every kind of recurring cause, and says preliminary analyses are not final", () => {
    expect(Object.keys(PATTERN_KIND).sort()).toEqual(["section", "shared_value", "site_wide"]);
    expect(ANALYSIS_STATE.preliminary).toMatch(/final when the crawl ends/);
  });

  it("shows click depth honestly: an upper bound says so, and unknown is never 0", () => {
    expect(depthText({ clickDepth: 0, depthStatus: "exact" })).toBe("Home page");
    expect(depthText({ clickDepth: 3, depthStatus: "exact" })).toBe("3");
    expect(depthText({ clickDepth: 3, depthStatus: "at_most" })).toBe("At most 3");
    expect(depthText({ clickDepth: null, depthStatus: "unknown" })).toBe("Unknown");
    expect(depthText({ clickDepth: null, depthStatus: "not_linked" })).toBe("Not linked");
  });

  it("names a finding about no single page as the whole site, on every screen", () => {
    expect(subjectText("site")).toBe("Whole site");
    expect(subjectText("resource")).toBe("Resource");
  });

  it("builds queries from defined values only", () => {
    expect(query({ a: 1, b: null, c: undefined, d: "", e: "x y", f: false })).toBe("?a=1&e=x+y&f=false");
    expect(query({ a: null })).toBe("");
  });

  it("formats codes and addresses", () => {
    expect(words("coverage_incomplete")).toBe("Coverage incomplete");
    expect(words(null)).toBe("");
    expect(pathOf("https://www.example.com/a/b?c=1")).toBe("/a/b?c=1");
    expect(pathOf("https://www.example.com")).toBe("/");
    expect(pathOf("not a url")).toBe("not a url");
    expect(["queued", "running", "paused", "cancelling"].every(isActive)).toBe(true);
    expect(["completed", "cancelled", "failed"].some(isActive)).toBe(false);
  });

  it("counts in the singular for one", () => {
    expect(formatCount(1, "issues")).toBe("1 issue");
    expect(formatCount(1, "URLs")).toBe("1 URL");
    expect(formatCount(0, "pages")).toBe("0 pages");
    expect(formatCount(1200, "pages")).toBe("1,200 pages");
  });

  it("names the site's own rights as the reason a public crawl stopped or is partial", () => {
    const partial = (reason: string) => coverageText({ state: "partial", reason, basis: "recorded" });
    expect(partial("tdm_reserved")).toBe("Partial: the site reserves text and data mining rights for some or all of its pages");
    expect(partial("tdm_unreachable")).toBe("Partial: the site's text and data mining file could not be read");
    expect(partial("tdm_invalid")).toBe("Partial: the site's text and data mining file is not valid");
    expect(partial("opted_out")).toBe("Partial: the site's owner asked not to be analysed");
    expect(partial("public_analysis_off")).toBe("Partial: public analysis was switched off");
  });

  it("says why real third-party sites cannot be analysed, and what is still missing", () => {
    expect(publicAvailabilityText({ enabled: true, scope: "public_sites", reason: null, missing: [] })).toBeNull();
    const off = "Public analysis of third-party websites is switched off until the legal review is complete.";
    expect(publicAvailabilityText({ enabled: false, scope: "none", reason: "legal_review_pending", missing: [] })).toBe(off);
    // Local test sites can be analysed outside production, but real sites still cannot.
    expect(publicAvailabilityText({ enabled: true, scope: "local_test_sites_only", reason: "legal_review_pending" })).toBe(off);
    expect(
      publicAvailabilityText({ enabled: false, scope: "none", reason: "not_ready", missing: ["public_policy_version", "crawler_contact", "new_item"] }),
    ).toBe(
      "Public analysis is switched on but not ready. Still missing: the approved policy version, recorded after the legal review; " +
        "the contact address for site owners; new item.",
    );
    expect(publicAvailabilityText({ enabled: false, scope: "none", reason: "not_ready" })).toBe(
      "Public analysis is switched on but not ready. Still missing: not stated.",
    );
  });

  it("shows a revoked public site as opted out by its owner, and an owned one as revoked", () => {
    expect(siteStatusText("revoked", "public")).toBe("Owner opted out");
    expect(siteStatusText("revoked", "owned")).toBe("Revoked");
    expect(siteStatusText("revoked")).toBe("Revoked");
    expect(siteStatusText("authorized", "public")).toBe("Authorized");
    expect(siteStatusText("some_new_status", "public")).toBe("Some new status");
  });
});

describe("Website Intelligence in the menu", () => {
  it("files every report page under Websites", () => {
    for (const path of ["/website/sites/s1", "/website/sites/s1/crawls/c1", "/website/sites/s1/crawls/c1/issues"]) {
      expect(findNavItem(path)?.label, path).toBe("Websites");
    }
    expect(findNavItem("/website/public")?.label).toBe("Analyze a website");
    expect(findNavItem("/website")?.label).toBe("Analyze a website");
  });
});

describe("a crawl's progress steps", () => {
  it("draws a step that has not started as an empty bar, never a full one", () => {
    expect(stageBar("waiting", 0)).toEqual({ width: "0%", pulse: false });
    expect(stageBar("waiting", 0.6)).toEqual({ width: "0%", pulse: false });
  });

  it("fills a step under way by its share, and pulses a part when there is no measure yet", () => {
    expect(stageBar("active", 0.5)).toEqual({ width: "50%", pulse: false });
    expect(stageBar("active", 0.001)).toEqual({ width: "4%", pulse: false });
    expect(stageBar("active", 0)).toEqual({ width: "25%", pulse: true });
  });

  it("fills a finished step", () => {
    expect(stageBar("done", 0)).toEqual({ width: "100%", pulse: false });
  });
});

/** A check's result with nothing found, for the tests below to change. */
const result = (over: Partial<RuleResult>): RuleResult => ({
  ruleId: "canonical.target_error",
  title: "Canonical points to an error",
  group: "canonical",
  severity: "high",
  siteWide: false,
  state: "passed",
  subjects: 0,
  passed: 0,
  errors: 0,
  warnings: 0,
  notChecked: 0,
  notApplicable: 0,
  findings: 0,
  notCheckedReasons: {},
  notApplicableReasons: {},
  note: null,
  ...over,
});

describe("a crawl's checks", () => {
  it("names the five states a check can have, apart from each other", () => {
    expect(Object.keys(CHECK_STATE)).toEqual(["issues", "incomplete", "passed", "not_checked", "not_applicable"]);
    expect(Object.values(CHECK_STATE).map((s) => s.label)).toEqual(["Issues found", "Incomplete", "Passed", "Not checked", "Not applicable"]);
  });

  it("says what a check looked at when it had nothing to judge, and what it could not check", () => {
    const incomplete = result({ state: "incomplete", notChecked: 11, notApplicable: 50, notCheckedReasons: { not_crawled: 11 }, notApplicableReasons: { no_canonical: 50 } });
    expect(checkDetail(incomplete)).toBe("Nothing to judge: no canonical tag · 11 not checked: not read");
    const mixed = result({
      state: "incomplete",
      passed: 40,
      notChecked: 12,
      notCheckedReasons: { not_crawled: 10, blocked_by_robots: 2 },
      notApplicable: 3,
      notApplicableReasons: { redirect: 3 },
    });
    expect(checkDetail(mixed)).toBe("12 not checked: not read (10), blocked by robots.txt (2)");
    const notApplicable = result({ state: "not_applicable", notApplicable: 52, notApplicableReasons: { no_hreflang: 50, redirect: 2 } });
    expect(checkDetail(notApplicable)).toBe("Nothing to judge: no hreflang (50), redirects (2)");
    const unchecked = result({ state: "not_checked", notChecked: 48, notApplicable: 2, notCheckedReasons: { coverage_incomplete: 48 }, notApplicableReasons: { home_page: 1, not_in_sitemap: 1 } });
    expect(checkDetail(unchecked)).toBe("48 not checked: needs every page of the site");
    expect(checkDetail(result({ passed: 50 }))).toBeNull();
  });

  it("counts issues by category as the total of issues found does, one per finding", () => {
    // Five pages sharing one title are one issue; a check no longer used still counts.
    const rules = [
      result({ group: "metadata", errors: 5, findings: 1 }),
      result({ group: "metadata", errors: 2, findings: 2 }),
      result({ group: "content", warnings: 2, findings: 1 }),
      result({ group: "links", passed: 9 }),
      result({ group: null as unknown as string, title: null as unknown as string, errors: 1, findings: 1 }),
    ];
    const rows = issuesByCategory(rules);
    expect(rows).toEqual([
      { label: "Metadata", value: 3 },
      { label: "Content", value: 1 },
      { label: "Other checks", value: 1 },
    ]);
    expect(rows.reduce((sum, r) => sum + r.value, 0)).toBe(rules.reduce((sum, r) => sum + r.findings, 0));
  });
});

describe("the link and image checks", () => {
  const external: LinkCheckKind = {
    kind: "external_link",
    found: 14,
    requested: 8,
    ok: 6,
    redirected: 1,
    broken: 0,
    notVerifiable: 1,
    notVerifiableReasons: { http_403: 1 },
    notRequested: 6,
    notRequestedReasons: { robots: 5, robots_unreachable: 1 },
  };

  it("say why an address was not requested or not verified, as the report does", () => {
    expect(linkCheckReasons(external)).toEqual({ notRequested: "5 disallowed by robots.txt, 1 robots.txt could not be read", notVerifiable: "1 answered 403" });
    const cut = { ...external, notRequestedReasons: { over_limit: 40 }, notVerifiableReasons: { timeout: 2, new_reason: 1 } };
    expect(linkCheckReasons(cut)).toEqual({ notRequested: "40 over the crawl's limit of checks", notVerifiable: "2 timed out, 1 new reason" });
  });
});

describe("the health score", () => {
  const score = {
    value: 98,
    rulesCounted: 68,
    rulesWithIssues: 12,
    topDeductions: [
      { ruleId: "meta.title_duplicate", severity: "medium", passShare: 0.9, points: 0.8 },
      { ruleId: "retired.rule", severity: "low", passShare: 0.5, points: 0.5 },
      { ruleId: "content.thin", severity: "medium", passShare: 0.8, points: 0.4 },
    ],
  } as unknown as Score;

  it("counts checks, not issues, and names what lowered it most", () => {
    const titles = new Map([
      ["meta.title_duplicate", "Duplicate title"],
      ["content.thin", "Thin content"],
    ]);
    expect(scoreNotes(score, titles)).toEqual({
      counted: "12 of 68 scored checks found issues.",
      lowered: "Lowered most by: Duplicate title (medium), Thin content (medium).",
    });
    expect(scoreNotes({ ...score, topDeductions: [] }, titles).lowered).toBeNull();
  });

  it("says it is provisional for as long as its method is", () => {
    expect(scoreTitle("provisional")).toBe("Health score (provisional)");
    expect(scoreOutOf("provisional")).toBe("/ 100, provisional");
    expect(scoreTitle("withheld")).toBe("Health score");
  });
});

describe("where public analysis is available", () => {
  it("says nothing when any public website can be analysed, even while production waits for the review", () => {
    expect(availabilityNote({ enabled: true, scope: "public_sites", reason: null })).toBeNull();
    expect(availabilityNote({ enabled: true, scope: "development_public_sites", reason: "legal_review_pending" })).toBeNull();
  });

  it("says what limits it otherwise", () => {
    expect(availabilityNote({ enabled: true, scope: "local_test_sites_only", reason: "legal_review_pending" })).toBe(
      "Only the configured local test sites can be analysed on this setup.",
    );
    expect(availabilityNote({ enabled: false, scope: "none", reason: "legal_review_pending" })).toBe(
      "Public analysis of third-party websites is switched off until the legal review is complete.",
    );
    expect(availabilityNote({ enabled: false, scope: "none", reason: null })).toBe("Analysis of public websites is not available.");
  });
});

describe("click depth on a partial crawl", () => {
  it("knows which depths are exact", () => {
    expect(depthIsExact(9, true, undefined)).toBe(true);
    expect(depthIsExact(1, false, 2)).toBe(true);
    expect(depthIsExact(2, false, 2)).toBe(true);
    expect(depthIsExact(3, false, 2)).toBe(false);
    expect(depthIsExact(9, false, null)).toBe(true);
    // Analyses from before the bound was recorded: only an upper bound is known.
    expect(depthIsExact(0, false, undefined)).toBe(false);
  });

  it("warns only when a depth shown may be too high", () => {
    expect(depthNote(true, 2, 5)).toBeNull();
    expect(depthNote(false, 2, 2)).toBeNull();
    expect(depthNote(false, null, 7)).toBeNull();
    expect(depthNote(false, 1, 3)).toBe("Depths up to 1 click are exact; a page shown deeper may be closer, because some pages were not read.");
    expect(depthNote(false, undefined, 3)).toBe("On a partial crawl, a page may be closer than shown.");
  });

  it("counts clicks in words", () => {
    expect([0, 1, 2].map(clicksText)).toEqual(["0 clicks", "1 click", "2 clicks"]);
  });
});

describe("evidence for people", () => {
  it("leaves out record numbers and versions at every level, and changes nothing else", () => {
    const evidence = {
      value: "Rooms",
      crawlUrlId: 5710,
      pages: { items: [{ url: "https://a.example/", crawlUrlId: 5711 }, { url: "https://a.example/b", crawlUrlId: 5712 }], total: 2 },
      nested: [{ snapshotId: 3, extractorVersion: "4", similarity: 0.98 }],
      httpStatus: null,
    };
    expect(userEvidence(evidence)).toEqual({
      value: "Rooms",
      pages: { items: [{ url: "https://a.example/" }, { url: "https://a.example/b" }], total: 2 },
      nested: [{ similarity: 0.98 }],
      httpStatus: null,
    });
    expect(evidence.crawlUrlId).toBe(5710); // the stored evidence itself is untouched
  });

  it("names values in plain words", () => {
    const labels = ["url", "finalUrl", "httpStatus", "titleChars", "jsonLd", "h1Count", "sizeKb", "homePageRendered"].map(evidenceLabel);
    expect(labels).toEqual(["Address", "Final address", "HTTP status", "Title characters", "JSON-LD", "H1 count", "Size (KB)", "Home page rendered"]);
  });
});

describe("recommendation examples", () => {
  const group = { findingId: 1, subject: "group", url: null };

  it("name the pages of a group and what they share", () => {
    const pages = ["https://a.example/", "https://a.example/b"];
    expect(groupText({ ...group, pages, pagesTotal: 5, shared: { field: "title", value: "Rooms" } })).toBe("5 pages share the title “Rooms”");
    expect(groupText({ ...group, pages, pagesTotal: 2, shared: null })).toBe("2 pages");
    expect(groupText({ ...group, pages: null, pagesTotal: null, shared: null })).toBeNull();
    expect(morePages({ ...group, pages, pagesTotal: 5, shared: null })).toBe(3);
    expect(morePages({ ...group, pages, pagesTotal: 2, shared: null })).toBe(0);
  });
});

describe("fixes", () => {
  it("are counted apart from the issues they cover", () => {
    expect(fixesText([{ findings: 60 }, { findings: 1 }])).toBe("2 fixes for 61 issues");
    expect(fixesText([{ findings: 1200 }])).toBe("1 fix for 1,200 issues");
    expect(fixesText([{ findings: 1 }])).toBe("1 fix for 1 issue");
    expect(fixesText([])).toBe("What to fix");
  });
});

describe("the site's topics", () => {
  it("are the most relevant ones, listed by the pages that use them", () => {
    const topics = [
      { term: "rooms", pages: 12, weight: 9 },
      { term: "booking", pages: 30, weight: 8 },
      { term: "city", pages: 30, weight: 7 },
      { term: "breakfast", pages: 45, weight: 1 },
    ];
    expect(topTopics(topics, 3).map((t) => t.term)).toEqual(["booking", "city", "rooms"]);
    expect(topics[0].term).toBe("rooms"); // the data keeps its order
  });
});
