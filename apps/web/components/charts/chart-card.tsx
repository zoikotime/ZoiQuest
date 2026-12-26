"use client";

import { ChartLine, Table2 } from "lucide-react";
import { useState, type ReactNode } from "react";
import { Button } from "@/components/ui/button";
import { Card, CardHeader } from "@/components/ui/card";

export interface ChartTable {
  columns: string[];
  rows: (string | number)[][];
}

/** Every chart has a table with the same data. */
export function ChartCard({
  title,
  description,
  table,
  aside,
  children,
  footer,
  className,
}: {
  title: string;
  description?: ReactNode;
  table: ChartTable;
  aside?: ReactNode;
  children: ReactNode;
  footer?: ReactNode;
  className?: string;
}) {
  const [asTable, setAsTable] = useState(false);
  return (
    <Card className={className}>
      <CardHeader title={title} description={description}>
        {aside}
        <Button
          size="icon"
          variant="ghost"
          onClick={() => setAsTable(!asTable)}
          aria-label={asTable ? `Show ${title} as a chart` : `Show ${title} as a table`}
          title={asTable ? "Show chart" : "Show table"}
          className="size-8 text-ink-muted"
        >
          {asTable ? <ChartLine aria-hidden /> : <Table2 aria-hidden />}
        </Button>
      </CardHeader>
      <div className="px-5 pb-5">
        {asTable ? <DataRows caption={title} {...table} /> : children}
        {footer && <div className="mt-4 text-xs text-ink-muted">{footer}</div>}
      </div>
    </Card>
  );
}

function DataRows({ caption, columns, rows }: ChartTable & { caption: string }) {
  return (
    <div
      className="max-h-80 overflow-auto rounded-md border border-line"
      tabIndex={0}
      role="region"
      aria-label={`${caption}, table`}
    >
      <table className="w-full text-[0.8125rem]">
        <caption className="sr-only">{caption}</caption>
        <thead className="sticky top-0 bg-sunken">
          <tr>
            {columns.map((column, i) => (
              <th
                key={column}
                scope="col"
                className={`px-3 py-2 font-medium whitespace-nowrap text-ink-soft ${i ? "text-end" : "text-start"}`}
              >
                {column}
              </th>
            ))}
          </tr>
        </thead>
        <tbody>
          {rows.map((row, i) => (
            <tr key={i} className="border-t border-line">
              {row.map((cell, j) =>
                j === 0 ? (
                  <th key={j} scope="row" className="px-3 py-1.5 text-start font-medium whitespace-nowrap">
                    {cell}
                  </th>
                ) : (
                  <td key={j} className="px-3 py-1.5 text-end tabular-nums">
                    {cell}
                  </td>
                ),
              )}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}
