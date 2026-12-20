"use client";

import { TimeSeries } from "@/components/charts/time-series";
import { Badge } from "@/components/ui/badge";
import { cn } from "@/lib/utils";
import type { Visual } from "./types";

const money = new Intl.NumberFormat("en-US", { style: "currency", currency: "USD" });

export function ScreenVisual({ visual }: { visual: Visual }) {
  switch (visual.kind) {
    case "diff":
      return <Diff {...visual} />;
    case "interval":
      return <Interval {...visual} />;
    case "spend":
      return <Spend {...visual} />;
    case "plans":
      return (
        <ul className="grid gap-4 sm:grid-cols-3">
          {visual.plans.map((plan) => (
            <li key={plan.name} className="rounded-md border border-line p-4">
              <h4 className="font-semibold">{plan.name}</h4>
              <ul className="mt-2 space-y-1 text-ink-soft">
                {plan.lines.map((line) => (
                  <li key={line}>{line}</li>
                ))}
              </ul>
            </li>
          ))}
        </ul>
      );
    case "answer":
      return (
        <figure className="rounded-md border border-line bg-sunken p-5">
          <figcaption className="text-xs font-medium text-ink-muted">{visual.heading}</figcaption>
          <blockquote className="mt-2 max-w-[65ch] text-base leading-7">{visual.text}</blockquote>
          <ul className="mt-3 flex flex-wrap gap-2">
            {visual.marks.map((mark) => (
              <li key={mark}>
                <Badge tone="info">{mark}</Badge>
              </li>
            ))}
          </ul>
        </figure>
      );
    case "hourly":
      return (
        <TimeSeries
          kind="column"
          height={190}
          ariaLabel="Verified requests by hour"
          format={String}
          series={[
            {
              id: "hourly",
              label: "Verified requests",
              color: "var(--color-cobalt)",
              points: visual.values.map((value, hour) => ({
                label: `${String(hour).padStart(2, "0")}:00`,
                value,
                missingReason: value === null ? "No logs were delivered." : null,
              })),
            },
          ]}
        />
      );
  }
}

/** Whole text on both sides. Changed lines are marked in words, not just colour. */
function Diff({ before, after }: Extract<Visual, { kind: "diff" }>) {
  return (
    <div className="grid gap-4 md:grid-cols-2">
      {[
        { title: "Before", lines: before, other: after, sign: "−", word: "Removed", tone: "bg-rose-wash text-rose-deep" },
        { title: "After", lines: after, other: before, sign: "+", word: "Added", tone: "bg-teal-wash text-teal-deep" },
      ].map((side) => (
        <div key={side.title} className="min-w-0 rounded-md border border-line">
          <h4 className="border-b border-line bg-sunken px-3 py-2 text-[0.8125rem] font-semibold">{side.title}</h4>
          <ol className="py-2 font-mono text-[0.8125rem]">
            {side.lines.map((line, i) => {
              const changed = line !== side.other[i];
              return (
                <li key={line} className={cn("flex gap-2 px-3 py-1 break-all", changed && side.tone)}>
                  <span aria-hidden className="w-3 shrink-0">{changed ? side.sign : ""}</span>
                  {changed && <span className="sr-only">{side.word}: </span>}
                  {line}
                </li>
              );
            })}
          </ol>
        </div>
      ))}
    </div>
  );
}

function Interval({ low, high, estimate, min, max, unit }: Extract<Visual, { kind: "interval" }>) {
  const at = (value: number) => `${((value - min) / (max - min)) * 100}%`;
  return (
    <div
      role="img"
      dir="ltr"
      aria-label={`Estimate ${estimate} ${unit}, range ${low} to ${high}. The range ${low < 0 && high > 0 ? "includes" : "does not include"} zero.`}
      className="px-4 pt-6"
    >
      <div className="relative h-16">
        <div className="absolute inset-x-0 top-1/2 h-px bg-line-strong" />
        <div
          className="absolute top-1/2 h-7 -translate-y-1/2 rounded bg-cobalt-mid/60"
          style={{ left: at(low), width: `${((high - low) / (max - min)) * 100}%` }}
        />
        <div className="absolute inset-y-0 border-l-[1.5px] border-dashed border-ink-soft" style={{ left: at(0) }} />
        <div
          className="absolute top-1/2 size-3 -translate-1/2 rounded-full bg-cobalt ring-2 ring-surface"
          style={{ left: at(estimate) }}
        />
      </div>
      <div className="relative h-5 text-xs text-ink-muted">
        <span className="absolute -translate-x-1/2" style={{ left: at(low) }}>{low}</span>
        <span className="absolute -translate-x-1/2 font-medium text-ink" style={{ left: at(0) }}>0</span>
        <span className="absolute -translate-x-1/2" style={{ left: at(high) }}>{high}</span>
      </div>
      <p className="mt-1 text-center text-xs text-ink-muted">Change in {unit}</p>
    </div>
  );
}

function Spend({ parts, cap }: Extract<Visual, { kind: "spend" }>) {
  const fills = ["bg-cobalt", "bg-cobalt-mid"];
  const remaining = cap - parts.reduce((sum, part) => sum + part.amount, 0);
  return (
    <div>
      <div aria-hidden className="flex h-4 gap-0.5 rounded bg-line">
        {parts.map((part, i) => (
          <div key={part.label} className={cn("rounded", fills[i])} style={{ width: `${(part.amount / cap) * 100}%` }} />
        ))}
      </div>
      <dl className="mt-4 grid grid-cols-2 gap-4 sm:grid-cols-4">
        {[...parts, { label: "Remaining", amount: remaining }, { label: "Hard cap", amount: cap }].map((part, i) => (
          <div key={part.label}>
            <dt className="flex items-center gap-2 text-[0.8125rem] text-ink-muted">
              {i < 3 && <span aria-hidden className={cn("size-2.5 rounded-xs", fills[i] ?? "bg-line")} />}
              {part.label}
            </dt>
            <dd className="text-xl font-semibold tracking-tight">{money.format(part.amount)}</dd>
          </div>
        ))}
      </dl>
    </div>
  );
}
