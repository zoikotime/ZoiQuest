"use client";

import { ChevronDown } from "lucide-react";
import Link from "next/link";
import { usePathname } from "next/navigation";
import { useState } from "react";
import { findNavItem, findSection, NAVIGATION, type NavItem } from "@/lib/navigation";
import { isBeyondTarget, type Gate } from "@/lib/release";
import { cn } from "@/lib/utils";
import { NavIcon } from "./nav-icon";

/** The grouped menu. `compact` shows icons only, for tablet widths. */
export function SidebarNav({ compact, onNavigate }: { compact?: boolean; onNavigate?: () => void }) {
  const pathname = usePathname();
  const [collapsed, setCollapsed] = useState<string[]>([]);
  const current = findNavItem(pathname);
  return (
    <nav aria-label="Main" className={cn("flex flex-col", compact ? "gap-2 px-2 py-4" : "gap-3 px-2.5 py-4")}>
      {NAVIGATION.map((group) => {
        const label = group.label ?? "Overview";
        const closed = !compact && collapsed.includes(label);
        // A closed group still shows where you are.
        const items = closed ? group.items.filter((item) => item.href === current?.href) : group.items;
        return (
          <div key={label} role="group" aria-label={label} className={cn(compact && "border-b border-line pb-2 last:border-0")}>
            {group.label && !compact && (
              group.collapsible ? (
                <button
                  type="button"
                  aria-expanded={!closed}
                  onClick={() => setCollapsed(closed ? collapsed.filter((g) => g !== label) : [...collapsed, label])}
                  className="mb-0.5 flex h-6 w-full items-center justify-between rounded px-2.5 text-xs font-medium text-ink-muted hover:text-ink"
                >
                  {label}
                  <ChevronDown className={cn("size-3.5 transition-transform", closed && "-rotate-90 rtl:rotate-90")} aria-hidden />
                </button>
              ) : (
                <p className="mb-0.5 flex h-6 items-center px-2.5 text-xs font-medium text-ink-muted">{label}</p>
              )
            )}
            {items.length > 0 && (
              <ul className="space-y-0.5">
                {items.map((item) => (
                  <Item key={item.href} item={item} active={item.href === current?.href} pathname={pathname} compact={compact} onNavigate={onNavigate} />
                ))}
              </ul>
            )}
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
        title={compact ? item.label : undefined}
        className={cn(
          "flex h-8 items-center gap-2 rounded-md text-[0.8125rem] font-medium",
          compact ? "w-10 justify-center" : "px-2.5",
          active ? "bg-cobalt-wash text-cobalt-deep" : "text-ink-soft hover:bg-line/50 hover:text-ink",
        )}
      >
        <NavIcon name={item.icon} className="size-[1.125rem] shrink-0" strokeWidth={active ? 2.25 : 1.75} />
        <span className={compact ? "sr-only" : "flex-1 truncate"}>{item.label}</span>
        {!compact && <GateTag gate={item.gate} />}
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
                    "flex h-7 items-center justify-between gap-2 rounded px-2 text-[0.8125rem]",
                    here ? "font-semibold text-cobalt-deep" : "text-ink-soft hover:bg-line/50 hover:text-ink",
                  )}
                >
                  <span className="truncate">{child.label}</span>
                  {child.gate && <GateTag gate={child.gate} />}
                </Link>
              </li>
            );
          })}
        </ul>
      )}
    </li>
  );
}

function GateTag({ gate }: { gate: Gate }) {
  if (!isBeyondTarget(gate)) return null;
  return (
    <span className="rounded bg-line/70 px-1 text-[0.6875rem] leading-4 font-medium text-ink-muted">
      <span className="sr-only">Not yet available, planned for </span>
      {gate}
    </span>
  );
}

export function SidebarFooter() {
  return (
    <p className="border-t border-line px-5 py-3 text-xs text-ink-muted">
      Pages marked G2 to G4 come later. Areas without a connected data source say so instead of showing figures.
    </p>
  );
}
