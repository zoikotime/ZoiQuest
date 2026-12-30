"use client";

import { useState, type ReactNode } from "react";
import { ChartCard } from "@/components/charts/chart-card";
import { formatDate, formatNumber } from "@/lib/format";
import { METRIC_HELP, PERIOD_METRIC, REVISABLE, dailyTrend, percent, trendTable, type Figures, type PeriodMetric } from "@/lib/search";
import { cn } from "@/lib/utils";
import { TimeSeries } from "./time-series";
import { Explain, ViewTabs } from "./ui";

const METRICS: PeriodMetric[] = ["clicks", "impressions", "ctr", "position"];
const compact = new Intl.NumberFormat("en-US", { notation: "compact", maximumFractionDigits: 1 });

const FORMAT: Record<PeriodMetric, (value: number) => string> = {
  clicks: formatNumber,
  impressions: formatNumber,
  ctr: (value) => percent(value) ?? "",
  position: (value) => value.toFixed(1),
};

/**
 * A figure over time, one at a time, as clicks and impressions are too far apart for one axis. Only
 * figures the source has are offered, and a day without figures is a gap, never a zero.
 */
export function TrendCard({
  source,
  trend,
  description,
  height = 240,
  fill,
  className,
  footer,
}: {
  source: "gsc" | "import";
  trend: (Figures & { date: string; recent?: boolean | null })[];
  description?: ReactNode;
  height?: number;
  /** As tall as the card beside it, and at least `height`. */
  fill?: boolean;
  className?: string;
  footer?: ReactNode;
}) {
  const days = dailyTrend({ source, trend });
  const offered = METRICS.filter((metric) => days.some((day) => day[metric] !== null));
  const [chosen, setChosen] = useState<PeriodMetric>("clicks");
  const metric = offered.includes(chosen) ? chosen : offered[0];
  if (days.length < 2 || !metric) return null;
  const label = PERIOD_METRIC[metric];
  return (
    <ChartCard
      className={cn(fill && "flex flex-col [&>:last-child]:flex [&>:last-child]:flex-1 [&>:last-child]:flex-col", className)}
      title={`${label} over time`}
      description={description}
      table={trendTable({ source, trend: days })}
      aside={
        <>
          {offered.length > 1 && (
            <ViewTabs label="Figure shown" value={metric} options={offered.map((m) => ({ value: m, label: m === "position" ? "Position" : PERIOD_METRIC[m] }))} onChange={setChosen} />
          )}
          <Explain label={label}>{METRIC_HELP[metric].text}</Explain>
        </>
      }
      footer={footer}
    >
      <TimeSeries
        kind="line"
        height={height}
        fill={fill}
        places={metric === "position"}
        ariaLabel={`${label} over time`}
        format={FORMAT[metric]}
        formatAxis={metric === "clicks" || metric === "impressions" ? (n) => compact.format(n) : metric === "position" ? String : FORMAT[metric]}
        marked={source === "gsc" ? { label: REVISABLE, at: days.map((day) => day.recent === true) } : undefined}
        series={[
          {
            id: metric,
            label,
            color: "var(--color-cobalt)",
            points: days.map((day) => ({ label: formatDate(day.date), value: day[metric], missingReason: "No figures for this day" })),
          },
        ]}
      />
    </ChartCard>
  );
}
