import type { BrowserContext } from "@playwright/test";
import type { NextStep, Overview, PerformanceSummary, Project } from "../../lib/search";
import type { SiteOverview, WebsiteOverview } from "../../lib/website";

// The console with a test identity (playwright.config.ts), whose requests the test answers instead of an
// API. Fictional organizations, websites and figures.
export const IDENTIFIED = `http://localhost:${Number(process.env.E2E_PORT ?? 3100) + 1}`;

export const NORTH = { id: "1a1f0a34-0d5b-4d1c-8d7e-3f0b6f1c2a01", name: "North Outdoor", role: "admin" };
export const SOUTH = { id: "2b2e1b45-1e6c-4e2d-9e8f-4a1c7a2d3b02", name: "South Travel", role: "member" };

/** An answer other than a success. */
export class Refused {
  constructor(
    readonly status: number,
    readonly message: string,
  ) {}
}

/** The API's answers by their path below /api/zq/v1. A test may change one between two steps. */
export type Answers = Record<string, unknown>;

/** Answers every request of the browser's tabs, and lists what was asked. What has no answer is not found, as in the API. */
export async function answer(context: BrowserContext, answers: Answers): Promise<string[]> {
  const asked: string[] = [];
  await context.route("**/api/zq/v1/**", async (route) => {
    const path = new URL(route.request().url()).pathname.replace("/api/zq/v1", "");
    asked.push(path);
    const given = path in answers ? await answers[path] : new Refused(404, "Not found.");
    if (given instanceof Refused) {
      await route.fulfill({ status: given.status, json: { error: { code: "refused", message: given.message, requestId: null } } });
    } else {
      await route.fulfill({ json: given });
    }
  });
  return asked;
}

export const me = (...organizations: { id: string; name: string; role: string }[]) => ({
  user: { id: "9f8e7d6c-5b4a-4938-8271-605f4e3d2c1b", email: "person@example.test", displayName: null, testIdentity: true },
  organizations,
});

let made = 0;
const newId = () => `c0ffee00-0000-4000-8000-${String(++made).padStart(12, "0")}`;

/** A website with its last analysis, or without one when `analysed` is null. */
export function site(host: string, analysed: { day: string; score: number | null; critical: number; high: number; issues: number } | null): SiteOverview {
  const crawlId = newId();
  return {
    site: {
      id: newId(),
      mode: "public",
      publicPurpose: null,
      origin: `https://${host}`,
      host,
      status: "authorized",
      dataClass: "C1",
      proofMethod: null,
      verifiedAt: null,
      proofExpiresAt: null,
      sourceGrantId: null,
      createdAt: "2026-12-01T08:00:00+00:00",
    },
    latestCrawl: analysed && {
      id: crawlId,
      status: "completed",
      mode: "public",
      createdAt: `${analysed.day}T09:00:00+00:00`,
      finishedAt: `${analysed.day}T09:20:00+00:00`,
      endReason: "finished",
      coverage: { state: "complete", reason: null } as NonNullable<SiteOverview["latestCrawl"]>["coverage"],
      pagesCompleted: 40,
      pagesFailed: 0,
    },
    latestChecked: analysed && {
      crawlId,
      runId: 1,
      finishedAt: `${analysed.day}T09:21:00+00:00`,
      rulesetVersion: "10",
      outdated: false,
      findings: {
        critical: { errors: analysed.critical, warnings: 0 },
        high: { errors: analysed.high, warnings: 0 },
        low: { errors: 0, warnings: analysed.issues - analysed.critical - analysed.high },
      },
      findingsTotal: analysed.issues,
      rules: {},
      score: { state: analysed.score === null ? "withheld" : "provisional", value: analysed.score, withheldReason: null, method: "rule-pass-share-1" },
    },
  };
}

export function websites(...sites: SiteOverview[]): WebsiteOverview {
  const issues = (severity: string) => sites.reduce((sum, s) => sum + (s.latestChecked?.findings[severity]?.errors ?? 0), 0);
  return {
    totals: { owned: 0, ownedAuthorized: 0, public: sites.length, crawlsActive: 0, critical: issues("critical"), high: issues("high") },
    sites,
    recent: sites.flatMap(({ site: { id, origin, mode }, latestCrawl: crawl }) =>
      crawl ? [{ crawlId: crawl.id, siteId: id, origin, mode, status: crawl.status, createdAt: crawl.createdAt, startedAt: crawl.createdAt, finishedAt: crawl.finishedAt }] : [],
    ),
    publicAnalysis: { enabled: true, scope: "public_sites", reason: null } as WebsiteOverview["publicAnalysis"],
  };
}

export const project = (name: string, keywordCount: number): Project => ({
  id: newId(),
  name,
  language: "en",
  country: "GB",
  category: null,
  brandTerms: [],
  siteUrl: null,
  siteUrlChecked: false,
  gscPropertyId: null,
  createdAt: "2026-12-02T08:00:00+00:00",
  updatedAt: null,
  keywordCount,
});

/** A project's overview, as far as the console's Overview reads it. */
export const research = (of: Project, nextSteps: NextStep[]) =>
  ({
    project: of,
    nextSteps,
    keywords: { total: of.keywordCount, byOrigin: { user: of.keywordCount }, withImportedMetrics: 0 },
    mapping: { mappedKeywords: 0, unmappedKeywords: of.keywordCount, pages: 0 },
    clusters: null,
    opportunities: { open: 0, byKind: {}, recent: [] },
  }) as unknown as Overview;

/** Search figures of December against November, as far as the console's Overview reads them. */
export function measured(clicks: number, before: number): PerformanceSummary {
  const figures = (of: number) => ({ rows: 9, clicks: of, impressions: of * 20, ctr: 0.05, position: 8.4, stated: { clicks: 9, impressions: 9, position: 9 } });
  return {
    available: true,
    source: "import",
    property: null,
    import: { id: newId(), fileName: "december.csv", declaredSource: null },
    previousImport: null,
    period: { start: "2026-12-01", end: "2026-12-28", days: 28 },
    previousPeriod: { start: "2026-11-03", end: "2026-11-30", days: 28 },
    totals: figures(clicks),
    previousTotals: figures(before),
    difference: { clicks: clicks - before, impressions: (clicks - before) * 20, ctr: 0, position: 0 },
    percentChange: { clicks: ((clicks - before) / before) * 100, impressions: ((clicks - before) / before) * 100 },
    recentDays: null,
    comparison: { available: true },
    trend: [],
  } as unknown as PerformanceSummary;
}

export const unmeasured = { available: false, reason: "no_performance", source: null, imports: [] };

/** What an organization's Overview reads. */
export function organization(id: string, { sites = websites(), projects = [] as Project[] } = {}): Answers {
  return { [`/orgs/${id}/website/overview`]: sites, [`/orgs/${id}/search/projects`]: { items: projects } };
}
