"use client";

import Link from "next/link";
import { DataTable, type DataColumn } from "@/components/data/data-table";
import { Badge } from "@/components/ui/badge";
import type { Cell, ScreenSpec } from "./types";

const text = (cell: Cell) => (typeof cell === "string" ? cell : cell.status);

/** Shows an example page's fixed rows in the shared table. */
export function ScreenTable({ table }: { table: ScreenSpec["table"] }) {
  const columns = table.columns.map((label, i): DataColumn<Cell[]> => ({
    key: label,
    label,
    value: (row) => text(row[i]),
    render: (row) => {
      const cell = row[i];
      if (typeof cell !== "string") return <Badge tone={cell.tone}>{cell.status}</Badge>;
      const href = i === 0 ? table.links?.[cell] : undefined;
      return href ? <Link href={href} className="text-cobalt-deep underline-offset-4 hover:underline">{cell}</Link> : cell;
    },
  }));
  return <DataTable title={table.title} columns={columns} rows={table.rows} rowKey={(row) => row.map(text).join("|")} note={table.note} />;
}
