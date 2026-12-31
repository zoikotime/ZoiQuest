"use client";

import { useState, type ReactNode } from "react";
import { Button } from "@/components/ui/button";
import { Card, CardHeader } from "@/components/ui/card";
import { TextLink } from "@/features/website/ui";
import { formatCount, formatDateTime, formatNumber } from "@/lib/format";
import { inBackground, type ImportRun } from "@/lib/search";
import { EmptyNote, ImportBadge } from "./ui";

const SHOWN = 5;

/** Every file sent to the project, with what came of it. */
export function ImportList({ imports, current, onOpen, few }: { imports: ImportRun[]; current?: string | null; onOpen: (id: string) => void; /** Only the latest few until asked for more. */ few?: boolean }) {
  const [all, setAll] = useState(!few);
  const comparable = few && imports.filter((item) => item.status === "committed").length > 1;
  return (
    <Card>
      <CardHeader title="Your imports" description="Every file sent to this project, the latest first. A refused or expired file keeps its line here; what was in it is not kept." />
      {imports.length === 0 ? (
        <EmptyNote title="No files yet">Files you import are listed here, with what was saved and what was left out.</EmptyNote>
      ) : (
        <ul className="divide-y divide-line border-t border-line">
          {(all ? imports : imports.slice(0, SHOWN)).map((item) => (
            <li key={item.id} className="flex flex-wrap items-center justify-between gap-x-4 gap-y-2 px-5 py-2.5 text-[0.8125rem]">
              <span className="min-w-0">
                <span className="font-medium break-all text-ink">{item.fileName}</span>
                <span className="block text-xs text-ink-muted">
                  {formatDateTime(item.committedAt ?? item.createdAt)}
                  {outcome(item)}
                </span>
                {item.error && <span className="block text-xs text-rose-deep">{item.status === "staged" ? `The last import did not finish: ${item.error}` : item.error}</span>}
              </span>
              <span className="flex items-center gap-2">
                <ImportBadge status={item.status} />
                <Button size="sm" onClick={() => onOpen(item.id)} disabled={item.id === current} aria-label={`${openWord(item)}: ${item.fileName}`}>
                  {openWord(item)}
                </Button>
              </span>
            </li>
          ))}
        </ul>
      )}
      {few && (comparable || imports.length > SHOWN) && (
        <div className="flex flex-wrap items-center gap-x-5 gap-y-2 border-t border-line px-5 py-3 text-[0.8125rem]">
          {imports.length > SHOWN && (
            <Button size="sm" onClick={() => setAll(!all)} aria-expanded={all}>
              {all ? "Show fewer" : `Show all ${formatNumber(imports.length)}`}
            </Button>
          )}
          {comparable && <TextLink href="/search/history?view=compare">Compare two files</TextLink>}
        </div>
      )}
    </Card>
  );
}

const openWord = (item: ImportRun) => (item.status === "staged" ? "Continue" : inBackground(item) ? "Follow" : "Details");

function outcome(item: ImportRun): ReactNode {
  const rows = item.rowCount === null ? "" : `. ${formatCount(item.rowCount, "rows")}`;
  const from = item.declaredSource ? `. From ${item.declaredSource}` : "";
  if (item.status !== "committed" || !item.result) return `${rows}${from}`;
  const left = Number(item.result.invalidRows ?? 0);
  return `${rows}, ${formatCount(Number(item.result.addedKeywords ?? 0), "new keywords")}${left > 0 ? `, ${formatCount(left, "rows")} left out` : ""}${from}`;
}
