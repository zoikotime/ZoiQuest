import type { NavIcon } from "./navigation";
import type { Gate } from "./release";

export const WORKSPACE_IDS = ["ai-search", "search", "website", "backlinks", "competitors", "content-optimization"] as const;
export type WorkspaceId = (typeof WORKSPACE_IDS)[number];

export interface Workspace {
  id: WorkspaceId;
  href: string;
  icon: NavIcon;
  name: string;
  short: string;
  question: string;
  description: string;
  /** What real data would need. Nothing is connected today. */
  needs: string;
  needsShort: string;
  gate: Gate;
  /** True when the gate is only a proposal. */
  gateProposed: boolean;
  /** Approved sections that are not built yet. They are listed, never linked. */
  planned: [name: string, purpose: string][];
}

const define = (id: WorkspaceId, rest: Omit<Workspace, "id" | "href">): Workspace => ({ id, href: `/${id}`, ...rest });

/** The six core capabilities, in menu order. */
export const WORKSPACES: Record<WorkspaceId, Workspace> = {
  "ai-search": define("ai-search", {
    icon: "ai-search",
    name: "AI Search Intelligence",
    short: "AI Search",
    question: "How do AI answers present the brand?",
    description: "How AI answers present the brand, and how far the evidence goes.",
    needs: "a signed source grant for each AI engine",
    needsShort: "a signed source grant for each engine",
    gate: "G1",
    gateProposed: false,
    planned: [
      ["Answers", "Read and search every captured answer"],
      ["Mentions", "Where and how the brand is named"],
      ["Citations", "Which answers cite the brand's pages"],
      ["Questions", "Results for each monitored question"],
    ],
  }),
  search: define("search", {
    icon: "search",
    name: "Search Intelligence",
    short: "Search",
    question: "How does the brand perform in web search?",
    description: "Web search performance on owned sites. Search volume is never presented as AI question volume.",
    needs: "the customer's Search Console access. Volume, difficulty and competitor rankings also need licensed data",
    needsShort: "the customer's Search Console access",
    gate: "G2",
    gateProposed: true,
    planned: [
      ["Keywords", "Research, intent and search results for each keyword"],
      ["Topics", "Keywords grouped by meaning"],
      ["Rankings", "Positions over time"],
      ["Performance", "Clicks and impressions by page, query and country"],
    ],
  }),
  website: define("website", {
    icon: "website",
    name: "Website Intelligence",
    short: "Website",
    question: "Can search engines and AI agents read the site?",
    description: "What a crawl of the verified site found, and how AI agents reach it.",
    needs: "proof that the customer owns the site",
    needsShort: "proof of site ownership",
    gate: "G2",
    gateProposed: true,
    planned: [
      ["Pages", "Every page, with its metadata and links"],
      ["Technical audit", "Indexing, schema, metadata and internal links"],
      ["AI crawler readiness", "What AI crawlers can and cannot reach"],
      ["Changes", "What changed between crawls"],
    ],
  }),
  backlinks: define("backlinks", {
    icon: "backlinks",
    name: "Backlink Intelligence",
    short: "Backlinks",
    question: "Who links to the site, and what changed?",
    description: "Links found by a named source. No source sees the complete backlink profile.",
    needs: "a licensed link dataset, or files from the customer",
    needsShort: "a licensed link source or customer files",
    gate: "G3",
    gateProposed: true,
    planned: [
      ["Links", "Every link found, with its source"],
      ["Referring domains", "The sites behind the links"],
      ["New & lost", "Changes and history"],
    ],
  }),
  competitors: define("competitors", {
    icon: "competitors",
    name: "Competitor Intelligence",
    short: "Competitors",
    question: "Where are others ahead?",
    description: "Comparisons made only on the same questions, engines and market.",
    needs: "AI source grants, and a rights review before any competitor site is monitored",
    needsShort: "AI source grants and a rights review",
    gate: "G3",
    gateProposed: true,
    planned: [
      ["Directory", "The competitors to compare with"],
      ["Comparison", "Domains, keywords, AI visibility and backlinks"],
      ["Changes", "What changed on competitor sites"],
    ],
  }),
  "content-optimization": define("content-optimization", {
    icon: "content",
    name: "Content Optimization",
    short: "Content Optimization",
    question: "What should be improved first?",
    description: "Recommendations from all five intelligence areas, each with its evidence.",
    needs: "validated findings from the other five areas",
    needsShort: "findings from the other five areas",
    gate: "G3",
    gateProposed: true,
    planned: [
      ["Content gaps", "Topics people look for that the site does not cover"],
      ["Briefs", "What to write or change, and why"],
      ["Tracking", "What was done, and what happened next"],
    ],
  }),
};
export const WORKSPACE_LIST = WORKSPACE_IDS.map((id) => WORKSPACES[id]);
