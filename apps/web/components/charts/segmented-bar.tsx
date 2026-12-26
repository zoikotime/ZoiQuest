"use client";

import { Hint } from "@/components/ui/overlay";
import { formatCount, formatNumber, formatPercent } from "@/lib/format";

/**
 * Colours for parts of a whole. States (an answer's class, an issue's severity) use the status
 * colours, always beside their name; other parts take the categorical slots in this fixed order.
 */
export const VIZ = {
  good: "#0aac23",
  warning: "#fbb315",
  serious: "#f18a59",
  critical: "#dc3c3d",
  neutral: "#9aa6b6",
  series: ["#257de0", "#f47230", "#00b894", "#f2a600", "#ee7fac", "#008a17"],
} as const;

export interface Segment {
  label: string;
  value: number;
  color: string;
}

/**
 * One whole split into parts, read beside its figures: a thin bar with a 2 px gap between parts, and a
 * legend that names every part with its count. The legend carries the figures, for the keyboard and
 * screen readers too, so the bar is a picture of it: each part shows its figures on hover, and none
 * is a focus stop, since a thin part would be too small a target.
 */
export function SegmentedBar({
  segments,
  unit,
  label,
  legend = "list",
}: {
  segments: Segment[];
  unit: string;
  label: string;
  /** list: names, counts and shares in rows; inline: names and counts in one wrapping line. */
  legend?: "list" | "inline";
}) {
  const total = segments.reduce((sum, s) => sum + s.value, 0);
  if (total === 0) return null;
  const shown = segments.filter((s) => s.value > 0);
  return (
    <div>
      <div aria-hidden className="flex h-3 w-full gap-0.5">
        {shown.map((s) => (
          <Hint
            key={s.label}
            content={
              <span className="tabular-nums">
                <strong className="font-semibold">{formatCount(s.value, unit)}</strong> · {formatPercent(s.value / total, 0)}
                <span className="block text-navy-ink">{s.label}</span>
              </span>
            }
          >
            <span
              className="h-full min-w-1 rounded-full hover:opacity-85"
              style={{ flexGrow: s.value, flexBasis: 0, backgroundColor: s.color }}
            />
          </Hint>
        ))}
      </div>
      {legend === "inline" ? (
        <ul aria-label={label} className="mt-2 flex flex-wrap gap-x-3 gap-y-1 text-xs text-ink-soft">
          {shown.map((s) => (
            <li key={s.label} className="flex items-center gap-1.5">
              <span aria-hidden className="size-2 shrink-0 rounded-sm" style={{ backgroundColor: s.color }} />
              <span className="font-medium text-ink tabular-nums">{formatNumber(s.value)}</span> {s.label.toLowerCase()}
            </li>
          ))}
        </ul>
      ) : (
      <ul aria-label={label} className="mt-3 grid gap-x-5 gap-y-1.5 text-[0.8125rem] sm:grid-cols-2">
        {segments.map((s) => (
          <li key={s.label} className="flex items-center gap-2">
            <span aria-hidden className="size-2.5 shrink-0 rounded-sm" style={{ backgroundColor: s.color }} />
            <span className="min-w-0 flex-1 truncate text-ink-soft">{s.label}</span>
            <span className="font-medium text-ink tabular-nums">{formatNumber(s.value)}</span>
            <span className="w-10 text-end text-xs text-ink-muted tabular-nums">{formatPercent(s.value / total, 0)}</span>
          </li>
        ))}
      </ul>
      )}
    </div>
  );
}

/** A score out of 100 against its limit: the fill's colour and its word say how good it is. */
export function ScoreMeter({ value, label }: { value: number; label: string }) {
  const band = value >= 80 ? { word: "Good", color: VIZ.good } : value >= 50 ? { word: "Needs work", color: VIZ.warning } : { word: "Poor", color: VIZ.critical };
  return (
    <div>
      <p className="flex items-baseline gap-2">
        <span className="text-5xl font-semibold tracking-tight text-ink">{value}</span>
        <span className="text-lg text-ink-muted">/ 100</span>
        <span className="ms-auto rounded-full bg-sunken px-2.5 py-0.5 text-xs font-semibold text-ink-soft">{band.word}</span>
      </p>
      <div
        role="meter"
        aria-label={label}
        aria-valuemin={0}
        aria-valuemax={100}
        aria-valuenow={value}
        aria-valuetext={`${value} out of 100, ${band.word.toLowerCase()}`}
        className="mt-3 h-2.5 w-full overflow-hidden rounded-full bg-line"
      >
        <div className="h-full rounded-full" style={{ width: `${value}%`, backgroundColor: band.color }} />
      </div>
    </div>
  );
}
