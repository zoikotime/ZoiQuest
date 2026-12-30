"use client";

import { Download, FileSpreadsheet } from "lucide-react";
import { useState, type ReactNode } from "react";
import { Button } from "@/components/ui/button";
import { Card, CardHeader } from "@/components/ui/card";
import { ActionResult, TextLink } from "@/features/website/ui";
import { formatCount, formatNumber } from "@/lib/format";
import { EXPORTS, OPPORTUNITY_STATUS, type Grouping, type Overview, type PerformanceSummary, type SearchSettings } from "@/lib/search";
import { ExportMenu } from "./export-menu";
import { SearchFrame } from "./frame";
import { useExport, useProjectQuery, useSearchQuery } from "./hooks";
import { Choice, Details, SearchView } from "./ui";

type Save = (kind: string, format: "csv" | "xlsx", params?: Record<string, string | undefined>) => void;
/** How much of a part there is, or what to do while there is none. */
type Holds = { has: string } | { none: string; href: string; action: string };

/** Everything in one workbook, or one part of the project in a file of its own. */
export function ReportsView() {
  const overview = useProjectQuery<Overview>("/overview");
  const settings = useSearchQuery<SearchSettings>("/settings");
  const exports = useExport();
  const save: Save = (kind, format, params) => exports.save(kind, format, params);
  return (
    <SearchFrame title="Reports and exports" description="Download your results to share them, or to go on working in a spreadsheet.">
      <SearchView query={overview} label="your reports">
        {(data) => (
          <>
            <FullReport empty={data.keywords.total === 0} pending={exports.pending} onSave={() => save("report", "xlsx")} />
            <ActionResult error={exports.error} />
            <Card>
              <CardHeader
                title="One part only"
                description="Each file has that part for the whole project. My keywords, Opportunities and Performance also have an Export button that follows the filters you set there."
              />
              <ul className="divide-y divide-line border-t border-line">
                {EXPORTS.filter((item) => item.kind !== "report").map((item) =>
                  item.kind === "performance" ? (
                    <PerformancePart key={item.kind} label={item.label} about={item.about} pending={exports.pending} onSave={save} />
                  ) : item.kind === "opportunities" ? (
                    <OpportunitiesPart key={item.kind} label={item.label} about={item.about} open={data.opportunities.open} pending={exports.pending} onSave={save} />
                  ) : (
                    <Part key={item.kind} kind={item.kind} label={item.label} about={item.about} holds={holds(item.kind, data)} pending={exports.pending} onSave={(format) => save(item.kind, format)} />
                  ),
                )}
              </ul>
              <div className="border-t border-line px-5 py-4">
                <Details summary="About these files">
                  <ul className="list-disc space-y-1 ps-5 text-ink-soft">
                    <li>Every figure has its source beside it. An empty cell means the figure is not known; it is never written as 0.</li>
                    {settings.data && <li>A file has at most {formatNumber(settings.data.exports.maxRows)} rows. For more, download it in parts with the filters on the part&apos;s own page.</li>}
                    <li>Text that a spreadsheet would run as a formula is written as plain text, so opening a file never runs anything.</li>
                    <li>
                      Each download is noted in the project&apos;s <TextLink href="/search/history" inline>history</TextLink>.
                    </li>
                    <li>
                      Looking for the empty file to fill in? It is on <TextLink href="/search/import" inline>Import data</TextLink>.
                    </li>
                  </ul>
                </Details>
              </div>
            </Card>
          </>
        )}
      </SearchView>
    </SearchFrame>
  );
}

function FullReport({ empty, pending, onSave }: { empty: boolean; pending: string | null; onSave: () => void }) {
  return (
    <Card>
      <div className="flex flex-wrap items-center gap-x-6 gap-y-4 px-5 py-5">
        <span className="flex size-11 shrink-0 items-center justify-center rounded-lg bg-cobalt-wash text-cobalt" aria-hidden>
          <FileSpreadsheet className="size-5" />
        </span>
        <div className="min-w-0 flex-1 basis-72">
          <h2 className="text-base font-semibold text-ink">Full research report</h2>
          <p className="mt-0.5 max-w-[72ch] text-ink-soft">
            One Excel file with everything: your keywords, their search intent, groups and topics, your page mapping, the opportunities and your search
            performance if there is any. Its first sheet explains where the figures come from.
          </p>
          {empty && (
            <p className="mt-1 text-[0.8125rem] text-ink-muted">
              There is nothing to report on yet. <TextLink href="/search/discover" inline>Add your first keywords</TextLink>.
            </p>
          )}
        </div>
        <Button variant="primary" className="h-11 px-5" disabled={empty || pending !== null} onClick={onSave}>
          <Download aria-hidden /> {pending === "report.xlsx" ? "Making the report…" : "Download the report"}
        </Button>
      </div>
    </Card>
  );
}

