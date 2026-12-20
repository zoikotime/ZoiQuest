"use client";

import { Bell, ChevronDown, Globe, Menu } from "lucide-react";
import Link from "next/link";
import { useState } from "react";
import { Button } from "@/components/ui/button";
import { Drawer, PopoverPanel } from "@/components/ui/overlay";
import { Select } from "@/components/ui/select";
import { useConsole } from "./console-provider";
import { SidebarFooter, SidebarNav } from "./sidebar";

const navyButton = "bg-transparent text-navy-ink hover:bg-navy-raised hover:text-white";

export function TopBar() {
  const { scope, catalog, setScope } = useConsole();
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
        <SidebarFooter />
      </Drawer>
      <Link href="/overview" className="rounded text-xl font-semibold tracking-tight" aria-label="ZoiQuest, go to Overview">
        ZoiQuest
      </Link>
      <span aria-hidden className="ms-2 hidden h-5 w-px bg-navy-line lg:block" />
      <span className="hidden text-[0.8125rem] text-navy-ink lg:block">Global Discovery Intelligence</span>

      <div className="ms-auto flex min-w-0 items-center gap-1 sm:gap-2">
        <Select
          tone="navy"
          label="Organization"
          value={scope.organizationId}
          options={catalog.organizations}
          onChange={(organizationId) => setScope({ organizationId })}
          className="max-w-36 sm:max-w-56"
        />
        <PopoverPanel
          label="Language and time zone"
          trigger={
            <Button variant="ghost" size="sm" className={`${navyButton} hidden sm:inline-flex`} aria-label="Language and time zone: English, UTC">
              <Globe aria-hidden /> EN, UTC
            </Button>
          }
        >
          <p className="font-medium">English (US), UTC</p>
          <p className="mt-1 text-[0.8125rem] text-ink-soft">
            All dates use UTC. Other interface languages and time zones are not yet available.
          </p>
        </PopoverPanel>
        <PopoverPanel
          label="Notifications"
          trigger={
            <Button variant="ghost" size="icon" className={navyButton} aria-label="Notifications">
              <Bell />
            </Button>
          }
        >
          <p className="font-medium">Notifications</p>
          <p className="mt-1 text-[0.8125rem] text-ink-soft">
            Not yet available. Current evidence issues are listed on the AI Search page.
          </p>
        </PopoverPanel>
        <PopoverPanel
          label="Profile"
          trigger={
            <button type="button" aria-label="Profile: Demo Analyst" className="flex h-9 items-center gap-1.5 rounded-md px-1 hover:bg-navy-raised">
              <span aria-hidden className="flex size-7 items-center justify-center rounded-full bg-teal-deep text-xs font-semibold">
                DA
              </span>
              <ChevronDown className="hidden size-3.5 text-navy-ink sm:block" aria-hidden />
            </button>
          }
        >
          <p className="font-medium">Demo Analyst</p>
          <p className="text-[0.8125rem] text-ink-soft">Discovery Analyst (synthetic user)</p>
          <p className="mt-3 border-t border-line pt-3 text-[0.8125rem] text-ink-soft">
            Sign-in, profile and account settings are not yet available.
          </p>
        </PopoverPanel>
      </div>
    </header>
  );
}
