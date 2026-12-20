"use client";

import { DataTable, type DataColumn } from "@/components/data/data-table";
import { EvidenceChip, StatusBadge } from "@/components/evidence/badges";
import { EvidenceLink } from "@/components/evidence/evidence-button";
import { QueryView } from "@/components/shell/query-view";
import { useScopedQuery } from "@/components/shell/use-scoped-query";
import { Badge } from "@/components/ui/badge";
import type { EvidenceSummary } from "@/lib/evidence";
import { formatDateTime, formatNumber } from "@/lib/format";
import { UI_STATUS } from "@/lib/status";
import { WORKSPACES, type WorkspaceId } from "@/lib/workspaces";
import { fetchEvidenceList } from "./service";

const COLUMNS: DataColumn<EvidenceSummary>[] = [
  {
    key: "title",
    label: "Record",
    value: (r) => r.title,
    render: (r) => (
      <span className="block min-w-56">
        <EvidenceLink id={r.id}>{r.title}</EvidenceLink>
        {r.access !== "AVAILABLE" && (
          <span className="mt-1 block"><Badge>{r.access === "HIDDEN" ? "Content hidden" : "Partly hidden"}</Badge></span>
        )}
      </span>
    ),
  },
  { key: "area", label: "From", value: (r) => WORKSPACES[r.area].short },
  { key: "source", label: "Source", value: (r) => r.sourceName, facet: true },
  {
    key: "class",
    label: "Class",
    value: (r) => r.evidenceClass,
    missing: "No class",
    render: (r) => <EvidenceChip evidenceClass={r.evidenceClass!} compact />,
  },
  {
    key: "count",
    label: "Amount",
    value: (r) => r.count?.value ?? null,
    missing: "Not shown",
    render: (r) => <span className="whitespace-nowrap">{formatNumber(r.count!.value)} {r.count!.unit}</span>,
  },
  {
    key: "status",
    label: "Status",
    value: (r) => UI_STATUS[r.status].label,
    facet: true,
    render: (r) => <StatusBadge status={r.status} />,
  },
  {
    key: "collected",
    label: "Last collected",
    value: (r) => r.collected?.to ?? null,
    missing: "Not collected",
    render: (r) => <span className="whitespace-nowrap">{formatDateTime(r.collected!.to)}</span>,
  },
];

/** Every record a workspace relies on, including records from other areas. */
export function EvidenceTable({ area }: { area: WorkspaceId }) {
  const query = useScopedQuery("evidence", fetchEvidenceList);
  return (
    <QueryView query={query} label="Loading evidence records">
      {({ records }) => (
        <DataTable
          title="Evidence used here"
          description="Open a record to see how it was collected, its limits and what speaks against it"
          columns={COLUMNS}
          rows={records.filter((r) => r.usedIn.includes(area))}
          rowKey={(r) => r.id}
          empty="No evidence record matches this market and engine."
          note="Synthetic examples. The Period filter does not apply to this list."
        />
      )}
    </QueryView>
  );
}
