"use client";

import { Button } from "@/components/ui/button";
import { Drawer } from "@/components/ui/overlay";
import { formatNumber, formatPercent } from "@/lib/format";
import type { MetricResult } from "@/lib/metric";
import { EVIDENCE_CLASS } from "@/lib/status";
import { EvidenceChip, StatusBadge } from "./badges";

/** MetricProofPanel: definition, counts, coverage and version. */
export function MetricProof({
  metric,
  facts = [],
  className,
  label = "View proof",
}: {
  metric: MetricResult;
  facts?: [string, string][];
  className?: string;
  label?: string;
}) {
  const measured = "value" in metric;
  const rows: [string, string][] = [
    ...(measured
      ? ([
          ["Numerator", `${formatNumber(metric.numerator)} ${metric.unit}`],
          ["Denominator", `${formatNumber(metric.denominator)} ${metric.unit}`],
          ["Interval", metric.interval ? metric.interval.map((v) => formatPercent(v)).join(" to ") : "Not shown"],
        ] as [string, string][])
      : []),
    ...facts,
    ["Metric version", metric.version],
    ["Metric ID", metric.id],
  ];
  return (
    <Drawer
      title={metric.name}
      description={metric.definition}
      trigger={
        <Button size="sm" variant="ghost" className={className} aria-label={`${label}: ${metric.name}`}>
          {label}
        </Button>
      }
    >
      <div className="space-y-6">
        <div>
          <p className="text-3xl font-semibold tracking-tight">{measured ? formatPercent(metric.value) : "No value shown"}</p>
          <div className="mt-2 flex flex-wrap gap-2">
            {metric.status === "SUPPRESSED" && <StatusBadge status="WITHHELD" />}
            {metric.status === "NOT_OBSERVED" && <StatusBadge status="UNAVAILABLE" />}
            {metric.status === "RIGHTS_INVALIDATED" && <StatusBadge status="RIGHTS_BLOCKED" />}
            <EvidenceChip evidenceClass={metric.evidenceClass} />
          </div>
        </div>
        {"reasons" in metric && (
          <section>
            <h3 className="font-semibold">Why there is no value</h3>
            <ul className="mt-2 list-disc space-y-1.5 ps-5 text-ink-soft">
              {metric.reasons.map((reason) => (
                <li key={reason}>{reason}</li>
              ))}
            </ul>
          </section>
        )}
        <dl className="divide-y divide-line border-y border-line">
          {rows.map(([term, value]) => (
            <div key={term} className="flex justify-between gap-6 py-2.5">
              <dt className="text-ink-muted">{term}</dt>
              <dd className="text-end font-medium">{value}</dd>
            </div>
          ))}
        </dl>
        <section className="text-ink-soft">
          <h3 className="font-semibold text-ink">How to read this</h3>
          {measured && <p className="mt-1">{metric.note}</p>}
          <p className="mt-1">{EVIDENCE_CLASS[metric.evidenceClass].meaning}</p>
        </section>
      </div>
    </Drawer>
  );
}
