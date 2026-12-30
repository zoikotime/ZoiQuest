"use client";

import { ChevronRight } from "lucide-react";
import { useRouter } from "next/navigation";
import { Badge } from "@/components/ui/badge";
import { Card, CardHeader } from "@/components/ui/card";
import { CursorPager, EvidenceList } from "@/features/website/ui";
import { formatDateTime, formatNumber } from "@/lib/format";
import { HISTORY_AREA, RUN_KIND, activityText, runText, type Activity, type HistoryOverview, type Run } from "@/lib/search";
import type { Tone } from "@/lib/status";
import { cn } from "@/lib/utils";
import { query } from "@/lib/website";
import { FileComparison } from "./comparison-panel";
import { DataRows, type DataColumn } from "./data-table";
import { SearchFrame } from "./frame";
import { useAddress, usePages, useProject, useProjectQuery, useSteady } from "./hooks";
import { ImportList } from "./import-list";
import { Choice, EmptyNote, RunBadge, SearchView, ViewTabs } from "./ui";

type View = "changes" | "imports" | "tasks" | "compare";
const VIEWS: View[] = ["changes", "imports", "tasks", "compare"];
const OUTCOME: Record<string, { label: string; tone: Tone }> = { refused: { label: "Refused", tone: "caution" }, failed: { label: "Failed", tone: "critical" } };

/** What was done in the project, the files it was sent, what ZoiQuest worked out, and two files side by side. */
export function HistoryView() {
  const { project } = useProject();
  const router = useRouter();
  const address = useAddress();
  const overview = useProjectQuery<HistoryOverview>("/history/overview");
  const view = VIEWS.find((v) => v === address.get("view")) ?? "changes";
  return (
    <SearchFrame title="History" description="What was done in this project, by whom and when. An entry stays when the thing it is about is changed or deleted.">
      <SearchView query={overview} label="the history">
        {(data) => (
          <>
            <ViewTabs
              label="Parts of the history"
              value={view}
              onChange={(next) => address.set({ view: next === "changes" ? null : next, area: null })}
              options={[
                { value: "changes", label: "Changes" },
                { value: "imports", label: "Imports", count: data.imports.length },
                { value: "tasks", label: "Tasks" },
                { value: "compare", label: "Compare two files" },
              ]}
            />
            {view === "changes" && <Changes key={project?.id} areas={data.areas} />}
            {view === "imports" && <ImportList imports={data.imports} onOpen={(id) => router.push(`/search/import?import=${id}`)} />}
            {view === "tasks" && <Tasks runs={data.runs} keeps={data.keepsRuns.clustering} />}
            {view === "compare" && <FileComparison key={project?.id} imports={data.imports} />}
          </>
        )}
      </SearchView>
    </SearchFrame>
  );
}

// Changes ------------------------------------------------------------------------------------------

function Changes({ areas }: { areas: Record<string, number> }) {
  const address = useAddress();
  const chosen = address.get("area") ?? "";
  const area = chosen in areas ? chosen : "";
  const pages = usePages(area);
  const events = useSteady(useProjectQuery<{ items: Activity[]; nextCursor: string | null }>(`/history${query({ area, cursor: pages.cursor, limit: 50 })}`));
  const total = Object.values(areas).reduce((sum, count) => sum + count, 0);
  return (
    <Card>
      <CardHeader title="Changes" description="The latest first. Open one to see everything that was recorded with it.">
        <Choice
          aria-label="Kind of change"
          value={area}
          onChange={(next) => address.set({ area: next })}
          empty={`Every kind (${formatNumber(total)})`}
          options={Object.entries(areas).flatMap(([value, count]) => (count > 0 ? [{ value, label: `${HISTORY_AREA[value] ?? value} (${formatNumber(count)})` }] : []))}
          className="h-8 w-auto text-[0.8125rem]"
        />
      </CardHeader>
      <SearchView query={events} part label="the changes">
        {(data) =>
          data.items.length === 0 ? (
            <EmptyNote title="Nothing has changed yet">What you and your colleagues do in this project is listed here.</EmptyNote>
          ) : (
            <div aria-busy={events.stale} className={cn("transition-opacity", events.stale && "opacity-60")}>
              <ul className="divide-y divide-line border-t border-line text-[0.8125rem]">
                {data.items.map((event) => (
                  <Change key={event.id ?? `${event.at}-${event.action}`} event={event} />
                ))}
              </ul>
              <CursorPager label="Changes" page={pages.page} nextCursor={data.nextCursor} onNext={pages.next} onPrevious={pages.previous} total={null} shown={data.items.length} />
            </div>
          )
        }
      </SearchView>
    </Card>
  );
}

