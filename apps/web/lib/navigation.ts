import type { Gate } from "./release";

export type NavIcon =
  | "overview" | "ai-search" | "search" | "website" | "backlinks" | "competitors" | "content"
  | "observations" | "authority" | "cohorts" | "actions" | "missions" | "experiments" | "rights" | "billing";

export interface NavLink {
  label: string;
  href: string;
}
/** A page inside a menu item. Only built pages are listed, never planned ones. */
export interface NavSection extends NavLink {
  gate?: Gate;
  tabs?: NavLink[];
}
export interface NavItem extends NavLink {
  icon: NavIcon;
  gate: Gate;
  sections?: NavSection[];
}
export interface NavGroup {
  /** Null for Overview, which stands on its own. */
  label: string | null;
  collapsible?: boolean;
  items: NavItem[];
}

/** The main menu: core capabilities first, then supporting areas. */
export const NAVIGATION: NavGroup[] = [
  { label: null, items: [{ label: "Overview", href: "/overview", icon: "overview", gate: "G1" }] },
  {
    label: "Core Intelligence",
    items: [
      {
        label: "AI Search",
        href: "/ai-search",
        icon: "ai-search",
        gate: "G1",
        sections: [
          { label: "Overview", href: "/ai-search" },
          { label: "Answers", href: "/ai-search/answers" },
          { label: "Mentions", href: "/ai-search/mentions" },
          { label: "Citations", href: "/ai-search/citations" },
          { label: "Questions", href: "/ai-search/questions" },
          { label: "Engine comparison", href: "/ai-search/engines" },
          {
            label: "Shopping & paid",
            href: "/ai-search/paid",
            gate: "G2",
            tabs: [
              { label: "Paid vs organic", href: "/ai-search/paid" },
              { label: "Commerce readiness", href: "/ai-search/paid/readiness" },
              { label: "Feed & checkout parity", href: "/ai-search/paid/parity" },
            ],
          },
        ],
      },
      { label: "Search", href: "/search", icon: "search", gate: "G1" },
      {
        label: "Website",
        href: "/website",
        icon: "website",
        gate: "G1",
        sections: [
          { label: "Overview", href: "/website" },
          { label: "Websites", href: "/website/sites" },
          { label: "Public analysis", href: "/website/public" },
          {
            label: "Agent traffic",
            href: "/website/agent-traffic",
            gate: "G2",
            tabs: [
              { label: "Verified traffic", href: "/website/agent-traffic" },
              { label: "Retrieval failures", href: "/website/agent-traffic/failures" },
            ],
          },
        ],
      },
      { label: "Backlinks", href: "/backlinks", icon: "backlinks", gate: "G1" },
      { label: "Competitors", href: "/competitors", icon: "competitors", gate: "G1" },
      {
        label: "Content Optimization",
        href: "/content-optimization",
        icon: "content",
        gate: "G1",
        sections: [
          { label: "Recommendations", href: "/content-optimization" },
          { label: "Opportunities", href: "/content-optimization/opportunities", gate: "G2" },
        ],
      },
    ],
  },
  {
    label: "Evidence",
    collapsible: true,
    items: [
      { label: "Observations", href: "/observations", icon: "observations", gate: "G1" },
      { label: "Authority & Citations", href: "/authority-citations", icon: "authority", gate: "G2" },
      { label: "Question Cohorts", href: "/question-cohorts", icon: "cohorts", gate: "G1" },
    ],
  },
  {
    label: "Operate",
    collapsible: true,
    items: [
      {
        label: "Actions",
        href: "/actions",
        icon: "actions",
        gate: "G3",
        sections: [
          { label: "Approvals", href: "/actions" },
          { label: "Deployment History", href: "/actions/deployments" },
        ],
      },
      {
        label: "AI Missions",
        href: "/ai-missions",
        icon: "missions",
        gate: "G2",
        sections: [
          { label: "Missions", href: "/ai-missions" },
          { label: "Spend controls", href: "/ai-missions/spend" },
        ],
      },
      {
        label: "Experiments & Reports",
        href: "/experiments",
        icon: "experiments",
        gate: "G4",
        sections: [
          { label: "Experiments", href: "/experiments" },
          { label: "Outcome ledger", href: "/experiments/outcomes" },
          { label: "Reports", href: "/experiments/reports" },
        ],
      },
    ],
  },
  {
    label: "Govern",
    collapsible: true,
    items: [
      { label: "Connections & Rights", href: "/connections-rights", icon: "rights", gate: "G1" },
      {
        label: "Account & Billing",
        href: "/account-billing",
        icon: "billing",
        gate: "G2",
        sections: [
          { label: "Plans & capacity", href: "/account-billing" },
          { label: "Usage & credits", href: "/account-billing/usage" },
          { label: "Entitlements", href: "/account-billing/entitlements" },
        ],
      },
    ],
  },
];

export const NAV_ITEMS = NAVIGATION.flatMap((group) => group.items.map((item) => ({ ...item, group: group.label })));

/** Every page in the menu, with the release gate that applies to it. */
export const NAV_PAGES = NAV_ITEMS.flatMap((item) =>
  (item.sections ?? [item]).flatMap((section: NavSection) =>
    (section.tabs ?? [section]).map(({ href }) => ({ href, gate: section.gate ?? item.gate })),
  ),
);

/** Addresses from the first menu. `next.config.ts` sends each one to its new page. */
export const MOVED_PAGES: [from: string, to: string][] = [
  ["/discovery", "/ai-search/engines"],
  ["/paid-commerce", "/ai-search/paid"],
  ["/paid-commerce/readiness", "/ai-search/paid/readiness"],
  ["/paid-commerce/parity", "/ai-search/paid/parity"],
  ["/agent-traffic", "/website/agent-traffic"],
  ["/agent-traffic/failures", "/website/agent-traffic/failures"],
  ["/opportunities", "/content-optimization/opportunities"],
  ["/approvals", "/actions"],
  ["/deployments", "/actions/deployments"],
  ["/authority-graph", "/authority-citations"],
  ["/reports", "/experiments/reports"],
];

const contains = (href: string, pathname: string) => pathname === href || pathname.startsWith(`${href}/`);

export function findNavItem(pathname: string) {
  return NAV_ITEMS.find((item) => contains(item.href, pathname));
}

/** The most specific section, so a workspace's first page is not always active. */
export function findSection(item: NavItem | undefined, pathname: string) {
  return item?.sections
    ?.filter((section) => contains(section.href, pathname))
    .sort((a, b) => b.href.length - a.href.length)[0];
}
