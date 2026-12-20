"use client";

import { useId, useState, type KeyboardEvent, type PointerEvent } from "react";
import { useWidth } from "./use-width";

export interface ChartPoint {
  label: string;
  value: number | null;
  detail?: string;
  missingReason?: string | null;
}
export interface ChartSeries {
  id: string;
  label: string;
  color: string;
  points: ChartPoint[];
}

const MARGIN = { top: 12, right: 12, bottom: 26, left: 46 };

export function niceScale(max: number) {
  const rough = max / 4;
  const power = 10 ** Math.floor(Math.log10(rough));
  const step = [1, 2, 2.5, 5, 10].map((m) => m * power).find((s) => s >= rough * 0.999)!;
  return { step, top: Math.ceil((max / step) * 0.999) * step };
}

/** Breaks the line at every missing value, so a gap is never bridged. */
export function linePath(values: (number | null)[], x: (i: number) => number, y: (v: number) => number) {
  let drawing = false;
  let path = "";
  values.forEach((value, i) => {
    if (value === null) {
      drawing = false;
      return;
    }
    path += `${drawing ? "L" : "M"}${x(i).toFixed(1)},${y(value).toFixed(1)}`;
    drawing = true;
  });
  return path;
}

/**
 * Line or column chart over time. Missing values are drawn as a hatched gap.
 * They are never joined up and never drawn as zero.
 */
