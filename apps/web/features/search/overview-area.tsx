"use client";

import Link from "next/link";
import { EmptyState, StatusSkeleton } from "@/components/evidence/states";
import { PageArea } from "@/components/shell/page-header";
import { Button } from "@/components/ui/button";
import { Card, CardHeader } from "@/components/ui/card";
import { TextLink } from "@/features/website/ui";
import { summaryLine, type Overview, type PerformanceSummary } from "@/lib/search";
import { ProjectMenu } from "./frame";
import { useProject, useProjectQuery } from "./hooks";
import { Figures, NextSteps } from "./overview-view";
import { QueryError, SearchView } from "./ui";

const LOADING = "Loading your search figures";

/** The research project in use on the Overview: its figures, what to do next and the way to the rest. */
export function SearchArea() {
  const { projects } = useProject();
  return (
    <PageArea title="Search Intelligence" actions={<ProjectMenu />}>
      {projects.error ? (
        <QueryError error={projects.error} onRetry={() => void projects.refetch()} />
      ) : !projects.data ? (
        <StatusSkeleton narrow label={LOADING} />
      ) : projects.data.items.length === 0 ? (
        <EmptyState
          title="No search project yet"
          reason="A project holds the keywords and search figures of one website. It shows how people find you in search, and what to do next."
          actions={
            <Button asChild variant="primary">
              <Link href="/search">Start a project</Link>
            </Button>
          }
        />
      ) : (
        <Research />
      )}
    </PageArea>
  );
}

function Research() {
  const research = useProjectQuery<Overview>("/overview");
  const performance = useProjectQuery<PerformanceSummary>("/overview/performance");
  if (research.error) return <QueryError error={research.error} onRetry={() => void research.refetch()} />;
  if (!research.data || (performance.isPending && !performance.error)) return <StatusSkeleton narrow label={LOADING} />;
  const { data } = research;
  const measured = !performance.error && performance.data?.available ? performance.data : null;
  return (
    <>
      {(measured || data.keywords.total > 0) && (
        <div className="space-y-2">
          <Figures brief data={data} measured={measured} />
          {measured && <p className="text-xs text-ink-muted">{summaryLine(measured)}</p>}
        </div>
      )}
      {performance.error && (
        <Card>
          <CardHeader title="Clicks and rankings" />
          <SearchView part query={performance} label="your clicks and rankings">{() => null}</SearchView>
        </Card>
      )}
      <NextSteps steps={data.nextSteps} />
      <p className="text-[0.8125rem]">
        <TextLink href="/search">Open Search overview</TextLink>
      </p>
    </>
  );
}
