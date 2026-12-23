"use client";

import { Hint } from "@/components/ui/overlay";
import { formatNumber, formatPercent } from "@/lib/format";
import { ChartCard, type ChartTable } from "./chart-card";

export interface BarRow {
  label: string;
  /** null: not known. It is shown as such, never as 0. */
  value: number | null;
}

/**
 * Horizontal bars on one baseline, one hue, a value at each bar's tip. Rows keep the order given:
 * ranked rows largest first, ordered bands (such as depth or response time) in their own order.
 * The row is the hover and focus target; its tooltip adds the row's share of the total.
 */
export function BarList({ rows, unit, total }: { rows: BarRow[]; unit: string; total?: number }) {
  const known = rows.map((r) => r.value ?? 0);
  const max = Math.max(1, ...known);
  const sum = total ?? known.reduce((a, b) => a + b, 0);
  return (
    <ul className="space-y-1.5">
      {rows.map((row) => {
        const share = row.value !== null && sum > 0 ? row.value / sum : null;
        const text =
          row.value === null
            ? `${row.label}: not known`
            : `${row.label}: ${formatNumber(row.value)} ${unit}${share !== null ? `, ${formatPercent(share)} of ${formatNumber(sum)}` : ""}`;
        return (
          <li key={row.label}>
            <Hint
              content={
                row.value === null ? (
                  <span>Not known · {row.label}</span>
                ) : (
                  <span className="tabular-nums">
                    <strong className="font-semibold">{formatNumber(row.value)}</strong> {unit}
                    {share !== null && <> · {formatPercent(share)}</>}
                    <span className="block text-navy-ink">{row.label}</span>
                  </span>
                )
              }
            >
              <button
                type="button"
                aria-label={text}
                className="grid w-full cursor-default! grid-cols-[minmax(6rem,11rem)_1fr_auto] items-center gap-3 rounded px-1 py-1 text-start text-[0.8125rem] hover:bg-sunken focus-visible:bg-sunken"
              >
                <span className="truncate text-ink-soft">{row.label}</span>
                <span className="relative h-3" aria-hidden>
                  {row.value !== null && row.value > 0 && (
                    <span
                      className="absolute inset-y-0 start-0 min-w-0.5 rounded-e-[4px] bg-cobalt"
                      style={{ width: `${(row.value / max) * 100}%` }}
                    />
                  )}
                </span>
                <span className="min-w-10 text-end font-medium text-ink tabular-nums">
                  {row.value === null ? "Not known" : formatNumber(row.value)}
                </span>
              </button>
            </Hint>
          </li>
        );
      })}
    </ul>
  );
}

/** A bar list in a card, with its table view. */
export function BarListCard({
  title,
  description,
  rows,
  unit,
  total,
  footer,
  empty,
  className,
}: {
  title: string;
  description?: string;
  rows: BarRow[];
  unit: string;
  total?: number;
  footer?: string;
  /** Shown instead of the bars when there is nothing to plot, with the reason. */
  empty?: string | null;
  className?: string;
}) {
  const table: ChartTable = {
    columns: [title, `${unit[0].toUpperCase()}${unit.slice(1)}`],
    rows: rows.map((r) => [r.label, r.value === null ? "Not known" : formatNumber(r.value)]),
  };
  return (
    <ChartCard title={title} description={description} table={table} footer={footer} className={className}>
      {empty ? <p className="py-6 text-[0.8125rem] text-ink-muted">{empty}</p> : <BarList rows={rows} unit={unit} total={total} />}
    </ChartCard>
  );
}
