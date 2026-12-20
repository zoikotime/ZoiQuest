"use client";

import { SlidersHorizontal } from "lucide-react";
import { Button } from "@/components/ui/button";
import { Drawer } from "@/components/ui/overlay";
import { Select } from "@/components/ui/select";
import type { Period, ScopeOption, SurfaceFilter } from "@/lib/scope";
import { BrandContextPanel } from "./brand-context";
import { useConsole } from "./console-provider";
import { PreviewControl } from "./preview-control";

/** GlobalScopeBar. The scope is visible on every page. */
export function ScopeBar() {
  const { scope, catalog } = useConsole();
  const market = catalog.markets.find((m) => m.value === scope.market)?.label;
  const surface = catalog.surfaces.find((s) => s.id === scope.surface)?.label ?? "All engines";
  const period = catalog.periods.find((p) => p.value === scope.period)?.label;

  return (
    <div className="sticky top-14 z-30 border-b border-line bg-surface">
      <div className="mx-auto flex max-w-[100rem] items-center gap-2 px-4 py-2.5 md:px-6 xl:px-8">
        <div role="group" aria-label="Scope" className="hidden flex-wrap gap-2 xl:flex">
          <ScopeFields />
        </div>
        <Drawer
          title="Scope"
          description="Applies to every page."
          trigger={
            <Button className="min-w-0 shrink justify-start xl:hidden">
              <SlidersHorizontal aria-hidden />
              <span className="truncate">
                <span className="sr-only">Change scope: </span>
                {market}, {surface}, {period}
              </span>
            </Button>
          }
        >
          <div className="space-y-3">
            <ScopeFields className="w-full" />
          </div>
        </Drawer>
        <div className="ms-auto flex items-center gap-2">
          <BrandContextPanel />
          <PreviewControl />
        </div>
      </div>
    </div>
  );
}

function ScopeFields({ className }: { className?: string }) {
  const { scope, catalog, setScope } = useConsole();
  const surfaces: ScopeOption[] = [
    { value: "all", label: "All engines" },
    ...catalog.surfaces.map((s) => ({
      value: s.id,
      label: `${s.label} (${s.evidenceClass})`,
      disabledReason: s.availability === "SUPPORTED" ? undefined : s.reason,
    })),
  ];
  return (
    <>
      <Select label="Period" value={scope.period} options={catalog.periods} onChange={(v) => setScope({ period: v as Period })} className={className} />
      <Select label="Brand" value={scope.brandId} options={catalog.brands} onChange={(brandId) => setScope({ brandId })} className={className} />
      <Select label="Market" value={scope.market} options={catalog.markets} onChange={(market) => setScope({ market })} className={className} />
      <Select label="Language" value={scope.locale} options={catalog.locales} onChange={(locale) => setScope({ locale })} className={className} />
      <Select label="Engine" value={scope.surface} options={surfaces} onChange={(v) => setScope({ surface: v as SurfaceFilter })} className={className} />
    </>
  );
}
