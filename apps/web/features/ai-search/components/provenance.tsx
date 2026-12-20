import { CopyId } from "@/components/evidence/states";
import { Card } from "@/components/ui/card";
import { formatDateTime } from "@/lib/format";
import { cn } from "@/lib/utils";
import type { AiSearchReady } from "../schema";

/** Where the figures come from: batch, cohort, versions and markets. */
export function Provenance({ data }: { data: AiSearchReady }) {
  const { meta, regions } = data;
  return (
    <Card aria-labelledby="provenance-title" className="p-5">
      <h2 id="provenance-title" className="text-[0.9375rem] font-semibold">Data source and method</h2>
      <dl className="mt-3 grid gap-x-8 gap-y-4 sm:grid-cols-2 lg:grid-cols-4">
        {[
          ["Last capture batch", formatDateTime(meta.lastBatchAt)],
          ["Question cohort", meta.cohort],
          ["Score and parser version", `${meta.methodVersion}, ${meta.parserVersion}`],
        ].map(([term, value]) => (
          <div key={term}>
            <dt className="text-xs text-ink-muted">{term}</dt>
            <dd className="mt-0.5 text-[0.8125rem] font-medium">{value}</dd>
          </div>
        ))}
        <div>
          <dt className="text-xs text-ink-muted">Rights snapshot and request</dt>
          <dd className="mt-1 flex flex-wrap gap-1.5">
            <CopyId id={meta.rightsSnapshot} />
            <CopyId id={meta.requestId} />
          </dd>
        </div>
      </dl>
      <div className="mt-4 border-t border-line pt-4">
        <h3 className="text-xs text-ink-muted">Market coverage</h3>
        <ul className="mt-1.5 flex flex-wrap gap-x-6 gap-y-1.5 text-[0.8125rem]">
          {regions.map((region) => (
            <li key={region.market} className="flex items-center gap-2">
              <span aria-hidden className={cn("size-2 rounded-full", region.tone === "positive" ? "bg-teal" : "border border-ink-muted")} />
              <span className="font-medium">{region.market}</span>
              <span className="text-ink-muted">{region.status}</span>
            </li>
          ))}
        </ul>
      </div>
    </Card>
  );
}
