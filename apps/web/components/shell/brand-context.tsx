"use client";

import { Building2 } from "lucide-react";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { PopoverPanel } from "@/components/ui/overlay";
import { useConsole } from "./console-provider";

/** Who is being measured, and which competitors they may be compared with. */
export function BrandContextPanel() {
  const { brand, competitors, rule } = useConsole().context;
  return (
    <PopoverPanel
      label="Brand and competitors"
      className="w-80"
      trigger={
        <Button size="sm" aria-label={`Brand and competitors: ${competitors.length || "none"}`}>
          <Building2 aria-hidden />
          <span className="hidden sm:inline xl:hidden 2xl:inline">Competitors: {competitors.length || "none"}</span>
          <span className="hidden xl:inline 2xl:hidden">{competitors.length}</span>
        </Button>
      }
    >
      <p className="font-semibold">{brand.name}</p>
      <dl className="mt-1 space-y-0.5 text-[0.8125rem]">
        <Row term="Site" value={brand.domain ?? "None verified"} />
        <Row term="Also matched as" value={brand.otherNames.join(", ") || "No other names"} />
      </dl>
      <p className="mt-4 text-[0.8125rem] font-semibold">Competitors</p>
      {competitors.length === 0 ? (
        <p className="mt-1 text-[0.8125rem] text-ink-soft">None set up for this brand, so only the previous period can be compared.</p>
      ) : (
        <ul className="mt-1 divide-y divide-line border-y border-line">
          {competitors.map((c) => (
            <li key={c.id} className="flex items-center justify-between gap-3 py-2">
              <span className="min-w-0">
                <span className="block font-medium">{c.name}</span>
                <span className="block truncate text-xs text-ink-muted">{c.domain}</span>
              </span>
              <Badge>{c.comparedOn}</Badge>
            </li>
          ))}
        </ul>
      )}
      <p className="mt-3 text-xs text-ink-muted">{rule} This list cannot be edited yet.</p>
    </PopoverPanel>
  );
}

const Row = ({ term, value }: { term: string; value: string }) => (
  <div className="flex justify-between gap-4">
    <dt className="text-ink-muted">{term}</dt>
    <dd className="text-end font-medium">{value}</dd>
  </div>
);
