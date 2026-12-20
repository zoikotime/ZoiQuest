"use client";

import type { ChartTable } from "@/components/charts/chart-card";
import { SegmentedBar } from "@/components/charts/segmented-bar";
import { TimeSeries } from "@/components/charts/time-series";
import { ENGINE_COLOR } from "@/lib/engines";
import { formatDate, formatNumber, formatPercent } from "@/lib/format";
import { cn } from "@/lib/utils";
import type { CoreChart as Chart } from "../schema";

type ChartOf<K extends Chart["kind"]> = Extract<Chart, { kind: K }>;

const compact = new Intl.NumberFormat("en-US", { notation: "compact" });
const SEVERITY = {
  critical: "bg-rose",
  major: "bg-amber",
  minor: "bg-cobalt-mid",
  clear: "bg-line-strong",
  unchecked: "fill-missing border border-line-strong",
};

/** Draws any core chart. `height` sets the plot height where the form has one. */
export function CoreChart({ chart, height = 128 }: { chart: Chart; height?: number }) {
  switch (chart.kind) {
    case "trend":
      return <Trend chart={chart} height={height} />;
    case "severity":
      return <Severity chart={chart} />;
    case "gain-loss":
      return <GainLoss chart={chart} height={height} />;
    case "position":
      return <Position chart={chart} />;
    case "types":
      return <Types chart={chart} />;
  }
}

function Trend({ chart, height }: { chart: ChartOf<"trend">; height: number }) {
  const percent = chart.unit === "percent";
  return (
    <TimeSeries
      kind="line"
      height={height}
      ariaLabel={`${chart.title} by ${chart.bucket}`}
      format={(v) => (percent ? formatPercent(v, 0) : v >= 10_000 ? compact.format(v) : formatNumber(v))}
      series={chart.series.map((s) => ({
        id: s.id,
        label: s.label,
        color: ENGINE_COLOR[s.id] ?? "var(--color-cobalt)",
        points: s.points.map((p) => ({
          label: formatDate(p.date),
          value: p.value,
          detail: p.numerator === null ? undefined : `${p.numerator} of ${p.denominator} answers`,
          missingReason: p.missingReason,
        })),
      }))}
    />
  );
}

function Severity({ chart }: { chart: ChartOf<"severity"> }) {
  return (
    <div>
      <SegmentedBar label={chart.title} total={chart.total} parts={chart.parts.map((p) => ({ ...p, className: SEVERITY[p.id] }))} />
      <ul className="mt-3 grid grid-cols-2 gap-x-5 gap-y-1.5 text-xs">
        {chart.parts.map((p) => (
          <li key={p.id} className="flex items-center gap-2">
            <span aria-hidden className={cn("size-3 shrink-0 rounded-xs", SEVERITY[p.id])} />
            <span className="flex-1 text-ink-soft">{p.label}</span>
            <span className="font-medium tabular-nums">{formatNumber(p.value)}</span>
          </li>
        ))}
      </ul>
    </div>
  );
}

/** Gained above the line, lost below it, on one shared scale. */
function GainLoss({ chart, height }: { chart: ChartOf<"gain-loss">; height: number }) {
  const { points } = chart;
  const gained = Math.max(1, ...points.map((p) => p.gained));
  const lost = Math.max(1, ...points.map((p) => p.lost));
  const unit = (height - 56) / (gained + lost);
  const total = (key: "gained" | "lost") => points.reduce((n, p) => n + p[key], 0);
  return (
    <div>
      <ul className="mb-2 flex gap-5 text-xs text-ink-soft">
        <li className="flex items-center gap-2"><span aria-hidden className="size-3 rounded-xs bg-cobalt" />Gained</li>
        <li className="flex items-center gap-2"><span aria-hidden className="size-3 rounded-xs bg-amber" />Lost</li>
      </ul>
      <div
        role="img"
        dir="ltr"
        aria-label={`${chart.title} by ${chart.bucket}. ${total("gained")} gained and ${total("lost")} lost.`}
        className="flex gap-2"
      >
        {points.map((p, i) => (
          <div key={p.date} className="min-w-0 flex-1 text-center text-[0.6875rem] tabular-nums" aria-hidden>
            <div className="flex flex-col justify-end" style={{ height: gained * unit + 16 }}>
              <span className="leading-4 text-ink-soft">{p.gained}</span>
              <div className="mx-auto w-full max-w-9 rounded-t bg-cobalt" style={{ height: p.gained * unit }} />
            </div>
            <div className="h-px bg-line-strong" />
            <div style={{ height: lost * unit + 16 }}>
              <div className="mx-auto w-full max-w-9 rounded-b bg-amber" style={{ height: p.lost * unit }} />
              <span className="leading-4 text-ink-soft">{p.lost}</span>
            </div>
            <span className={cn("block whitespace-nowrap text-ink-muted", points.length > 7 && i % 3 !== 0 && "invisible")}>
              {formatDate(p.date)}
            </span>
          </div>
        ))}
      </div>
    </div>
  );
}

