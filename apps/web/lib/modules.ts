/**
 * The console's areas that have no data source yet: what each page will show, and what it needs.
 * They show this instead of figures, so nothing that has not been measured is ever displayed.
 */
export interface PendingModule {
  title: string;
  shows: string;
  needs: string;
  /** A working page that covers part of it today. */
  instead?: { label: string; href: string };
}

const WEBSITE = { label: "Analyze a website", href: "/website" };

export const PENDING: Record<string, PendingModule> = {
  "/ai-search": {
    title: "AI Search",
    shows: "How AI answer engines mention, cite and describe the brand, for an approved set of questions.",
    needs: "An approved answer-engine data source and question set. None is connected yet.",
    instead: WEBSITE,
  },
  "/ai-search/answers": {
    title: "Answers",
    shows: "Each AI answer collected for the tracked questions, with the brands and sources it names.",
    needs: "An approved answer-engine data source. None is connected yet.",
  },
  "/ai-search/mentions": {
    title: "Mentions",
    shows: "How often, and how, AI answers mention the brand and its competitors.",
    needs: "Collected AI answers. None is connected yet.",
  },
  "/ai-search/citations": {
    title: "Citations",
    shows: "Which pages AI answers cite as their sources, and whether the brand's own pages are among them.",
    needs: "Collected AI answers. None is connected yet.",
  },
  "/ai-search/questions": {
    title: "Questions",
    shows: "The questions tracked across AI engines, and how answers to them change.",
    needs: "An approved question set. None is set up yet.",
  },
  "/ai-search/engines": {
    title: "Engine comparison",
    shows: "How the brand appears in each AI engine for the same questions.",
    needs: "Collected answers from more than one engine. None is connected yet.",
  },
  "/ai-search/paid": {
    title: "Paid vs organic",
    shows: "Sponsored placements beside organic mentions in AI shopping answers.",
    needs: "An approved shopping-answer data source. None is connected yet.",
  },
  "/ai-search/paid/readiness": {
    title: "Commerce readiness",
    shows: "Whether product data is ready for AI shopping answers.",
    needs: "A product feed connection. None is connected yet.",
  },
  "/ai-search/paid/parity": {
    title: "Feed & checkout parity",
    shows: "Whether product feeds match what the checkout shows.",
    needs: "A product feed and checkout connection. None is connected yet.",
  },
  "/search": {
    title: "Search",
    shows: "Rankings, impressions and clicks in web search, by query and page.",
    needs: "A Search Console connection or an approved search data source. None is connected yet.",
    instead: WEBSITE,
  },
  "/website/agent-traffic": {
    title: "Verified agent traffic",
    shows: "Visits from AI crawlers and agents to the site, verified against their published addresses.",
    needs: "The site's server logs or a CDN connection. None is connected yet.",
    instead: WEBSITE,
  },
  "/website/agent-traffic/failures": {
    title: "Retrieval failures",
    shows: "Requests from AI crawlers and agents that failed, by page and reason.",
    needs: "The site's server logs or a CDN connection. None is connected yet.",
    instead: WEBSITE,
  },
  "/backlinks": {
    title: "Backlinks",
    shows: "Sites that link to the brand's site, and how those links change.",
    needs: "A licensed backlink data source. None is connected, and ZoiQuest never estimates backlink counts.",
    instead: { label: "See a site's outgoing links", href: "/website" },
  },
  "/competitors": {
    title: "Competitors",
    shows: "How competitors compare with the brand on the same questions and pages.",
    needs: "AI Search data for shared questions. Competitor websites can already be analysed in Website Intelligence.",
    instead: { label: "Analyze a competitor's website", href: "/website" },
  },
  "/content-optimization": {
    title: "Content Optimization",
    shows: "Content recommendations drawn from every module, ordered by impact.",
    needs: "Data from AI Search and Search. Today, each website crawl has its own content analysis and recommendations.",
    instead: { label: "Open Website Intelligence", href: "/website" },
  },
  "/content-optimization/opportunities": {
    title: "Content opportunities",
    shows: "Topics and questions where new or better content could be found.",
    needs: "Search demand and AI Search data. Neither is connected yet.",
    instead: { label: "Open Website Intelligence", href: "/website" },
  },
  "/observations": {
    title: "Observations",
    shows: "Every stored observation from AI answers and search, with its evidence.",
    needs: "AI Search or Search data. Neither is connected yet.",
  },
  "/authority-citations": {
    title: "Authority & Citations",
    shows: "Which sources AI engines trust for the brand's topics.",
    needs: "Collected AI answers and citations. None is connected yet.",
  },
  "/question-cohorts": {
    title: "Question Cohorts",
    shows: "The approved question sets that AI Search tracks, by market and language.",
    needs: "An approved question set. None is set up yet.",
  },
  "/actions": {
    title: "Approvals",
    shows: "Changes waiting for approval before they are published.",
    needs: "A connection that can publish changes. None is set up yet.",
  },
  "/actions/deployments": {
    title: "Deployment History",
    shows: "Changes that were published, when, and by whom.",
    needs: "A connection that can publish changes. None is set up yet.",
  },
  "/ai-missions": {
    title: "AI Missions",
    shows: "Automated research tasks and their results.",
    needs: "The mission engine, which is not built yet.",
  },
  "/ai-missions/spend": {
    title: "Spend controls",
    shows: "Budgets and spending of automated tasks.",
    needs: "The mission engine, which is not built yet.",
  },
  "/experiments": {
    title: "Experiments",
    shows: "Changes measured over time against a baseline.",
    needs: "Measurements from the other modules over time. None is recorded yet.",
  },
  "/experiments/outcomes": {
    title: "Outcome ledger",
    shows: "The measured result of every finished experiment.",
    needs: "Finished experiments. None exists yet.",
  },
  "/experiments/reports": {
    title: "Reports",
    shows: "Reports built from measured results, to share.",
    needs: "Measured results. Website crawls can already be compared on each website's page.",
    instead: { label: "Open Website Intelligence", href: "/website" },
  },
  "/connections-rights": {
    title: "Connections & Rights",
    shows: "Data source connections, and the rights under which each may be used.",
    needs: "Connections are not built yet. Website crawls record their own rights checks: robots.txt and opt-outs.",
  },
  "/account-billing": {
    title: "Plans & capacity",
    shows: "The organization's plan and its capacity.",
    needs: "Billing, which is not built yet.",
  },
  "/account-billing/usage": {
    title: "Usage & credits",
    shows: "What the organization has used, by module.",
    needs: "Billing, which is not built yet. Website crawl limits are shown on the Public analysis page.",
    instead: { label: "Open Public analysis", href: "/website/public" },
  },
  "/account-billing/entitlements": {
    title: "Entitlements",
    shows: "Which modules and limits the plan includes.",
    needs: "Billing, which is not built yet.",
  },
};
