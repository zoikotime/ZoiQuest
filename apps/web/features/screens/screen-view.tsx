"use client";

import { Lock, ShieldCheck } from "lucide-react";
import { GateBadge } from "@/components/evidence/gate";
import { EmptyState, ErrorState, StatusSkeleton, UnavailableState } from "@/components/evidence/states";
import { useConsole } from "@/components/shell/console-provider";
import { PageHeader } from "@/components/shell/page-header";
import { Button } from "@/components/ui/button";
import { Card, CardHeader } from "@/components/ui/card";
import { isBeyondTarget } from "@/lib/release";
import { ScreenTable } from "./screen-table";
import { ScreenVisual } from "./screen-visual";
import type { ScreenSpec } from "./types";

/** Shows a specified screen's real structure before its feature is built. */
export function ScreenView({ screen, parent, reference }: { screen: ScreenSpec; parent?: boolean; reference?: string }) {
  const { preview, setPreview } = useConsole();
  return (
    <>
      <PageHeader
        title={screen.title}
        description={reference ? `${screen.description} Showing ${reference}.` : screen.description}
        status={<GateBadge gate={screen.gate} />}
        parent={parent}
      />
      {preview === "loading" ? (
        <StatusSkeleton label={`Loading ${screen.title}`} />
      ) : preview === "empty" ? (
        <EmptyState title="Nothing here yet" reason="There are no records in this scope. This is not the same as a zero result." />
      ) : preview === "unavailable" ? (
        <UnavailableState status="RIGHTS_BLOCKED" title="This page cannot be shown" reason="The required source rights are not in place for this scope." />
      ) : preview === "error" ? (
        <ErrorState message="The service did not respond." requestId="req_syn_error_504" onRetry={() => setPreview("default")} />
      ) : (
        <ScreenContent screen={screen} />
      )}
    </>
  );
}

function ScreenContent({ screen }: { screen: ScreenSpec }) {
  const gated = isBeyondTarget(screen.gate);
  return (
    <div className="space-y-5">
      <div className="flex gap-3 rounded-card border border-line-strong bg-sunken px-4 py-3">
        <Lock className="mt-0.5 size-4 shrink-0 text-ink-muted" aria-hidden />
        <p className="max-w-[110ch] text-ink-soft">
          <strong className="font-semibold text-ink">{gated ? "Not yet available." : "In development."}</strong>{" "}
          {gated ? `This area is planned for release stage ${screen.gate}. ` : "This page is not connected to a service. "}
          It shows a fixed example that does not change with the scope above, and its actions are turned off.
        </p>
      </div>

      <dl className="grid gap-4 sm:grid-cols-2 xl:grid-cols-4">
        {screen.kpis.map((kpi) => (
          <div key={kpi.label} className="min-w-0 rounded-card border border-line bg-surface p-5 shadow-card">
            <dt className="text-[0.8125rem] font-medium text-ink-muted">{kpi.label}</dt>
            <dd className="mt-1.5 text-2xl leading-8 font-semibold tracking-tight">{kpi.value}</dd>
            <dd className="mt-1.5 text-xs text-ink-muted">{kpi.note}</dd>
          </div>
        ))}
      </dl>

      <div className="grid items-start gap-5 xl:grid-cols-3">
        <div className="min-w-0 space-y-5 xl:col-span-2">
          {screen.visual && (
            <Card>
              <CardHeader title={screen.visual.title} />
              <div className="px-5 pb-5">
                <ScreenVisual visual={screen.visual} />
                <p className="mt-4 text-xs text-ink-muted">{screen.visual.note}</p>
              </div>
            </Card>
          )}
          <ScreenTable table={screen.table} />
        </div>
        <Card>
          <CardHeader title={screen.rail.title} />
          <dl className="divide-y divide-line border-t border-line">
            {screen.rail.items.map(([term, text]) => (
              <div key={term} className="px-5 py-3">
                <dt className="font-medium">{term}</dt>
                <dd className="text-[0.8125rem] text-ink-soft">{text}</dd>
              </div>
            ))}
          </dl>
          <div className="border-t border-line p-5">
            <div className="flex flex-wrap gap-2">
              {screen.actions.map((action, i) => (
                <Button key={action} size="sm" variant={i ? "secondary" : "primary"} disabled>
                  {action}
                </Button>
              ))}
            </div>
            <p className="mt-2.5 text-xs text-ink-muted">Actions are turned off. Nothing on this page is live.</p>
          </div>
        </Card>
      </div>

      <p className="flex gap-2.5 text-ink-soft">
        <ShieldCheck className="mt-0.5 size-4 shrink-0 text-teal" aria-hidden />
        {screen.rule}
      </p>
    </div>
  );
}
