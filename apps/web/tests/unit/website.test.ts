import { describe, expect, it } from "vitest";
import { acceptsChange, apiPath } from "@/lib/api-proxy";
import { findNavItem, findSection } from "@/lib/navigation";
import {
  ANALYSIS_STATE,
  PATTERN_KIND,
  coverageText,
  depthText,
  isActive,
  pathOf,
  publicAvailabilityText,
  query,
  siteStatusText,
  words,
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
    ]) {
      expect(acceptsChange("DELETE", new Headers({ origin: other }), url), other).toBe(false);
    }
    // A console served under its own name accepts only that name.
    const named = "https://console.example/api/zq/v1/orgs/a/sites";
    expect(acceptsChange("DELETE", new Headers({ origin: "https://console.example" }), named)).toBe(true);
    expect(acceptsChange("DELETE", new Headers({ origin: "http://localhost:3000" }), named)).toBe(false);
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
    expect(depthText({ clickDepth: 0, depthStatus: "exact" })).toBe("0");
    expect(depthText({ clickDepth: 3, depthStatus: "exact" })).toBe("3");
    expect(depthText({ clickDepth: 3, depthStatus: "at_most" })).toBe("At most 3");
    expect(depthText({ clickDepth: null, depthStatus: "unknown" })).toBe("Unknown");
    expect(depthText({ clickDepth: null, depthStatus: "not_linked" })).toBe("Not linked");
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
  it("files every analysis page under Websites", () => {
    const item = findNavItem("/website/sites/s1/crawls/c1/issues");
    expect(item?.label).toBe("Website");
    expect(findSection(item, "/website/sites/s1/crawls/c1/issues")?.label).toBe("Websites");
    expect(findSection(item, "/website/public")?.label).toBe("Public analysis");
    expect(findSection(item, "/website")?.label).toBe("Overview");
  });
});
