"use client";

import Link from "next/link";
import { EvidenceChip, StatusBadge } from "@/components/evidence/badges";
import { GateBadge } from "@/components/evidence/gate";
import { MetricProof } from "@/components/evidence/metric-proof";
import { ChartCard } from "@/components/charts/chart-card";
import { TimeSeries } from "@/components/charts/time-series";
import { Card } from "@/components/ui/card";
import { rateHref } from "@/lib/answers";
import { ENGINE_COLOR } from "@/lib/engines";
import { formatDate, formatNumber, formatPercent } from "@/lib/format";
import type { MetricResult } from "@/lib/metric";
import type { AiSearchReady } from "../schema";

export function Visibility({ data }: { data: AiSearchReady }) {
  const { organic, sponsored, commerce, meta } = data;
  const points = organic.trend[0]?.points ?? [];
  return (
    <section aria-labelledby="visibility-title">
      <SectionTitle id="visibility-title" title="Answer visibility" note="Organic, sponsored and shopping results use different counts and are never combined." />
      <div className="grid gap-5 xl:grid-cols-3">
        <ChartCard
          className="xl:col-span-2"
          title="Organic answer presence"
          description={`Observed mention rate by ${meta.bucket}. Same question cohort throughout.`}
          aside={<EvidenceChip evidenceClass={data.coverage.evidenceClass} compact />}
          table={{
            columns: [meta.bucket === "day" ? "Day" : "Week ending", ...organic.trend.map((s) => s.label)],
            rows: points.map((p, i) => [
              formatDate(p.date),
              ...organic.trend.map((s) => {
                const q = s.points[i];
                return q.value === null ? "No data" : `${formatPercent(q.value)} (${q.numerator}/${q.denominator})`;
              }),
            ]),
          }}
        >
          <TimeSeries
            kind="line"
            height={210}
            ariaLabel={`Observed mention rate by ${meta.bucket} for ${organic.trend.map((s) => s.label).join(" and ")}`}
            format={(v) => formatPercent(v, 0)}
            series={organic.trend.map((s) => ({
              id: s.id,
              label: s.label,
              color: ENGINE_COLOR[s.id],
              points: s.points.map((p) => ({
                label: formatDate(p.date),
                value: p.value,
                detail: p.value === null ? undefined : `${p.numerator} of ${p.denominator} answers`,
                missingReason: p.missingReason,
              })),
            }))}
          />
          <dl className="mt-5 grid gap-4 border-t border-line pt-4 sm:grid-cols-3">
            {organic.metrics.map((metric) => (
              <Rate key={metric.id} metric={metric} />
            ))}
          </dl>
        </ChartCard>
        <div className="grid gap-5 sm:grid-cols-2 xl:grid-cols-1">
          <Separate metric={sponsored} title="Sponsored answer presence" />
          <Separate metric={commerce} title="Shopping card visibility" />
        </div>
      </div>
    </section>
  );
}

export function SectionTitle({ id, title, note }: { id: string; title: string; note?: string }) {
  return (
    <div className="mb-3">
      <h2 id={id} className="text-lg leading-7 font-semibold tracking-tight">{title}</h2>
      {note && <p className="text-ink-soft">{note}</p>}
    </div>
  );
}

const COUNTED = { "mention-rate": "named", "citation-rate": "cited", "recommendation-rate": "recommended" } as const;

/** Each rate leads to the answers it counts. */
function Rate({ metric }: { metric: MetricResult }) {
  if (!("value" in metric)) return null;
  return (
    <div className="min-w-0">
      <dt className="text-[0.8125rem] text-ink-muted">{metric.name}</dt>
      <dd>
        <span className="text-2xl font-semibold tracking-tight">{formatPercent(metric.value)}</span>
        <Link
          href={rateHref(metric.evidenceClass, COUNTED[metric.id as keyof typeof COUNTED])}
          className="flex min-h-6 w-fit items-center text-xs font-medium text-cobalt-deep underline-offset-4 hover:underline"
        >
          {formatNumber(metric.numerator)} of {formatNumber(metric.denominator)} answers
        </Link>
        <MetricProof metric={metric} className="-ms-2.5 text-cobalt-deep" />
      </dd>
    </div>
  );
}

function Separate({ title, metric }: { title: string; metric: MetricResult }) {
  return (
    <Card className="flex flex-col p-5">
      <h3 className="mb-1.5 text-[0.9375rem] font-semibold">{title}</h3>
      <div>
        <GateBadge gate="G2" />
      </div>
      {"value" in metric ? (
        <>
          <p className="mt-3 text-3xl font-semibold tracking-tight">{formatPercent(metric.value)}</p>
          <p className="text-xs text-ink-muted">
            {formatNumber(metric.numerator)} of {formatNumber(metric.denominator)} {metric.unit}
          </p>
          <p className="mt-3 text-[0.8125rem] text-ink-soft">{metric.note}</p>
        </>
      ) : (
        <>
          <div className="mt-3">
            <StatusBadge status="UNAVAILABLE" />
          </div>
          <p className="mt-3 text-[0.8125rem] text-ink-soft">{metric.reasons[0]}</p>
        </>
      )}
      <div className="mt-auto pt-2">
        <MetricProof metric={metric} className="-ms-2.5 text-cobalt-deep" />
      </div>
    </Card>
  );
}
