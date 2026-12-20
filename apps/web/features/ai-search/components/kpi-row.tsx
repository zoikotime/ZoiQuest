"use client";

import { Check, X } from "lucide-react";
import Link from "next/link";
import type { ReactNode } from "react";
import { EvidenceChip } from "@/components/evidence/badges";
import { MetricProof } from "@/components/evidence/metric-proof";
import { Card } from "@/components/ui/card";
import { formatNumber, formatPercent } from "@/lib/format";
import { cn } from "@/lib/utils";
import type { AiSearchReady, ReleaseRule } from "../schema";

export function KpiRow({ data }: { data: AiSearchReady }) {
  const { coverage, sample, actions, segments } = data;
  const lead = segments.filter((s) => s.evidenceClass === coverage.evidenceClass);
  const sum = (key: "partial" | "unavailable" | "blocked") => lead.reduce((n, s) => n + s[key], 0);
  const met = coverage.ratio >= coverage.floor;
  return (
    <div className="grid gap-4 md:grid-cols-3 xl:grid-cols-[1.6fr_1fr_1fr_1fr]">
      <PresenceIndex data={data} />

      <Kpi
        label="Evidence coverage"
        value={formatPercent(coverage.ratio, 0)}
        note={`${met ? "Above" : "Below"} the ${formatPercent(coverage.floor, 0)} proposed floor`}
        visual={<Meter position={coverage.ratio} threshold={coverage.floor} met={met} />}
        rows={[
          ["Planned answers", formatNumber(coverage.planned)],
          ["Incomplete", formatNumber(sum("partial"))],
          ["Unavailable", formatNumber(sum("unavailable"))],
          ["Rights blocked", formatNumber(sum("blocked"))],
        ]}
      />

      <Kpi
        label="Observed sample"
        value={formatNumber(sample.valid)}
        note="Valid answers"
        visual={<EvidenceChip evidenceClass={sample.evidenceClass} />}
        rows={[
          ["Effective sample", formatNumber(sample.effective)],
          ...(sample.otherClass
            ? [[`${sample.otherClass.evidenceClass}, separate`, formatNumber(sample.otherClass.valid)] as Row]
            : []),
          ["Publisher totals", <span key="p" title={sample.publisher.reason}>Not connected</span>],
        ]}
      />

      <Kpi
        label="AI action status"
        value={formatNumber(actions.awaitingReview)}
        note="Awaiting review"
        visual={
          <Link href="/content-optimization" className="inline-flex min-h-6 items-center text-[0.8125rem] font-medium text-cobalt-deep hover:underline">
            Open recommendations
          </Link>
        }
        rows={[
          ["Investigating", formatNumber(actions.investigating)],
          ["Draft", formatNumber(actions.draft)],
          ["Agent write access", "None"],
        ]}
      />
    </div>
  );
}

type Row = [label: string, value: ReactNode];

function Kpi({ label, value, note, visual, rows }: { label: string; value: string; note: string; visual: ReactNode; rows: Row[] }) {
  return (
    <Card className="flex flex-col p-5" aria-label={label}>
      <h2 className="text-[0.8125rem] font-medium text-ink-muted">{label}</h2>
      <p className="mt-2 text-4xl leading-10 font-semibold tracking-tight">{value}</p>
      <p className="mt-1 text-[0.8125rem] text-ink-soft">{note}</p>
      <div className="mt-3 flex min-h-6 items-center *:w-full [&>a]:w-auto [&>button]:w-auto">{visual}</div>
      <dl className="mt-auto space-y-1.5 pt-4 text-xs">
        {rows.map(([term, detail]) => (
          <div key={term} className="flex justify-between gap-3">
            <dt className="text-ink-muted">{term}</dt>
            <dd className="text-end font-medium tabular-nums">{detail}</dd>
          </div>
        ))}
      </dl>
    </Card>
  );
}

function Meter({ position, threshold, met, navy }: { position: number; threshold: number; met: boolean; navy?: boolean }) {
  return (
    <div aria-hidden className={cn("relative h-2 rounded-full", navy ? "bg-navy-line" : "bg-line")}>
      <div
        className={cn("h-full rounded-full", met ? "bg-teal" : navy ? "bg-[#e0a23a]" : "bg-amber")}
        style={{ width: `${Math.min(position, 1) * 100}%` }}
      />
      <div
        className={cn("absolute -inset-y-1 w-0.5 rounded", navy ? "bg-white" : "bg-ink")}
        style={{ insetInlineStart: `${threshold * 100}%` }}
      />
    </div>
  );
}

function PresenceIndex({ data }: { data: AiSearchReady }) {
  const { metric, rules } = data.dpi;
  const published = "value" in metric;
  return (
    <section aria-label={metric.name} className="on-navy flex flex-col rounded-card bg-navy p-5 text-white md:col-span-3 xl:col-span-1">
      <div className="flex items-start justify-between gap-3">
        <h2 className="text-[0.8125rem] font-medium text-navy-ink">{metric.name}</h2>
        <MetricProof
          metric={metric}
          label="Why?"
          facts={rules.map((rule) => [rule.label, `${rule.observed} (needs ${rule.required})`])}
          className="-me-2 -mt-1.5 text-navy-ink hover:bg-navy-raised hover:text-white"
        />
      </div>
      <p className="mt-1 text-[2.75rem] leading-none font-semibold tracking-tight">
        {published ? metric.value.toFixed(1) : "Withheld"}
      </p>
      <p className="mt-2.5 text-[0.8125rem] text-navy-ink">
        {"reasons" in metric ? "The evidence does not yet support a score. This is not a score of zero." : metric.note}
      </p>
      <ul className="mt-4 grid flex-1 content-end gap-3 border-t border-navy-line pt-4 sm:grid-cols-3 xl:grid-cols-1">
        {rules.map((rule) => (
          <Rule key={rule.id} rule={rule} />
        ))}
      </ul>
    </section>
  );
}

function Rule({ rule }: { rule: ReleaseRule }) {
  const Icon = rule.passed ? Check : X;
  return (
    <li className="text-xs">
      <div className="flex items-center justify-between gap-2">
        <span className="flex items-center gap-1.5">
          <Icon className={cn("size-3.5", rule.passed ? "text-[#5fd0bf]" : "text-[#f0b95a]")} aria-hidden />
          <span className="sr-only">{rule.passed ? "Met: " : "Not met: "}</span>
          {rule.label}
        </span>
        <span className="text-navy-ink">
          <span className="font-medium text-white">{rule.observed}</span>
          {rule.position !== null && ` of ${rule.required}`}
        </span>
      </div>
      {rule.position !== null && rule.threshold !== null && (
        <div className="mt-1.5">
          <Meter navy position={rule.position} threshold={rule.threshold} met={rule.passed} />
        </div>
      )}
    </li>
  );
}
