"use client";

import { Boxes, LoaderCircle, Square } from "lucide-react";
import { useState } from "react";
import { Button } from "@/components/ui/button";
import { ActionResult } from "@/features/website/ui";
import { formatCount, formatDateTime, formatNumber } from "@/lib/format";
import type { ClusterRunSummary, Run, SearchSettings } from "@/lib/search";
import { waitingText } from "@/lib/waiting";
import { useProjectPath, useProjectQuery, useSearchAction, useSearchQuery } from "./hooks";
import { Details, Notice } from "./ui";

/** The times the project's keywords were grouped, re-read while they are being grouped. */
export const useGroupingRuns = () => useProjectQuery<{ items: Run[]; active: Run | null }>("/clustering/runs", (d) => d.active !== null);

/**
 * Groups the project's keywords, and with them its topics: at once for most projects, in the background
 * for large ones. How strict it is waits under "Options", as the usual setting suits most projects.
 */
export function GroupKeywords({ active, label = "Group my keywords" }: { active: Run | null; label?: string }) {
  const path = useProjectPath();
  const config = useSearchQuery<SearchSettings>("/settings").data?.clustering;
  const start = useSearchAction<Run>();
  const [chosen, setChosen] = useState<number | null>(null);
  const strictness = chosen ?? config?.defaultThreshold;
  const run = start.data;
  const summary = run?.status === "completed" ? (run.summary as unknown as ClusterRunSummary) : null;
  return (
    <div className="space-y-3 text-start">
      <Button variant="primary" disabled={start.isPending || active !== null} onClick={() => start.mutate({ path: path("/clustering/runs"), body: chosen === null ? {} : { threshold: chosen } })}>
        <Boxes aria-hidden /> {start.isPending ? "Grouping…" : active ? "Grouping in the background…" : label}
      </Button>
      {config && strictness !== undefined && (
        <Details summary="Options">
          <label className="block w-full max-w-sm">
            <span className="block font-medium text-ink">How alike keywords must be to share a group</span>
            <input
              type="range"
              min={config.thresholdRange[0]}
              max={config.thresholdRange[1]}
              step={0.05}
              value={strictness}
              aria-valuetext={`${strictness.toFixed(2)}, from ${config.thresholdRange[0]} for bigger groups to ${config.thresholdRange[1]} for smaller ones`}
              onChange={(event) => setChosen(Number(event.target.value))}
              className="mt-2 w-full accent-cobalt"
            />
            <span aria-hidden className="flex justify-between gap-3 text-xs text-ink-muted">
              <span>A little: bigger groups</span>
              <span className="tabular-nums">{strictness.toFixed(2)}</span>
              <span>A lot: smaller groups</span>
            </span>
          </label>
        </Details>
      )}
      <ActionResult
        error={start.error ?? (run?.status === "failed" ? new Error(run.error ?? "Grouping the keywords failed.") : null)}
        success={summary && `Done: ${formatNumber(summary.clustered)} of ${formatCount(summary.keywords, "keywords")} are in ${formatCount(summary.clusters, "groups")}.`}
      />
    </div>
  );
}

/** While keywords are grouped in the background, or after the last try failed. */
export function GroupingState({ items, active }: { items: Run[]; active: Run | null }) {
  const stop = useSearchAction();
  if (active) {
    return (
      <div className="space-y-2">
        <Notice className="flex flex-wrap items-start justify-between gap-x-4 gap-y-2 bg-cobalt-wash text-cobalt-deep">
          <span role="status" className="flex min-w-0 flex-1 basis-72 items-start gap-2.5">
            <LoaderCircle className="mt-0.5 size-4 shrink-0 animate-spin motion-reduce:animate-none" aria-hidden />
            <span>
              {active.status === "queued" ? "Waiting to group" : "Grouping"} {formatCount(Number(active.params.keywords ?? 0), "keywords")} in the background, since {formatDateTime(active.createdAt)}. This
              page updates by itself. {waitingText("search", active)}
            </span>
          </span>
          <Button size="sm" variant="ghost" disabled={stop.isPending} onClick={() => stop.mutate({ path: `/runs/${active.id}/cancel` })}>
            <Square aria-hidden /> Stop
          </Button>
        </Notice>
        <ActionResult error={stop.error} />
      </div>
    );
  }
  if (items[0]?.status !== "failed") return null;
  return <Notice tone="caution">The last grouping, on {formatDateTime(items[0].createdAt)}, did not finish: {items[0].error ?? "no reason was recorded."}</Notice>;
}
