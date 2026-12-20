"use client";

import { ArrowRight, CircleAlert, Info, Unplug } from "lucide-react";
import Link from "next/link";
import { EvidenceChip, StatusBadge } from "@/components/evidence/badges";
import { NavIcon } from "@/components/shell/nav-icon";
import { useConsole } from "@/components/shell/console-provider";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { Drawer } from "@/components/ui/overlay";
import { rateHref } from "@/lib/answers";
import { showEvidence } from "@/lib/evidence";
import { formatDateTime, formatFigure } from "@/lib/format";
import { cn } from "@/lib/utils";
import { WORKSPACES } from "@/lib/workspaces";
import type { CorePanel } from "../schema";
import { CoreChart } from "./core-chart";

/** One core capability on the Overview: a figure, a chart, a finding and their limits. */
export function Panel({ panel }: { panel: CorePanel }) {
  const workspace = WORKSPACES[panel.id];
  const { finding } = panel;
  return (
    <Card aria-labelledby={`panel-${panel.id}`} className="flex flex-col">
      <div className="flex flex-1 flex-col px-5 pt-4 pb-5">
        <div className="flex items-center gap-2.5">
          <span className="flex size-7 shrink-0 items-center justify-center rounded-md bg-navy text-white">
            <NavIcon name={workspace.icon} className="size-4" />
          </span>
          <h2 id={`panel-${panel.id}`} className="min-w-0 flex-1 text-[0.9375rem] font-semibold">{workspace.short}</h2>
          <Link
            href={workspace.href}
            aria-label={`Open ${workspace.name}`}
            className="-me-2 inline-flex h-8 items-center gap-1 rounded-md px-2 text-[0.8125rem] font-medium text-cobalt-deep hover:bg-cobalt-wash"
          >
            Open <ArrowRight className="size-3.5 rtl:rotate-180" aria-hidden />
          </Link>
        </div>
        <p className="mt-1 text-[0.8125rem] text-ink-muted">{workspace.question}</p>
        <FigureBlock panel={panel} />
        {panel.chart && (
          <div className="mt-4">
            <CoreChart chart={panel.chart} />
          </div>
        )}
        {finding && (
          <button
            type="button"
            aria-haspopup="dialog"
            onClick={() => showEvidence(finding.evidenceId)}
            className="group mt-auto flex gap-2.5 pt-5 text-start"
          >
            <CircleAlert className="mt-0.5 size-4 shrink-0 text-amber" aria-hidden />
            <span className="min-w-0">
              <span className="block font-medium group-hover:underline">{finding.title}</span>
              <span className="block text-xs text-ink-muted">{finding.detail}. <span className="font-medium text-cobalt-deep">View evidence</span></span>
            </span>
          </button>
        )}
      </div>
      <div className="rounded-b-card border-t border-line bg-sunken/60 px-5 py-3.5">
        <SourceFacts panel={panel} className="grid-cols-2" />
        <p className="mt-3 flex gap-2 text-xs text-ink-soft">
          <Unplug className="mt-0.5 size-3.5 shrink-0 text-ink-muted" aria-hidden />
          <span>Real data not connected. Needs {workspace.needsShort}.</span>
        </p>
      </div>
    </Card>
  );
}

/** The main figure, or the reason there is none. Never a zero in its place. */
export function FigureBlock({ panel }: { panel: CorePanel }) {
  const { figure } = panel;
  return (
    <div className="mt-3">
      <div className="flex items-center justify-between gap-2">
        <p className="text-[0.8125rem] font-medium">{panel.label}</p>
        <FigureProof panel={panel} />
      </div>
      {figure.status === "MEASURED" ? (
        <p className="flex flex-wrap items-baseline gap-x-2.5">
          <span className="text-4xl leading-11 font-semibold tracking-tight">{formatFigure(figure.value, figure.format)}</span>
          {panel.id === "ai-search" && panel.evidenceClass ? (
            <Link
              href={rateHref(panel.evidenceClass, "named")}
              className="text-[0.8125rem] font-medium text-cobalt-deep underline-offset-4 hover:underline"
            >
              {figure.context}
            </Link>
          ) : (
            <span className="text-[0.8125rem] text-ink-soft">{figure.context}</span>
          )}
        </p>
      ) : (
        <div className="mt-1.5 space-y-2">
          <StatusBadge status={figure.reason} />
          <p className="text-ink-soft">{figure.explanation}</p>
        </div>
      )}
    </div>
  );
}

/** Where a figure comes from and how far it reaches. */
export function SourceFacts({ panel, className }: { panel: CorePanel; className?: string }) {
  const { scope } = useConsole();
  const rows = [
    ["Source", panel.source],
    ["Period", panel.period],
    ["Coverage", panel.coverage],
    ["Updated", panel.updatedAt ? formatDateTime(panel.updatedAt) : "Never"],
  ];
  return (
    <div>
      <dl className={cn("grid gap-x-5 gap-y-2.5 text-xs", className)}>
        {rows.map(([term, value]) => (
          <div key={term} className="min-w-0">
            <dt className="text-ink-muted">{term}</dt>
            <dd className="font-medium">{value}</dd>
          </div>
        ))}
      </dl>
      {scope.surface !== "all" && panel.ignoredFilters.includes("Engine") && (
        <p className="mt-2.5 text-xs text-ink-soft">The Engine filter does not apply here.</p>
      )}
    </div>
  );
}

function FigureProof({ panel }: { panel: CorePanel }) {
  const workspace = WORKSPACES[panel.id];
  const { figure } = panel;
  const rows: [string, string][] = [
    ["Definition status", panel.definitionStatus],
    ["Source", panel.source],
    ["Period", panel.period],
    ["Coverage", panel.coverage],
    ["Updated", panel.updatedAt ? formatDateTime(panel.updatedAt) : "Never"],
    ["Filters that do not apply", panel.ignoredFilters.join(", ") || "None"],
    ["Release stage", workspace.gateProposed ? `${workspace.gate}, proposed` : workspace.gate],
  ];
  return (
    <Drawer
      title={panel.label}
      description={panel.definition}
      trigger={
        <Button size="sm" variant="ghost" className="-me-2.5 text-ink-muted" aria-label={`About this figure: ${panel.label}`}>
          <Info aria-hidden /> About
        </Button>
      }
    >
      <div className="space-y-6">
        <div>
          <p className="text-3xl font-semibold tracking-tight">
            {figure.status === "MEASURED" ? formatFigure(figure.value, figure.format) : "No value shown"}
          </p>
          <p className="mt-1 text-ink-soft">{figure.status === "MEASURED" ? figure.context : figure.explanation}</p>
          <div className="mt-3 flex flex-wrap gap-2">
            <Badge tone="modeled">Synthetic example</Badge>
            {panel.evidenceClass && <EvidenceChip evidenceClass={panel.evidenceClass} />}
          </div>
        </div>
        <dl className="divide-y divide-line border-y border-line">
          {rows.map(([term, value]) => (
            <div key={term} className="flex justify-between gap-6 py-2.5">
              <dt className="text-ink-muted">{term}</dt>
              <dd className="text-end font-medium">{value}</dd>
            </div>
          ))}
        </dl>
        <section>
          <h3 className="font-semibold">Real data</h3>
          <p className="mt-1 text-ink-soft">Not connected. It needs: {workspace.needs}.</p>
        </section>
      </div>
    </Drawer>
  );
}
