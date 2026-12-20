"use client";

import { ArrowRight } from "lucide-react";
import Link from "next/link";
import { QueryView } from "@/components/shell/query-view";
import { useScopedQuery } from "@/components/shell/use-scoped-query";
import { Button } from "@/components/ui/button";
import { Drawer } from "@/components/ui/overlay";
import { CompareCard } from "@/features/comparison/compare-card";
import { EvidenceTable } from "@/features/evidence/evidence-table";
import { fetchOverview } from "@/features/overview/service";
import { AreaFindings } from "@/features/workspace/area-findings";
import { WorkspaceFrame } from "@/features/workspace/workspace-frame";
import { KpiRow } from "./components/kpi-row";
import { Provenance } from "./components/provenance";
import { RecentRuns } from "./components/recent-runs";
import { RiskRail } from "./components/risk-rail";
import { Segments } from "./components/segments";
import { Visibility } from "./components/visibility";
import { fetchAiSearch } from "./service";

/** AI Search overview: coverage, visibility, runs and their evidence. */
export function AiSearchView() {
  const query = useScopedQuery("ai-search", fetchAiSearch);
  return (
    <WorkspaceFrame
      id="ai-search"
      actions={
        <>
          <ReportRequest />
          <Button variant="primary" asChild>
            <Link href="/ai-search/engines">
              Compare engines <ArrowRight className="rtl:rotate-180" aria-hidden />
            </Link>
          </Button>
        </>
      }
    >
      <QueryView query={query} label="Loading AI Search">
        {(data) => (
          <div className="space-y-8">
            <div className="space-y-5">
              <KpiRow data={data} />
              <div className="grid gap-5 xl:grid-cols-3">
                <Segments segments={data.segments} />
                <RiskRail items={data.rail} />
              </div>
            </div>
            <Visibility data={data} />
            <div className="space-y-5">
              <CompareCard area="ai-search" />
              <Findings />
              <EvidenceTable area="ai-search" />
            </div>
            <div className="grid items-start gap-5 xl:grid-cols-3">
              <RecentRuns runs={data.runs} />
              <div className="xl:col-span-2">
                <Provenance data={data} />
              </div>
            </div>
          </div>
        )}
      </QueryView>
    </WorkspaceFrame>
  );
}

function Findings() {
  const query = useScopedQuery("core", fetchOverview);
  return (
    <QueryView query={query} label="Loading findings">
      {(data) => (
        <div className="space-y-5">
          <AreaFindings id="ai-search" data={data} />
        </div>
      )}
    </QueryView>
  );
}

function ReportRequest() {
  return (
    <Drawer
      trigger={<Button>Request baseline report</Button>}
      title="Request baseline report"
      description="Reports are not yet available."
    >
      <div className="space-y-4 text-ink-soft">
        <p>A baseline report will be sent only after these checks:</p>
        <ul className="list-disc space-y-1.5 ps-5">
          <li>The rights for every source allow export.</li>
          <li>Withheld scores and missing markets are listed in the report.</li>
          <li>A person has reviewed and approved it.</li>
        </ul>
        <Button variant="primary" disabled>Send request</Button>
      </div>
    </Drawer>
  );
}