function holds(kind: string, { keywords, clusters, topics, mapping }: Overview): Holds {
  const add = { none: "You have no keywords yet.", href: "/search/discover", action: "Add keywords" };
  switch (kind) {
    case "clusters":
      return clusters ? { has: formatCount(clusters.clusters, "groups") } : { none: "Your keywords are not grouped yet.", href: "/search/clusters", action: "Group them" };
    case "topics": {
      const count = topics.generated + topics.manual;
      return count > 0 ? { has: formatCount(count, "topics") } : { none: "You have no topics yet.", href: "/search/topics", action: "See Topics" };
    }
    case "mappings":
      return mapping.pages > 0 ? { has: formatCount(mapping.pages, "pages") } : { none: "No page has keywords yet.", href: "/search/mapping", action: "Map a page" };
    default:
      return keywords.total > 0 ? { has: formatCount(keywords.total, "keywords") } : add;
  }
}

/** One part of the project: what its file has, what can be chosen about it, and the download. */
function Part({
  kind,
  label,
  about,
  holds: state,
  pending,
  onSave,
  children,
}: {
  kind: string;
  label: string;
  about: string;
  holds: Holds | null;
  pending: string | null;
  onSave: (format: "csv" | "xlsx") => void;
  children?: ReactNode;
}) {
  const none = state && "none" in state ? state : null;
  return (
    <li className="flex flex-wrap items-center justify-between gap-x-6 gap-y-3 px-5 py-4">
      <div className="min-w-0 flex-1 basis-80 text-[0.8125rem]">
        <p className="flex flex-wrap items-baseline gap-x-2">
          <span className="text-sm font-medium text-ink">{label}</span>
          {state && "has" in state && <span className="text-xs text-ink-muted">{state.has}</span>}
        </p>
        <p className="text-ink-soft">{about}</p>
      </div>
      {none ? (
        <p className="text-[0.8125rem] text-ink-muted">
          {none.none} <TextLink href={none.href} inline>{none.action}</TextLink>
        </p>
      ) : (
        <div className="flex flex-wrap items-center gap-2">
          {children}
          <ExportMenu size="sm" label="Download" about={label} pending={pending?.startsWith(`${kind}.`)} disabled={pending !== null} onSave={onSave} />
        </div>
      )}
    </li>
  );
}

const SMALL = "h-8 w-auto text-[0.8125rem]";

function OpportunitiesPart({ label, about, open, pending, onSave }: { label: string; about: string; open: number; pending: string | null; onSave: Save }) {
  const [status, setStatus] = useState("");
  return (
    <Part kind="opportunities" label={label} about={about} holds={open > 0 ? { has: `${formatNumber(open)} to review` } : null} pending={pending} onSave={(format) => onSave("opportunities", format, { status: status || undefined })}>
      <Choice aria-label="Status of the opportunities" value={status} onChange={setStatus} empty="Any status" options={Object.entries(OPPORTUNITY_STATUS).map(([value, text]) => ({ value, label: text }))} className={SMALL} />
    </Part>
  );
}

const ROWS: Record<Grouping, string> = { query: "By search", page: "By page", country: "By country", device: "By device" };

/** Only the sources that have figures, and only the rows their figures can be split into. */
function PerformancePart({ label, about, pending, onSave }: { label: string; about: string; pending: string | null; onSave: Save }) {
  const summary = useProjectQuery<PerformanceSummary>("/overview/performance");
  const [chosen, setChosen] = useState("");
  const [grouping, setGrouping] = useState<Grouping>("query");
  const data = summary.data;
  const latest = data?.imports[0];
  const sources = [
    ...(data?.health.property?.syncedThrough ? [{ value: "gsc", label: "Search Console" }] : []),
    ...(latest ? [{ value: "import", label: "Latest imported file" }] : []),
  ];
  const source = sources.find((option) => option.value === chosen)?.value ?? sources[0]?.value;
  const rows: Grouping[] = source === "gsc" ? ["query", "page", "country", "device"] : latest && latest.rowShape !== "query" ? ["query", "page"] : ["query"];
  const by = rows.includes(grouping) ? grouping : "query";
  const state: Holds | null = !data
    ? null
    : source
      ? { has: source === "gsc" ? "The latest 28 days" : latest!.fileName }
      : { none: "There are no figures yet.", href: "/search/import?kind=performance", action: "Add performance data" };
  return (
    <Part kind="performance" label={label} about={summary.error ? `${about} ${summary.error.message}` : about} holds={state} pending={data ? pending : "waiting"} onSave={(format) => onSave("performance", format, { source, grouping: by })}>
      {sources.length > 1 && <Choice aria-label="Source of the figures" value={source ?? ""} onChange={setChosen} options={sources} className={SMALL} />}
      {rows.length > 1 && <Choice aria-label="Rows of the file" value={by} onChange={(value) => setGrouping(value as Grouping)} options={rows.map((value) => ({ value, label: ROWS[value] }))} className={SMALL} />}
    </Part>
  );
}
