"use client";

import { ChevronDown } from "lucide-react";
import Link from "next/link";
import { usePathname } from "next/navigation";
import { findNavItem, findSection, NAVIGATION, type NavItem } from "@/lib/navigation";
import { cn } from "@/lib/utils";
import { NavIcon } from "./nav-icon";

/** The menu. `compact` shows icons only, for tablet widths. */
export function SidebarNav({ compact, onNavigate }: { compact?: boolean; onNavigate?: () => void }) {
  const pathname = usePathname();
  const current = findNavItem(pathname);
  return (
    <nav aria-label="Main" className={cn("flex flex-col", compact ? "gap-2 px-2 py-4" : "gap-5 px-3 py-5")}>
      {NAVIGATION.map((group) => {
        const label = group.label ?? "Overview";
        return (
          <div key={label} role="group" aria-label={label} className={cn(compact && "border-b border-line pb-2 last:border-0")}>
            {group.label && !compact && (
              <p className="mb-1 px-2.5 text-[0.6875rem] font-semibold tracking-wider text-ink-muted uppercase">{label}</p>
            )}
            <ul className="space-y-0.5">
              {group.items.map((item) => (
                <Item key={item.href} item={item} active={item.href === current?.href} pathname={pathname} compact={compact} onNavigate={onNavigate} />
              ))}
            </ul>
          </div>
        );
      })}
    </nav>
  );
}

function Item({ item, active, pathname, compact, onNavigate }: { item: NavItem; active: boolean; pathname: string; compact?: boolean; onNavigate?: () => void }) {
  const open = active && !compact && item.sections;
  const section = findSection(item, pathname);
  return (
    <li>
      <Link
        href={item.href}
        onClick={onNavigate}
        aria-current={active && !open ? "page" : undefined}
        title={compact ? (item.soon ? `${item.label} (coming soon)` : item.label) : undefined}
        className={cn(
          "flex h-9 items-center gap-2.5 rounded-md text-sm font-medium",
          compact ? "w-10 justify-center" : "px-2.5",
          active ? "bg-cobalt-wash text-cobalt-deep" : "text-ink-soft hover:bg-line/50 hover:text-ink",
        )}
      >
        <NavIcon name={item.icon} className="size-[1.125rem] shrink-0" strokeWidth={active ? 2.25 : 1.75} />
        <span className={compact ? "sr-only" : "flex-1 truncate"}>{item.label}</span>
        {item.sections && !compact && (
          <ChevronDown aria-hidden className={cn("size-3.5 shrink-0 opacity-60", !open && "-rotate-90 rtl:rotate-90")} />
        )}
      </Link>
      {open && (
        <ul className="ms-[1.1875rem] mt-0.5 mb-1.5 space-y-0.5 border-s border-line-strong ps-2.5">
          {open.map((child) => {
            const here = child.href === section?.href;
            return (
              <li key={child.href}>
                <Link
                  href={child.href}
                  onClick={onNavigate}
                  aria-current={here ? "page" : undefined}
                  className={cn(
                    "flex h-7 items-center rounded px-2 text-[0.8125rem]",
                    here ? "font-semibold text-cobalt-deep" : "text-ink-soft hover:bg-line/50 hover:text-ink",
                  )}
                >
                  <span className="truncate">{child.label}</span>
                </Link>
              </li>
            );
          })}
        </ul>
      )}
    </li>
  );
}
