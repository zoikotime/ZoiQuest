"use client";

// Search Intelligence's own copy of the console's segmented bar (components/charts/segmented-bar.tsx),
// kept here because the shared file was removed from the console on 23 December 2026. It looks and reads
// the same as the console's.

import { Hint } from "@/components/ui/overlay";
import { formatCount, formatNumber, formatPercent } from "@/lib/format";
import { INTENTS, intentLabel } from "@/lib/search";

/** The console's colours for parts of a whole that are not states, in their fixed order, and for the rest. */
export const PARTS = { series: ["#257de0", "#f47230", "#00b894", "#f2a600", "#ee7fac", "#008a17"], neutral: "#9aa6b6" } as const;

/** A colour for each intent, the same on every page. Labels always name the intent too. */
export const INTENT_COLOR: Record<string, string> = {
  informational: PARTS.series[0],
  commercial: PARTS.series[1],
  transactional: PARTS.series[2],
  navigational: PARTS.series[3],
  ambiguous: PARTS.series[4],
  unknown: PARTS.neutral,
  unclassified: "#c3cfde",
};

export interface BarPart {
  id: string;
  label: string;
  value: number;
  color: string;
}

/**
 * One whole split into parts, read beside its figures: a thin bar with a 2 px gap between parts, and a
 * legend that names every part with its count and share. The legend carries the figures for the keyboard
 * and screen readers, so the bar is only a picture of it: a thin part would be too small to point at.
 */
export function SegmentedBar({ label, unit, parts, legend = true }: { label: string; unit: string; parts: BarPart[]; /** False where the page lists the parts itself, with their colours. */ legend?: boolean }) {
  const total = parts.reduce((sum, part) => sum + part.value, 0);
  if (total === 0) return null;
  return (
    <div>
      <div aria-hidden className="flex h-3 w-full gap-0.5">
        {parts
          .filter((part) => part.value > 0)
          .map((part) => (
            <Hint
              key={part.id}
              content={
                <span className="tabular-nums">
                  <strong className="font-semibold">{formatCount(part.value, unit)}</strong> · {formatPercent(part.value / total, 0)}
                  <span className="block text-navy-ink">{part.label}</span>
                </span>
              }
            >
              <span className="h-full min-w-1 rounded-full hover:opacity-85" style={{ flexGrow: part.value, flexBasis: 0, backgroundColor: part.color }} />
            </Hint>
          ))}
      </div>
      {legend && (
        <ul aria-label={label} className="mt-3 grid grid-cols-[repeat(auto-fill,minmax(min(100%,16rem),1fr))] gap-x-5 gap-y-1.5 text-[0.8125rem]">
          {parts.map((part) => (
            <li key={part.id} className="flex items-center gap-2">
              <span aria-hidden className="size-2.5 shrink-0 rounded-sm" style={{ backgroundColor: part.color }} />
              <span className="min-w-0 flex-1 text-ink-soft">{part.label}</span>
              <span className="font-medium text-ink tabular-nums">{formatNumber(part.value)}</span>
              <span className="w-10 text-end text-xs text-ink-muted tabular-nums">{formatPercent(part.value / total, 0)}</span>
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}

/** Keywords by what their searchers want, in the same order and colours on every page. */
export function IntentBar({ counts, legend }: { counts: Record<string, number>; legend?: boolean }) {
  return (
    <SegmentedBar
      label="Keywords by search intent"
      unit="keywords"
      legend={legend}
      parts={[...INTENTS, "unclassified"].flatMap((name) => (counts[name] ? [{ id: name, label: intentLabel(name), value: counts[name], color: INTENT_COLOR[name] }] : []))}
    />
  );
}
