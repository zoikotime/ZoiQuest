"use client";

import { StatusBadge } from "@/components/evidence/badges";
import { useConsole } from "@/components/shell/console-provider";
import { QueryView } from "@/components/shell/query-view";
import { useScopedQuery } from "@/components/shell/use-scoped-query";
import { Card, CardHeader } from "@/components/ui/card";
import { Select } from "@/components/ui/select";
import { PREVIOUS, type Comparison } from "@/lib/comparison";
import { formatChange, formatFigure } from "@/lib/format";
import type { WorkspaceId } from "@/lib/workspaces";
import { comparisonFetcher } from "./service";

/** Compares this area with the previous period or a competitor, or says why it cannot. */
export function CompareCard({ area }: { area: WorkspaceId }) {
  const { context, compareWith, setCompareWith } = useConsole();
  const query = useScopedQuery(`comparison:${compareWith}`, comparisonFetcher(compareWith));
  const options = [{ value: PREVIOUS, label: "Previous period" }, ...context.competitors.map((c) => ({ value: c.id, label: c.name }))];
  return (
    <Card aria-label="Comparison">
      <CardHeader title="Comparison" description="Both sides must share the same basis. Otherwise no figure is shown.">
        <Select label="Compare with" value={compareWith} options={options} onChange={setCompareWith} className="h-8" />
      </CardHeader>
      <div className="min-h-44 border-t border-line p-5">
        {query.data || query.error ? (
          <QueryView query={query} label="Loading the comparison">
            {({ comparisons }) => <Result comparison={comparisons[area]} />}
          </QueryView>
        ) : (
          <p role="status" className="text-ink-muted">Loading the comparison</p>
        )}
      </div>
    </Card>
  );
}

function Result({ comparison }: { comparison: Comparison }) {
  if (comparison.status === "NOT_COMPARABLE") {
    return (
      <div className="space-y-2">
        <p className="font-medium">{comparison.measure}</p>
        <StatusBadge status={comparison.reason} />
        <p className="max-w-[90ch] text-ink-soft">{comparison.explanation}</p>
      </div>
    );
  }
  const { measure, format, current, other, basis, caveat } = comparison;
  return (
    <div className="space-y-3">
      <p className="font-medium">{measure}</p>
      <dl className="grid gap-x-8 gap-y-4 sm:grid-cols-3">
        {[
          [current.label, formatFigure(current.value, format), current.context],
          [other.label, formatFigure(other.value, format), other.context],
          ["Difference", formatChange(current.value - other.value, format), `${current.label} minus ${other.label}`],
        ].map(([label, value, context]) => (
          <div key={label}>
            <dt className="text-[0.8125rem] text-ink-muted">{label}</dt>
            <dd className="text-2xl leading-8 font-semibold tracking-tight">{value}</dd>
            <dd className="text-xs text-ink-muted">{context}</dd>
          </div>
        ))}
      </dl>
      <p className="max-w-[100ch] text-[0.8125rem] text-ink-soft">
        <span className="font-medium text-ink">Basis:</span> {basis}. {caveat}
      </p>
    </div>
  );
}
