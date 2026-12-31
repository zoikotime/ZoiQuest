export type NavIcon =
  | "overview" | "ai-search" | "search" | "website" | "backlinks" | "competitors" | "content"
  | "observations" | "authority" | "cohorts" | "actions" | "missions" | "experiments" | "rights" | "billing"
  | "analyze" | "import" | "performance" | "opportunities" | "planning" | "reports" | "settings";

export interface NavLink {
  label: string;
  href: string;
}
/** A page inside a menu item. Only built pages are listed, never planned ones. */
export interface NavSection extends NavLink {
  tabs?: NavLink[];
}
export interface NavItem extends NavLink {
  icon: NavIcon;
  sections?: NavSection[];
  /** A planned capability: its page says what it will provide and that it is not available yet. */
  soon?: boolean;
}
export interface NavGroup {
  label: string | null;
  items: NavItem[];
}

/**
 * The main menu: the areas that work, then the planned capabilities under "Coming soon". A planned
 * capability's page (lib/modules.ts) says what it will provide and shows no figures. Other pages of
 * areas still being built stay out of the menu.
 */
export const NAVIGATION: NavGroup[] = [
  { label: null, items: [{ label: "Overview", href: "/overview", icon: "overview" }] },
  {
    label: "Website Intelligence",
    items: [
      { label: "Analyze a website", href: "/website", icon: "analyze" },
      { label: "Websites", href: "/website/sites", icon: "website" },
    ],
  },
  {
    label: "Search Intelligence",
    items: [
      { label: "Search overview", href: "/search", icon: "overview" },
      {
        label: "Keyword research",
        href: "/search/keywords",
        icon: "search",
        sections: [
          { label: "My keywords", href: "/search/keywords" },
          { label: "Discover keywords", href: "/search/discover" },
          { label: "Keyword lists", href: "/search/lists" },
          { label: "Search intent", href: "/search/intent" },
        ],
      },
      { label: "Import data", href: "/search/import", icon: "import" },
      { label: "Performance", href: "/search/performance", icon: "performance" },
      { label: "Opportunities", href: "/search/opportunities", icon: "opportunities" },
      {
        label: "Content planning",
        href: "/search/clusters",
        icon: "planning",
        sections: [
          { label: "Keyword groups", href: "/search/clusters" },
          { label: "Topics", href: "/search/topics" },
          { label: "Page mapping", href: "/search/mapping" },
        ],
      },
      {
        label: "Reports",
        href: "/search/reports",
        icon: "reports",
        sections: [
          { label: "Reports and exports", href: "/search/reports" },
          { label: "History", href: "/search/history" },
        ],
      },
      { label: "Settings", href: "/search/settings", icon: "settings" },
    ],
  },
  {
    label: "Coming soon",
    items: [
      { label: "AI Search Intelligence", href: "/ai-search", icon: "ai-search", soon: true },
      { label: "Backlink Intelligence", href: "/backlinks", icon: "backlinks", soon: true },
      { label: "Competitor Intelligence", href: "/competitors", icon: "competitors", soon: true },
      { label: "Content Intelligence", href: "/content-optimization", icon: "content", soon: true },
    ],
  },
];

export const NAV_ITEMS = NAVIGATION.flatMap((group) => group.items.map((item) => ({ ...item, group: group.label })));

/** Every page in the menu. */
export const NAV_PAGES = NAV_ITEMS.flatMap((item) =>
  (item.sections ?? [item]).flatMap((section: NavSection) => (section.tabs ?? [section]).map(({ href }) => ({ href }))),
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

/** How closely an item matches an address: the length of its longest page containing it, or 0. */
const depth = (item: NavItem, pathname: string) =>
  Math.max(0, ...[item, ...(item.sections ?? [])].filter((page) => contains(page.href, pathname)).map((page) => page.href.length));

/**
 * The most specific menu item. Search intent belongs to Keyword research, not to the Search overview
 * whose address it starts with; a website's report belongs to Websites, not to Analyze a website.
 */
export function findNavItem(pathname: string) {
  return NAV_ITEMS.filter((item) => depth(item, pathname) > 0).sort((a, b) => depth(b, pathname) - depth(a, pathname))[0];
}

/** The most specific section, so a workspace's first page is not always active. */
export function findSection(item: NavItem | undefined, pathname: string) {
  return item?.sections
    ?.filter((section) => contains(section.href, pathname))
    .sort((a, b) => b.href.length - a.href.length)[0];
}
