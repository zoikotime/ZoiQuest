import type { AiSearchReady } from "@/features/ai-search/schema";
import type { Scope } from "@/lib/scope";
import type { Source } from "@/lib/source";
import { scopeCatalog } from "./scope";

export const CRAWLED_AT = "2026-12-16T20:10:00Z";
export const SEARCH_AT = "2026-12-17T05:15:00Z";
export const LINKS_AT = "2026-12-14T09:30:00Z";
const LOGS_AT = "2026-12-17T05:40:00Z";
const FEED_AT = "2026-12-16T22:00:00Z";

/** Synthetic source statuses. The Overview, workspaces and evidence all use this list. */
export function sources(scope: Scope, ai: AiSearchReady | null): Source[] {
  const none = { status: "NOT_CONNECTED", updatedAt: null, coverage: "Nothing collected" } as const;
  const engines = scopeCatalog(scope).surfaces.map((surface): Source => {
    const base = { id: surface.id, name: surface.label, feeds: ["ai-search", "competitors"] as Source["feeds"] };
    if (!ai) return { ...base, status: "RIGHTS_BLOCKED", updatedAt: null, coverage: "Grant withdrawn" };
    if (surface.availability === "RIGHTS_BLOCKED") return { ...base, status: "RIGHTS_BLOCKED", updatedAt: null, coverage: surface.reason };
    if (surface.availability === "UNSUPPORTED") return { ...base, ...none, coverage: surface.reason };
    const segment = ai.segments.find((s) => s.surfaceId === surface.id);
    return {
      ...base,
      status: "PARTIAL",
      updatedAt: ai.meta.lastBatchAt,
      coverage: segment ? `${Math.round((segment.valid / segment.planned) * 100)}% of planned answers` : "Hidden by the Engine filter",
    };
  });
  const connected = (status: Source["status"], updatedAt: string, coverage: string) => (ai ? { status, updatedAt, coverage } : none);
  return [
    ...engines,
    { id: "gsc", name: "Google Search Console", feeds: ["search"], ...connected("PARTIAL", SEARCH_AT, "Top queries only, two days late") },
    { id: "crawl", name: "Site crawl", feeds: ["website"], ...connected("PARTIAL", CRAWLED_AT, "412 of 486 known pages") },
    { id: "feed", name: "Product feed", feeds: ["website"], ...connected("PARTIAL", FEED_AT, "Sampled products only") },
    { id: "logs", name: "Server logs", feeds: ["website"], ...connected("PARTIAL", LOGS_AT, "Verified agents only, gaps possible") },
    {
      id: "links",
      name: "Example link dataset",
      feeds: ["backlinks"],
      ...(ai && scope.market === "DE" ? { ...none, coverage: "Does not cover Germany" } : connected("REPORTING", LINKS_AT, "One source, not complete")),
    },
    { id: "publisher", name: "Publisher AI reports", feeds: ["ai-search"], ...none },
  ];
}
