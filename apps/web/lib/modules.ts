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
  /** A planned capability's page (in the menu, marked coming soon): what it will provide. */
  features?: { title: string; text: string }[];
}

const WEBSITE = { label: "Analyze a website", href: "/website" };

export const PENDING: Record<string, PendingModule> = {
  "/ai-search": {
    title: "AI Search Intelligence",
    shows: "How AI assistants and AI search engines talk about your brand: when they mention it, which sources they cite and how you compare.",
    needs: "An approved source of AI answers and a set of questions to track. Neither is connected yet.",
    instead: WEBSITE,
    features: [
      { title: "Brand visibility", text: "How often your brand appears in AI-generated answers to the questions you track." },
      { title: "Brand mentions", text: "What AI answers say about your brand, and in what context." },
      { title: "Citations", text: "Which pages AI answers cite as their sources, and whether yours are among them." },
      { title: "Competitor visibility", text: "How often your competitors appear in the same answers." },
      { title: "Opportunities", text: "Questions where AI answers leave your brand out, and what could change that." },
    ],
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
    title: "Search Intelligence",
    shows: "How your site performs in web search: the keywords people find you with, where you rank and where you could win more visitors.",
    needs: "A Google Search Console connection or an approved search data source. Neither is connected yet.",
    instead: WEBSITE,
    features: [
      { title: "Keyword research", text: "The searches your customers make, grouped by topic." },
      { title: "Rankings", text: "Where your pages rank for the keywords that matter to you, and how that changes." },
      { title: "Search performance", text: "Clicks, impressions and click-through rate for each page and search." },
      { title: "Search intent", text: "Whether each search is looking for information, a product or a particular site." },
      { title: "Keyword opportunities", text: "Searches where new or better pages could bring you more visitors." },
      { title: "Google Search Console", text: "Connect your Search Console account to bring in your own search data." },
    ],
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
    title: "Backlink Intelligence",
    shows: "Which websites link to yours, how much those links are worth and how they change over time.",
    needs: "A licensed backlink data source. None is connected yet, and ZoiQuest never estimates backlink counts.",
    instead: { label: "See a site's outgoing links", href: "/website" },
    features: [
      { title: "Backlink profile", text: "The links pointing to your site, and the pages they point to." },
      { title: "Referring domains", text: "The websites that link to you, and how many links each one gives." },
      { title: "Link quality", text: "Whether each linking site is trustworthy and relevant to yours." },
      { title: "Gained and lost links", text: "The links you have gained and lost since the last check." },
      { title: "Link opportunities", text: "Sites that link to your competitors but not to you." },
    ],
  },
  "/competitors": {
    title: "Competitor Intelligence",
    shows: "How your site compares with your competitors: who they are, the searches you share and where they are ahead.",
    needs: "Search and AI Search data for you and your competitors, which are not connected yet. Competitors' websites can already be analysed in Website Intelligence.",
    instead: { label: "Analyze a competitor's website", href: "/website" },
    features: [
      { title: "Competitor discovery", text: "The sites that compete with you for the same searches and answers." },
      { title: "Keyword overlap", text: "The keywords you share with each competitor, and the ones only they rank for." },
      { title: "Visibility comparison", text: "How often you appear in search and AI answers compared with them." },
      { title: "Content gaps", text: "Topics your competitors cover that your site does not." },
      { title: "Competitive opportunities", text: "Where you could overtake a competitor with the least effort." },
    ],
  },
  "/content-optimization": {
    title: "Content Intelligence and Optimization",
    shows: "How good your pages' content is, which topics it covers and what to improve first.",
    needs: "Search and AI Search data, which are not connected yet. Today, each website report already checks its pages' content.",
    instead: { label: "Open Website Intelligence", href: "/website" },
    features: [
      { title: "Content quality", text: "How complete, clear and useful each page's content is." },
      { title: "Topic coverage", text: "Which topics your site covers well, and which only in passing." },
      { title: "On-page optimization", text: "Titles, headings and text matched to what people search for." },
      { title: "Content gaps", text: "Questions and topics your audience looks for that your pages do not answer." },
      { title: "Improvement recommendations", text: "Specific changes for each page, ordered by their likely impact." },
    ],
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
