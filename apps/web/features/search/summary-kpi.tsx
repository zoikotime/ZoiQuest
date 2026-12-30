import { METRIC_HELP, PERIOD_METRIC, movement, periodFigure, type PerformanceSummary, type PeriodMetric } from "@/lib/search";
import { Kpi } from "./ui";

/** One figure of a performance summary: its total, how it moved and what it was in the period before. */
export function SummaryKpi({
  summary,
  metric,
  href,
  linkLabel,
}: {
  summary: Extract<PerformanceSummary, { available: true }>;
  metric: PeriodMetric;
  href?: string;
  linkLabel?: string;
}) {
  const before = summary.previousTotals ? periodFigure(metric, summary.previousTotals[metric]) : null;
  const share = metric === "clicks" || metric === "impressions" ? summary.percentChange?.[metric] : null;
  return (
    <Kpi
      label={PERIOD_METRIC[metric]}
      help={METRIC_HELP[metric].text}
      value={periodFigure(metric, summary.totals[metric])}
      missing={summary.source === "import" ? "The file does not state it on every row" : "Google gave none for this period"}
      change={movement(metric, summary.difference?.[metric], share)}
      sub={before === null ? undefined : `${before} in the period before`}
      href={href}
      linkLabel={linkLabel}
    />
  );
}
