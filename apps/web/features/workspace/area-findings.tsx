import { Recommendations } from "@/features/overview/components/recommendations";
import { Insights } from "@/features/overview/components/sections";
import type { OverviewReady } from "@/features/overview/schema";
import type { WorkspaceId } from "@/lib/workspaces";

/** What one workspace should act on: its recommendations and shared findings. */
export function AreaFindings({ id, data }: { id: WorkspaceId; data: OverviewReady }) {
  const content = id === "content-optimization";
  const insights = data.insights.filter((i) => i.evidence.some((e) => e.area === id));
  return (
    <>
      <Recommendations
        title={content ? "All recommendations" : "Recommendations from this area"}
        items={content ? data.recommendations : data.recommendations.filter((r) => r.area === id)}
        rankingRule={data.rankingRule}
      />
      {insights.length > 0 && <Insights insights={insights} />}
    </>
  );
}