export function TimeSeries({
  series,
  kind,
  height = 220,
  format,
  ariaLabel,
}: {
  series: ChartSeries[];
  kind: "line" | "column";
  height?: number;
  format: (value: number) => string;
  ariaLabel: string;
}) {
  const [ref, width] = useWidth();
  const [active, setActive] = useState<number | null>(null);
  const id = useId();

  const labels = series[0]?.points.map((p) => p.label) ?? [];
  const count = labels.length;
  const values = series.flatMap((s) => s.points.flatMap((p) => (p.value === null ? [] : [p.value])));
  const { step, top } = niceScale(Math.max(...values, 0.0001));
  const plotW = Math.max(width - MARGIN.left - MARGIN.right, 10);
  const plotH = height - MARGIN.top - MARGIN.bottom;
  const band = plotW / count;
  const x = (i: number) => MARGIN.left + band * (i + 0.5);
  const y = (v: number) => MARGIN.top + plotH * (1 - v / top);
  const ticks = Array.from({ length: Math.round(top / step) + 1 }, (_, i) => i * step);
  const labelEvery = Math.max(1, Math.ceil(count / Math.max(2, Math.floor(plotW / 72))));
  const gaps = series.filter((s) => s.points.some((p) => p.value === null));

  const move = (event: PointerEvent<SVGSVGElement>) => {
    const box = event.currentTarget.getBoundingClientRect();
    const index = Math.floor((event.clientX - box.left - MARGIN.left) / band);
    setActive(Math.min(count - 1, Math.max(0, index)));
  };
  const onKeyDown = (event: KeyboardEvent) => {
    const from = active ?? count - 1;
    const to = { ArrowLeft: from - 1, ArrowRight: from + 1, Home: 0, End: count - 1 }[event.key];
    if (event.key === "Escape") setActive(null);
    if (to === undefined) return;
    event.preventDefault();
    setActive(Math.min(count - 1, Math.max(0, to)));
  };

  return (
    <div>
      <ul className="mb-3 flex flex-wrap gap-x-5 gap-y-1 text-xs text-ink-soft">
        {series.length > 1 &&
          series.map((s) => (
            <li key={s.id} className="flex items-center gap-2">
              <span aria-hidden className="h-0.5 w-4 rounded" style={{ background: s.color }} />
              {s.label}
            </li>
          ))}
        {gaps.length > 0 && (
          <li className="flex items-center gap-2">
            <span aria-hidden className="fill-missing h-3 w-4 rounded-xs border border-line-strong" />
            {series.length > 1 ? `No data, ${gaps.map((s) => s.label).join(" and ")}` : "No data"}
          </li>
        )}
      </ul>
      {/* Time runs left to right in every language. */}
      <div ref={ref} className="relative" dir="ltr">
        <svg
          width={width}
          height={height}
          className="block max-w-full"
          role="img"
          tabIndex={0}
          aria-label={ariaLabel}
          aria-describedby={`${id}-help`}
          onPointerMove={move}
          onPointerLeave={() => setActive(null)}
          onFocus={() => setActive((a) => a ?? count - 1)}
          onBlur={() => setActive(null)}
          onKeyDown={onKeyDown}
        >
          <defs>
            <pattern id={`${id}-gap`} width="6" height="6" patternUnits="userSpaceOnUse" patternTransform="rotate(45)">
              <rect width="1.5" height="6" fill="var(--color-line-strong)" />
            </pattern>
          </defs>
          {ticks.map((tick) => (
            <g key={tick}>
              <line x1={MARGIN.left} x2={width - MARGIN.right} y1={y(tick)} y2={y(tick)} stroke="var(--color-line)" />
              <text x={MARGIN.left - 8} y={y(tick) + 4} textAnchor="end" className="fill-ink-muted text-[11px] tabular-nums">
                {format(tick)}
              </text>
            </g>
          ))}
          {labels.map((label, i) =>
            i % labelEvery === 0 ? (
              <text key={i} x={x(i)} y={height - 8} textAnchor="middle" className="fill-ink-muted text-[11px]">
                {label}
              </text>
            ) : null,
          )}
          {labels.map((_, i) =>
            series.some((s) => s.points[i].value === null) ? (
              <rect key={i} x={x(i) - band / 2} y={MARGIN.top} width={band} height={plotH} fill={`url(#${id}-gap)`} opacity={0.7} />
            ) : null,
          )}
          {kind === "column" &&
            series[0]?.points.map((p, i) => {
              if (p.value === null) return null;
              const w = Math.min(24, Math.max(2, band - 2));
              const h = Math.max(plotH + MARGIN.top - y(p.value), 1);
              const r = Math.min(4, w / 2, h);
              return (
                <path
                  key={i}
                  d={`M${x(i) - w / 2},${y(0)}v${-(h - r)}q0,${-r} ${r},${-r}h${w - 2 * r}q${r},0 ${r},${r}v${h - r}z`}
                  fill={series[0].color}
                  opacity={active === null || active === i ? 1 : 0.45}
                />
              );
            })}
          {active !== null && kind === "line" && (
            <line x1={x(active)} x2={x(active)} y1={MARGIN.top} y2={MARGIN.top + plotH} stroke="var(--color-ink-muted)" />
          )}
          {kind === "line" &&
            series.map((s) => (
              <g key={s.id}>
                <path
                  d={linePath(s.points.map((p) => p.value), x, y)}
                  fill="none"
                  stroke={s.color}
                  strokeWidth={2}
                  strokeLinejoin="round"
                  strokeLinecap="round"
                />
                {s.points.map((p, i) => {
                  if (p.value === null) return null;
                  const alone = s.points[i - 1]?.value == null && s.points[i + 1]?.value == null;
                  if (active !== i && i !== count - 1 && !alone) return null;
                  return (
                    <circle key={i} cx={x(i)} cy={y(p.value)} r={4} fill={s.color} stroke="var(--color-surface)" strokeWidth={2} />
                  );
                })}
              </g>
            ))}
        </svg>
        {active !== null && (
          <div
            aria-hidden
            className="pointer-events-none absolute top-1 z-10 w-max max-w-56 rounded-md border border-line bg-surface px-3 py-2 text-xs shadow-float"
            style={x(active) > width / 2 ? { right: width - x(active) + 12 } : { left: x(active) + 12 }}
          >
            <p className="mb-1 text-ink-muted">{labels[active]}</p>
            {series.map((s) => {
              const p = s.points[active];
              return (
                <div key={s.id} className="mt-1 flex items-start gap-2">
                  <span className="mt-2 h-0.5 w-3 shrink-0 rounded" style={{ background: s.color }} />
                  <div>
                    <strong className="font-semibold text-ink">{p.value === null ? "No data" : format(p.value)}</strong>{" "}
                    <span className="text-ink-soft">{s.label}</span>
                    {(p.detail || p.missingReason) && (
                      <span className="block text-ink-muted">{p.value === null ? p.missingReason : p.detail}</span>
                    )}
                  </div>
                </div>
              );
            })}
          </div>
        )}
      </div>
      <p id={`${id}-help`} className="sr-only">
        Use the left and right arrow keys to read each point, or choose Show table.
      </p>
      <p className="sr-only" aria-live="polite">
        {active !== null &&
          `${labels[active]}. ${series
            .map((s) => {
              const p = s.points[active];
              return `${s.label}: ${p.value === null ? `no data. ${p.missingReason}` : format(p.value)}`;
            })
            .join(". ")}`}
      </p>
    </div>
  );
}
