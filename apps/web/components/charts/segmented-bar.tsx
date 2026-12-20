"use client";

import { Hint } from "@/components/ui/overlay";
import { formatNumber, formatPercent } from "@/lib/format";
import { cn } from "@/lib/utils";

export interface BarPart {
  id: string;
  label: string;
  value: number;
  className: string;
}

/**
 * One whole split into parts. The bar is a single target that lists every part,
 * because slivers are too small to point at and widening them would misstate the data.
 */
export function SegmentedBar({ label, total, parts }: { label: string; total: number; parts: BarPart[] }) {
  const shown = parts.filter((part) => part.value > 0);
  const lines = shown.map((part) => `${part.label}: ${formatNumber(part.value)} (${formatPercent(part.value / total)})`);
  return (
    <Hint
      content={
        <span className="block tabular-nums">
          {lines.map((line) => (
            <span key={line} className="block">
              {line}
            </span>
          ))}
        </span>
      }
    >
      <button
        type="button"
        aria-label={`${label}. ${lines.join(", ")}`}
        className="flex h-6 w-full cursor-default! gap-0.5 rounded hover:brightness-95"
      >
        {shown.map((part) => (
          <span
            key={part.id}
            style={{ flex: `${part.value / total} 1 0%` }}
            className={cn("h-full min-w-1 rounded", part.className)}
          />
        ))}
      </button>
    </Hint>
  );
}