function Position({ chart }: { chart: ChartOf<"position"> }) {
  return (
    <ul className="space-y-2.5 text-xs">
      {chart.rows.map((row) => (
        <li key={row.name} className="grid grid-cols-[6.5rem_1fr_3rem] items-center gap-3">
          <span className={cn("truncate", row.own ? "font-semibold" : "text-ink-soft")}>{row.name}</span>
          <span aria-hidden className="relative h-px bg-line-strong">
            <span
              className={cn("absolute top-1/2 size-3 -translate-1/2 rounded-full ring-2 ring-surface rtl:translate-x-1/2", row.own ? "bg-cobalt" : "bg-ink-muted")}
              style={{ insetInlineStart: `${row.value * 100}%` }}
            />
          </span>
          <span className={cn("text-end tabular-nums", row.own ? "font-semibold" : "text-ink-soft")}>{formatPercent(row.value)}</span>
        </li>
      ))}
      <li aria-hidden className="grid grid-cols-[6.5rem_1fr_3rem] gap-3 text-ink-muted">
        <span className="col-start-2 flex justify-between"><span>0%</span><span>100%</span></span>
      </li>
    </ul>
  );
}

function Types({ chart }: { chart: ChartOf<"types"> }) {
  const max = Math.max(1, ...chart.rows.map((r) => r.count));
  return (
    <ul className="space-y-2 text-xs">
      {chart.rows.map((row) => (
        <li key={row.label} className="grid grid-cols-[6.5rem_1fr_1.5rem] items-center gap-3">
          <span className="truncate text-ink-soft">{row.label}</span>
          <span aria-hidden className="h-2.5 rounded-e bg-cobalt" style={{ width: `${(row.count / max) * 100}%` }} />
          <span className="text-end font-medium tabular-nums">{row.count}</span>
        </li>
      ))}
    </ul>
  );
}

/** The same data as a table. */
export function chartTable(chart: Chart): ChartTable {
  switch (chart.kind) {
    case "trend":
      return {
        columns: [chart.bucket === "day" ? "Day" : "Week ending", ...chart.series.map((s) => s.label)],
        rows: chart.series[0].points.map((p, i) => [
          formatDate(p.date),
          ...chart.series.map(({ points }) => {
            const { value } = points[i];
            return value === null ? "No data" : chart.unit === "percent" ? formatPercent(value) : formatNumber(value);
          }),
        ]),
      };
    case "severity":
      return { columns: ["Most serious issue", "Pages"], rows: chart.parts.map((p) => [p.label, formatNumber(p.value)]) };
    case "gain-loss":
      return {
        columns: [chart.bucket === "day" ? "Day" : "Week ending", "Gained", "Lost"],
        rows: chart.points.map((p) => [formatDate(p.date), p.gained, p.lost]),
      };
    case "position":
      return {
        columns: ["Brand", "Mention rate", "Answers"],
        rows: chart.rows.map((r) => [r.name, formatPercent(r.value), `${formatNumber(r.numerator)} of ${formatNumber(r.denominator)}`]),
      };
    case "types":
      return { columns: ["Type", "Recommendations"], rows: chart.rows.map((r) => [r.label, r.count]) };
  }
}
