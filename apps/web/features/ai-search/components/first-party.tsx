"use client";

import { EvidenceChip } from "@/components/evidence/badges";
import { GateBadge } from "@/components/evidence/gate";
import { ChartCard } from "@/components/charts/chart-card";
import { TimeSeries } from "@/components/charts/time-series";
import { Card } from "@/components/ui/card";
import { Badge } from "@/components/ui/badge";
import { formatDate, formatNumber } from "@/lib/format";
import type { AiSearchReady } from "../schema";
import { SectionTitle } from "./visibility";

const compact = new Intl.NumberFormat("en-US", { notation: "compact" });

export function FirstParty({ data }: { data: AiSearchReady }) {
  const { requests, requestTotal, missingPeriods, referrals, conversions } = data.firstParty;
  const { bucket } = data.meta;
  return (
    <section aria-labelledby="first-party-title">
      <SectionTitle id="first-party-title" title="First-party signals" note="Activity recorded on sites the customer owns. It does not represent all AI usage." />
      <div className="grid gap-5 xl:grid-cols-3">
        <ChartCard
          className="xl:col-span-2"
          title="Verified agent requests"
          description={`${formatNumber(requestTotal)} requests recorded${missingPeriods ? `, with ${missingPeriods} ${missingPeriods === 1 ? "day" : "days"} of logs missing` : ""}`}
          aside={
            <>
              <EvidenceChip evidenceClass="L" compact />
              <GateBadge gate="G2" />
            </>
          }
          table={{
            columns: [bucket === "day" ? "Day" : "Week ending", "Verified requests"],
            rows: requests.points.map((p) => [formatDate(p.date), p.value === null ? "No logs" : formatNumber(p.value)]),
          }}
          footer="Unverified agents are excluded. A request is not a person or a visit."
        >
          <TimeSeries
            kind="column"
            height={190}
            ariaLabel={`Verified agent requests by ${bucket}`}
            format={(v) => (v >= 10_000 ? compact.format(v) : formatNumber(v))}
            series={[
              {
                id: requests.id,
                label: "Verified requests",
                color: "var(--color-cobalt)",
                points: requests.points.map((p) => ({ label: formatDate(p.date), value: p.value, missingReason: p.missingReason })),
              },
            ]}
          />
        </ChartCard>
        <Card className="flex flex-col p-5">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <h3 className="text-[0.9375rem] font-semibold">Owned-site outcomes</h3>
            <GateBadge gate="G2" />
          </div>
          {[referrals, conversions].map((metric) => (
            <div key={metric.id} className="mt-4 border-t border-line pt-4">
              <p className="text-[0.8125rem] text-ink-muted">{metric.name}</p>
              <div className="mt-1 flex flex-wrap items-end gap-x-6 gap-y-2">
                <p>
                  <span className="block text-2xl font-semibold tracking-tight">{formatNumber(metric.observed)}</span>
                  <Badge tone="positive">Observed</Badge>
                </p>
                {metric.modeled !== null && (
                  <p>
                    <span className="block text-2xl font-semibold tracking-tight">{formatNumber(metric.modeled)}</span>
                    <Badge tone="modeled">Modeled</Badge>
                  </p>
                )}
              </div>
              <p className="mt-2 text-xs text-ink-muted">{metric.caveat}</p>
            </div>
          ))}
        </Card>
      </div>
    </section>
  );
}
