"use client";

import { Building2, Check, ChevronDown, Menu } from "lucide-react";
import Link from "next/link";
import { DropdownMenu } from "radix-ui";
import { useEffect, useState } from "react";
import { Button } from "@/components/ui/button";
import { Drawer, MENU_ITEM, PopoverPanel } from "@/components/ui/overlay";
import { useOrganization, type Me } from "@/features/website/hooks";
import { keepOrganization, switchOrganization } from "@/lib/organization";
import { SidebarNav } from "./sidebar";

const navyButton = "bg-transparent text-navy-ink hover:bg-navy-raised hover:text-white";

export function TopBar() {
  const { me, organization } = useOrganization();
  const email = me.data?.user.email ?? null;
  const initials = (me.data?.user.displayName ?? email ?? "?").slice(0, 2).toUpperCase();
  const [menuOpen, setMenuOpen] = useState(false);
  const organizationId = organization?.id;
  // Another tab may change to another organization. This one stays in the one it shows.
  useEffect(() => {
    if (organizationId) keepOrganization(organizationId);
  }, [organizationId]);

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
      <Link href="/overview" className="shrink-0 rounded text-xl font-semibold tracking-tight" aria-label="ZoiQuest, go to Overview">
        ZoiQuest
      </Link>

      <div className="ms-auto flex min-w-0 items-center gap-1 sm:gap-2">
        {organization && <OrganizationMenu organizations={me.data?.organizations ?? []} organization={organization} />}
        <PopoverPanel
          label="Profile"
          trigger={
            <button type="button" aria-label={`Profile: ${email ?? "not signed in"}`} className="flex h-9 shrink-0 items-center gap-1.5 rounded-md px-1 hover:bg-navy-raised">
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

type Organization = Me["organizations"][number];

const ROLE: Record<Organization["role"], string> = { admin: "Admin", member: "Member" };

/** The organization in use. With more than one, a menu to change it. */
function OrganizationMenu({ organizations, organization }: { organizations: Organization[]; organization: Organization }) {
  // On a phone, the only organization's name is in the profile.
  if (organizations.length < 2) return <span className="truncate text-sm text-navy-ink max-sm:hidden">{organization.name}</span>;
  return (
    <DropdownMenu.Root modal={false}>
      <DropdownMenu.Trigger asChild>
        <button
          type="button"
          aria-label={`Organization: ${organization.name}. Change organization`}
          className="flex h-9 max-w-80 min-w-0 items-center gap-1.5 rounded-md px-2 text-sm font-medium text-navy-ink hover:bg-navy-raised hover:text-white"
        >
          <Building2 className="size-4 shrink-0" aria-hidden />
          <span className="truncate text-white">{organization.name}</span>
          <ChevronDown className="size-3.5 shrink-0" aria-hidden />
        </button>
      </DropdownMenu.Trigger>
      <DropdownMenu.Portal>
        <DropdownMenu.Content
          align="end"
          sideOffset={8}
          collisionPadding={12}
          className="z-50 max-h-(--radix-dropdown-menu-content-available-height) w-80 max-w-[calc(100vw-1.5rem)] overflow-y-auto rounded-card border border-line bg-surface p-1 shadow-float"
        >
          <DropdownMenu.Label className="px-2 py-1.5 text-xs font-medium text-ink-muted">Your organizations</DropdownMenu.Label>
          <DropdownMenu.RadioGroup value={organization.id} onValueChange={(id) => id !== organization.id && switchOrganization(id)}>
            {organizations.map(({ id, name, role }) => (
              <DropdownMenu.RadioItem key={id} value={id} className={MENU_ITEM}>
                <span className="flex size-4 shrink-0 items-center justify-center">
                  <DropdownMenu.ItemIndicator>
                    <Check className="text-cobalt" aria-hidden />
                  </DropdownMenu.ItemIndicator>
                </span>
                <span className="min-w-0 flex-1">
                  <span className="block font-medium wrap-anywhere">{name}</span>
                  <span className="block text-xs text-ink-muted">{ROLE[role]}</span>
                </span>
              </DropdownMenu.RadioItem>
            ))}
          </DropdownMenu.RadioGroup>
        </DropdownMenu.Content>
      </DropdownMenu.Portal>
    </DropdownMenu.Root>
  );
}
