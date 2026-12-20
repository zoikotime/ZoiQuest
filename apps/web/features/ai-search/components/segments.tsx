"use client";

import { EvidenceChip, StatusBadge } from "@/components/evidence/badges";
import { ChartCard } from "@/components/charts/chart-card";
import { SegmentedBar, type BarPart } from "@/components/charts/segmented-bar";
import { formatNumber, formatPercent } from "@/lib/format";
import type { Segment } from "../schema";

const PARTS = [
  { id: "valid", label: "Valid answers", className: "bg-cobalt" },
  { id: "partial", label: "Incomplete", className: "bg-cobalt-mid" },
  { id: "unavailable", label: "Unavailable", className: "bg-line-strong" },
  { id: "blocked", label: "Rights blocked", className: "fill-blocked" },
] as const;

export function Segments({ segments }: { segments: Segment[] }) {
  const classes = [...new Set(segments.map((s) => s.evidenceClass))];
  return (
    <ChartCard
      className="xl:col-span-2"
      title="Discovery comparison by eligible segment"
      description="What happened to every planned answer, by engine"
      table={{
        columns: ["Engine", "Class", "Planned", "Valid", "Incomplete", "Unavailable", "Rights blocked"],
        rows: segments.map((s) =>
          s.planned
            ? [s.label, s.evidenceClass, ...[s.planned, s.valid, s.partial, s.unavailable, s.blocked].map(formatNumber)]
            : [s.label, s.evidenceClass, "Unsupported", "–", "–", "–", "–"],
        ),
      }}
      footer="Coverage only. A longer bar means more evidence, not better visibility. Evidence classes are never added together."
    >
      <ul className="mb-5 flex flex-wrap gap-x-5 gap-y-1.5 text-xs text-ink-soft">
        {PARTS.map((part) => (
          <li key={part.id} className="flex items-center gap-2">
            <span aria-hidden className={`size-3 rounded-xs ${part.className}`} />
            {part.label}
          </li>
        ))}
      </ul>
      <div className="space-y-6">
        {classes.map((evidenceClass) => (
          <div key={evidenceClass}>
            <div className="mb-3">
              <EvidenceChip evidenceClass={evidenceClass} />
            </div>
            <ul className="space-y-4">
              {segments
                .filter((s) => s.evidenceClass === evidenceClass)
                .map((segment) => (
                  <li key={segment.surfaceId} className="grid items-center gap-x-5 gap-y-1.5 sm:grid-cols-[9rem_1fr_7rem]">
                    <span className="font-medium">{segment.label}</span>
                    <Row segment={segment} />
                  </li>
                ))}
            </ul>
          </div>
        ))}
      </div>
    </ChartCard>
  );
}

function Row({ segment }: { segment: Segment }) {
  if (!segment.planned) {
    return (
      <span className="flex flex-wrap items-center gap-2 text-[0.8125rem] text-ink-muted sm:col-span-2">
        <StatusBadge status="UNSUPPORTED" /> {segment.reason}
      </span>
    );
  }
  const parts: BarPart[] = PARTS.map((part) => ({ ...part, value: segment[part.id] }));
  return (
    <>
      <SegmentedBar label={`${segment.label}: ${formatNumber(segment.planned)} planned answers`} total={segment.planned} parts={parts} />
      <span className="text-xs text-ink-muted sm:text-end">
        {segment.blocked ? (
          "Nothing collected"
        ) : (
          <>
            <span className="font-semibold text-ink">{formatPercent(segment.valid / segment.planned, 0)}</span> of {formatNumber(segment.planned)}
          </>
        )}
      </span>
    </>
  );
}
