import {
  Bot, CreditCard, FileCheck2, FlaskConical, Globe, KeyRound, LayoutDashboard, Link2, ListChecks, PenLine,
  Radar, ScanSearch, Scale, Search, Sparkles, Waypoints, type LucideIcon, type LucideProps,
} from "lucide-react";
import type { NavIcon as Name } from "@/lib/navigation";

const ICONS: Record<Name, LucideIcon> = {
  overview: LayoutDashboard,
  "ai-search": Sparkles,
  search: Search,
  website: Globe,
  backlinks: Link2,
  competitors: Scale,
  content: PenLine,
  observations: ScanSearch,
  authority: Waypoints,
  cohorts: ListChecks,
  actions: FileCheck2,
  missions: Bot,
  experiments: FlaskConical,
  rights: KeyRound,
  billing: CreditCard,
  analyze: Radar,
};

/** The same icon marks an area in the menu, on the Overview and in lists. */
export function NavIcon({ name, ...props }: { name: Name } & LucideProps) {
  const Icon = ICONS[name];
  return <Icon aria-hidden {...props} />;
}
