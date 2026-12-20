"use client";

import { ChartCard } from "@/components/charts/chart-card";
import { QueryView } from "@/components/shell/query-view";
import { useScopedQuery } from "@/components/shell/use-scoped-query";
import { Card } from "@/components/ui/card";
import { fetchAiSearch } from "@/features/ai-search/service";
import { FirstParty } from "@/features/ai-search/components/first-party";
import { CoreChart, chartTable } from "@/features/overview/components/core-chart";
import { FigureBlock, SourceFacts } from "@/features/overview/components/panel";
import { Recommendations } from "@/features/overview/components/recommendations";
import { Insights, RecentActivity, SourceHealth } from "@/features/overview/components/sections";
import type { OverviewReady } from "@/features/overview/schema";
import { fetchOverview } from "@/features/overview/service";
import type { WorkspaceId } from "@/lib/workspaces";
import { WorkspaceFrame } from "./workspace-frame";

/** The entry page of a core workspace. It uses the same data as its Overview panel. */
export function WorkspaceView({ id }: { id: Exclude<WorkspaceId, "ai-search"> }) {
  const query = useScopedQuery("core", fetchOverview);
  return (
    <WorkspaceFrame id={id}>
      <QueryView query={query} label="Loading the workspace">
        {(data) => <Content id={id} data={data} />}
      </QueryView>
    </WorkspaceFrame>
  );
}

function Content({ id, data }: { id: WorkspaceId; data: OverviewReady }) {
  const panel = data.panels.find((p) => p.id === id)!;
  const content = id === "content-optimization";
  const insights = data.insights.filter((i) => i.evidence.some((e) => e.area === id));
  const recommendations = content ? data.recommendations : data.recommendations.filter((r) => r.area === id);
  const activity = data.activity.filter((a) => a.area === id);
  const sources = data.sources.filter((s) => s.feeds.includes(id));
  const measured = panel.figure.status === "MEASURED";
  return (
    <div className="space-y-5">
      <div className="grid gap-5 xl:grid-cols-3">
        <Card className="flex flex-col px-5 pt-2 pb-5">
          <FigureBlock panel={panel} />
          <p className="mt-2 text-[0.8125rem] text-ink-soft">{panel.definition}</p>
          <div className="mt-auto pt-5">
            <SourceFacts panel={panel} className="grid-cols-2 border-t border-line pt-4" />
          </div>
        </Card>
        {panel.chart ? (
          <ChartCard className="xl:col-span-2" title={panel.chart.title} table={chartTable(panel.chart)}>
            <CoreChart chart={panel.chart} height={220} />
          </ChartCard>
        ) : (
          <Card className="flex items-center justify-center px-6 py-14 text-center text-ink-soft xl:col-span-2">
            There is nothing to chart in this scope.
          </Card>
        )}
      </div>
      {measured && (
        <Recommendations
          title={content ? "All recommendations" : "Recommendations from this area"}
          items={recommendations}
          rankingRule={data.rankingRule}
        />
      )}
      {insights.length > 0 && <Insights insights={insights} />}
      {id === "website" && measured && <AgentSignals />}
      {!content && (
        <div className="grid items-start gap-5 xl:grid-cols-[2fr_3fr]">
          <RecentActivity items={activity} />
          <SourceHealth sources={sources} />
        </div>
      )}
    </div>
  );
}

/** AI agent requests and AI referrals on the customer's own site. */
function AgentSignals() {
  const query = useScopedQuery("ai-search", fetchAiSearch);
  return (
    <QueryView query={query} label="Loading agent requests">
      {(data) => <FirstParty data={data} />}
    </QueryView>
  );
}
