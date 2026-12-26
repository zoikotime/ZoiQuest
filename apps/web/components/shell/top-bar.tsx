"use client";

import { ChevronDown, Menu } from "lucide-react";
import Link from "next/link";
import { useState } from "react";
import { Button } from "@/components/ui/button";
import { Drawer, PopoverPanel } from "@/components/ui/overlay";
import { useOrganization } from "@/features/website/hooks";
import { SidebarNav } from "./sidebar";

const navyButton = "bg-transparent text-navy-ink hover:bg-navy-raised hover:text-white";

export function TopBar() {
  const { me, organization } = useOrganization();
  const email = me.data?.user.email ?? null;
  const initials = (me.data?.user.displayName ?? email ?? "?").slice(0, 2).toUpperCase();
  const [menuOpen, setMenuOpen] = useState(false);

  return (
    <header className="on-navy sticky top-0 z-40 flex h-14 items-center gap-2 bg-navy px-3 text-white sm:gap-3 md:px-4">
      <Drawer
        side="start"
        title="Menu"
        open={menuOpen}
        onOpenChange={setMenuOpen}
        className="max-w-72 bg-rail [&>div]:p-0"
        trigger={
          <Button variant="ghost" size="icon" className={`${navyButton} xl:hidden`} aria-label="Open menu">
            <Menu />
          </Button>
        }
      >
        <SidebarNav onNavigate={() => setMenuOpen(false)} />
      </Drawer>
      <Link href="/overview" className="rounded text-xl font-semibold tracking-tight" aria-label="ZoiQuest, go to Overview">
        ZoiQuest
      </Link>

      <div className="ms-auto flex min-w-0 items-center gap-1 sm:gap-2">
        <PopoverPanel
          label="Profile"
          trigger={
            <button type="button" aria-label={`Profile: ${email ?? "not signed in"}`} className="flex h-9 items-center gap-1.5 rounded-md px-1 hover:bg-navy-raised">
              <span aria-hidden className="flex size-7 items-center justify-center rounded-full bg-teal-deep text-xs font-semibold">
                {initials}
              </span>
              <ChevronDown className="hidden size-3.5 text-navy-ink sm:block" aria-hidden />
            </button>
          }
        >
          <p className="font-medium">{email ?? "Not signed in"}</p>
          {organization && <p className="text-[0.8125rem] text-ink-soft">{organization.name}</p>}
          {me.error && <p className="text-[0.8125rem] text-ink-soft">{me.error.message}</p>}
        </PopoverPanel>
      </div>
    </header>
  );
}