function Change({ event }: { event: Activity }) {
  const recorded = Object.fromEntries(Object.entries(event.detail ?? {}).filter(([key]) => key !== "projectId"));
  const more = Object.keys(recorded).length > 0;
  const outcome = event.outcome ? OUTCOME[event.outcome] : undefined;
  const line = (
    <>
      <ChevronRight className={cn("mt-0.5 size-4 shrink-0 text-ink-muted transition-transform group-open:rotate-90 rtl:rotate-180", !more && "invisible")} aria-hidden />
      <span className="flex min-w-0 flex-1 flex-wrap justify-between gap-x-6 gap-y-0.5">
        <span className="min-w-0 wrap-anywhere text-ink">
          {activityText(event)} {outcome && <Badge tone={outcome.tone} className="ms-1">{outcome.label}</Badge>}
        </span>
        <span className="text-ink-muted">
          {event.by ?? "ZoiQuest"}, {formatDateTime(event.at)}
        </span>
      </span>
    </>
  );
  const row = "flex items-start gap-2 px-5 py-2.5";
  if (!more) return <li className={row}>{line}</li>;
  return (
    <li>
      <details className="group">
        <summary className={cn(row, "cursor-pointer list-none hover:bg-sunken/60 [&::-webkit-details-marker]:hidden")}>{line}</summary>
        <div className="ps-11 pe-5 pb-4">
          <EvidenceList evidence={recorded} nested />
        </div>
      </details>
    </li>
  );
}

// Tasks --------------------------------------------------------------------------------------------

const TASKS: DataColumn<Run>[] = [
  { key: "kind", label: "Task", value: (run) => RUN_KIND[run.kind] ?? run.kind },
  {
    key: "result",
    label: "Result",
    value: runText,
    render: (run) => (
      <>
        {runText(run)}
        {run.error && <span className="block max-w-md text-xs wrap-anywhere text-rose-deep">{run.error}</span>}
      </>
    ),
  },
  { key: "status", label: "Status", value: (run) => run.status, render: (run) => <RunBadge status={run.status} /> },
  { key: "algorithm", label: "Method", from: "lg", missing: "Not recorded", help: "The rules or the calculation used, with their version, so a result can be traced back to how it was made.", value: (run) => run.algorithm },
  {
    key: "createdAt",
    label: "When",
    from: "sm",
    value: (run) => run.createdAt,
    render: (run) => (
      <>
        {formatDateTime(run.createdAt)}
        <span className="block text-xs text-ink-muted">{run.requestedBy ?? "ZoiQuest"}</span>
      </>
    ),
  },
];

function Tasks({ runs, keeps }: { runs: Run[]; keeps: number | undefined }) {
  return (
    <Card>
      <CardHeader
        title="Tasks"
        description={`The latest work ZoiQuest did for this project: finding keyword ideas and opportunities, classifying and grouping your keywords, and importing large files.${keeps ? ` The last ${formatNumber(keeps)} groupings are kept with their groups.` : ""}`}
      />
      {runs.length === 0 ? <EmptyNote title="No task has run yet" /> : <DataRows title="Tasks" columns={TASKS} rows={runs} rowKey={(run) => run.id} />}
    </Card>
  );
}
