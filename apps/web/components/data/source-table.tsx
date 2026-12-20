"use client";

import { ArrowRight } from "lucide-react";
import Link from "next/link";
import { SourceBadge } from "@/components/evidence/source-status";
import { formatDateTime } from "@/lib/format";
import { SOURCE_STATUS, type Source } from "@/lib/source";
import { DataTable, type DataColumn } from "./data-table";

const COLUMNS: DataColumn<Source>[] = [
  { key: "name", label: "Source", value: (s) => s.name },
  { key: "status", label: "Status", value: (s) => SOURCE_STATUS[s.status].label, render: (s) => <SourceBadge status={s.status} /> },
  { key: "coverage", label: "Coverage", value: (s) => s.coverage },
  {
    key: "updated",
    label: "Updated",
    value: (s) => s.updatedAt,
    missing: "Never",
    render: (s) => <span className="whitespace-nowrap">{formatDateTime(s.updatedAt!)}</span>,
  },
];

/** Every source that feeds a page, with its status and reach. */
export function SourceTable({ sources }: { sources: Source[] }) {
  return (
    <DataTable
      title="Data coverage and sources"
      description="Example statuses. No real source is connected."
      columns={COLUMNS}
      rows={sources}
      rowKey={(s) => s.id}
      searchable={false}
    >
      <Link href="/connections-rights" className="inline-flex h-8 items-center gap-1 text-[0.8125rem] font-medium text-cobalt-deep hover:underline">
        Connections & Rights <ArrowRight className="size-3.5 rtl:rotate-180" aria-hidden />
      </Link>
    </DataTable>
  );
}
