export type NavIcon =
  | "overview" | "ai-search" | "search" | "website" | "backlinks" | "competitors" | "content"
  | "observations" | "authority" | "cohorts" | "actions" | "missions" | "experiments" | "rights" | "billing"
  | "analyze";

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
  /** Null for Overview, which stands on its own. */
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
    label: "Coming soon",
    items: [
      { label: "Search Intelligence", href: "/search", icon: "search", soon: true },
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

/** The most specific menu item: a website's report belongs to Websites, not to Analyze a website. */
export function findNavItem(pathname: string) {
  return NAV_ITEMS.filter((item) => contains(item.href, pathname)).sort((a, b) => b.href.length - a.href.length)[0];
}

/** The most specific section, so a workspace's first page is not always active. */
export function findSection(item: NavItem | undefined, pathname: string) {
  return item?.sections
    ?.filter((section) => contains(section.href, pathname))
    .sort((a, b) => b.href.length - a.href.length)[0];
}
