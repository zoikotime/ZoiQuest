"use client";

import { ArrowRight } from "lucide-react";
import Link from "next/link";
import { SourceTable } from "@/components/data/source-table";
import { PageHeader } from "@/components/shell/page-header";
import { QueryView } from "@/components/shell/query-view";
import { useScopedQuery } from "@/components/shell/use-scoped-query";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { formatDateTime } from "@/lib/format";
import { Panel } from "./components/panel";
import { Recommendations } from "./components/recommendations";
import { Insights, RecentActivity } from "./components/sections";
import { fetchOverview } from "./service";

/** The core overview: one panel for each capability, then what connects them. */
export function OverviewView() {
  const query = useScopedQuery("core", fetchOverview);
  const ready = query.data?.kind === "ready" ? query.data : null;
  return (
    <>
      <PageHeader
        title="Overview"
        description="The state of all six intelligence areas, what connects them and what to do first."
        status={
          ready && (
            <>
              <Badge tone="modeled">Synthetic example</Badge>
              <span className="text-[0.8125rem] text-ink-muted">Data as of {formatDateTime(ready.meta.asOf)}</span>
            </>
          )
        }
      />
      <QueryView query={query} label="Loading the overview">
        {(data) => (
          <div className="space-y-6">
            <div className="grid gap-5 md:grid-cols-2 xl:grid-cols-3">
              {data.panels.map((panel) => (
                <Panel key={panel.id} panel={panel} />
              ))}
            </div>
            <Insights insights={data.insights} />
            <Recommendations title="Priority recommendations" items={data.recommendations.slice(0, 5)} rankingRule={data.rankingRule}>
              <Button size="sm" asChild>
                <Link href="/content-optimization">
                  {data.recommendations.length ? `View all ${data.recommendations.length}` : "Open Content Optimization"}
                  <ArrowRight className="rtl:rotate-180" aria-hidden />
                </Link>
              </Button>
            </Recommendations>
            <div className="grid items-start gap-5 xl:grid-cols-[2fr_3fr]">
              <RecentActivity items={data.activity} />
              <SourceTable sources={data.sources} />
            </div>
          </div>
        )}
      </QueryView>
    </>
  );
}
