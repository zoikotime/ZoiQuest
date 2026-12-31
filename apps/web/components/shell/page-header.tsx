"use client";

import { ChevronRight } from "lucide-react";
import Link from "next/link";
import { usePathname } from "next/navigation";
import { useEffect, useId, useRef, type ReactNode } from "react";
import { findNavItem, findSection, type NavLink } from "@/lib/navigation";
import { cn } from "@/lib/utils";

export function PageHeader({
  title,
  description,
  status,
  actions,
  parent,
}: {
  title: string;
  description?: string;
  status?: ReactNode;
  actions?: ReactNode;
  /** Adds a link back to the menu page, for detail pages below it. */
  parent?: boolean;
}) {
  const pathname = usePathname();
  const item = findNavItem(pathname);
  const section = findSection(item, pathname);
  const inside = section && section.href !== item?.href ? section : undefined;
  return (
    <div>
      <div className="flex flex-wrap items-end justify-between gap-x-6 gap-y-4">
        <div className="min-w-0">
          {item?.group && !item.soon && (
            <nav aria-label="Breadcrumb" className="mb-1.5">
              <ol className="flex flex-wrap items-center gap-1 text-[0.8125rem] text-ink-muted">
                <li>{item.group}</li>
                <Crumb link={item} linked={parent || Boolean(inside)} />
                {inside && <Crumb link={inside} linked={pathname !== inside.href && !inside.tabs} />}
              </ol>
            </nav>
          )}
          <div className="flex flex-wrap items-center gap-x-3 gap-y-1.5">
            <h1 className="text-2xl leading-8 font-semibold tracking-tight text-balance wrap-anywhere">{title}</h1>
            {status}
          </div>
          {description && <p className="mt-1 max-w-[70ch] text-ink-soft">{description}</p>}
        </div>
        {actions && <div className="flex flex-wrap gap-2">{actions}</div>}
      </div>
      {/* Wide screens show sections in the menu. Smaller ones show them here. */}
      {item?.sections && <TabBar label={`${item.label} sections`} links={item.sections} current={section?.href} className="xl:hidden" />}
      {section?.tabs && <TabBar label={`${section.label} pages`} links={section.tabs} current={pathname} />}
    </div>
  );
}

/** One of the areas a page brings together: its name, its main action and its content. */
export function PageArea({ title, actions, children }: { title: string; actions?: ReactNode; children: ReactNode }) {
  const heading = useId();
  return (
    <section aria-labelledby={heading} className="min-w-0 space-y-4">
      <div className="flex min-h-9 flex-wrap items-center justify-between gap-x-4 gap-y-2">
        <h2 id={heading} className="text-lg font-semibold tracking-tight">{title}</h2>
        {actions}
      </div>
      {children}
    </section>
  );
}

function Crumb({ link, linked }: { link: NavLink; linked?: boolean }) {
  return (
    <li className="flex items-center gap-1">
      <ChevronRight className="size-3.5 rtl:rotate-180" aria-hidden />
      {linked ? (
        <Link href={link.href} className="text-cobalt-deep hover:underline">{link.label}</Link>
      ) : (
        <span aria-current="page" className="text-ink-soft">{link.label}</span>
      )}
    </li>
  );
}

function TabBar({ label, links, current, className }: { label: string; links: NavLink[]; current?: string; className?: string }) {
  const bar = useRef<HTMLElement>(null);
  // On a phone the tabs are wider than the screen: the one of the page shown comes into view. Only the
  // row is scrolled, as scrollIntoView could move the page as well.
  useEffect(() => {
    const tab = bar.current?.querySelector("[aria-current]");
    if (!bar.current || !tab) return;
    const row = bar.current.getBoundingClientRect();
    const shown = tab.getBoundingClientRect();
    bar.current.scrollLeft += shown.left - row.left - (row.width - shown.width) / 2;
  }, [current]);
  return (
    <nav ref={bar} aria-label={label} className={cn("mt-5 flex gap-5 overflow-x-auto border-b border-line", className)}>
      {links.map((link) => {
        const active = link.href === current;
        return (
          <Link
            key={link.href}
            href={link.href}
            aria-current={active ? "page" : undefined}
            className={cn(
              "-mb-px border-b-2 py-2.5 text-sm font-medium whitespace-nowrap",
              active ? "border-cobalt text-cobalt-deep" : "border-transparent text-ink-soft hover:text-ink",
            )}
          >
            {link.label}
          </Link>
        );
      })}
    </nav>
  );
}
