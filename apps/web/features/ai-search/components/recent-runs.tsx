import Link from "next/link";
import { StatusBadge } from "@/components/evidence/badges";
import { Button } from "@/components/ui/button";
import { Card, CardHeader } from "@/components/ui/card";
import { formatDateTime, formatNumber } from "@/lib/format";
import { CAPTURE_TO_UI } from "@/lib/status";
import type { Run } from "../schema";

export function RecentRuns({ runs }: { runs: Run[] }) {
  return (
    <Card className="flex flex-col">
      <CardHeader title="Recent observation runs">
        <Button size="sm" asChild>
          <Link href="/observations">All runs</Link>
        </Button>
      </CardHeader>
      <ol className="flex-1 divide-y divide-line border-t border-line">
        {runs.slice(0, 4).map((run) => (
          <li key={run.id} className="px-5 py-3">
            <div className="flex flex-wrap items-center justify-between gap-x-3 gap-y-1">
              <span className="font-medium">
                {run.surface} <span className="font-mono text-xs font-normal text-ink-muted">{run.evidenceClass}</span>
              </span>
              <StatusBadge status={CAPTURE_TO_UI[run.status]} />
            </div>
            <p className="mt-0.5 text-[0.8125rem] text-ink-soft">
              {run.valid ? `${formatNumber(run.valid)} of ${formatNumber(run.planned)} valid. ` : ""}
              {run.note}.
            </p>
            <time dateTime={run.finishedAt} className="text-xs text-ink-muted">{formatDateTime(run.finishedAt)}</time>
          </li>
        ))}
      </ol>
    </Card>
  );
}
