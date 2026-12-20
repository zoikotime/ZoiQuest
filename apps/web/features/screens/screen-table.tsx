"use client";

import { ArrowDown, ArrowUp, ChevronsUpDown, Search } from "lucide-react";
import Link from "next/link";
import { useState } from "react";
import { Badge } from "@/components/ui/badge";
import { Card, CardHeader } from "@/components/ui/card";
import type { Cell, ScreenSpec } from "./types";

const text = (cell: Cell) => (typeof cell === "string" ? cell : cell.status);
const collator = new Intl.Collator("en", { numeric: true });

export function ScreenTable({ table }: { table: ScreenSpec["table"] }) {
  const [query, setQuery] = useState("");
  const [sort, setSort] = useState<{ column: number; down: boolean } | null>(null);
  const needle = query.trim().toLowerCase();
  const rows = table.rows.filter((row) => row.some((cell) => text(cell).toLowerCase().includes(needle)));
  if (sort) {
    rows.sort((a, b) => collator.compare(text(a[sort.column]), text(b[sort.column])) * (sort.down ? -1 : 1));
  }

  return (
    <Card>
      <CardHeader title={table.title}>
        <label className="relative block">
          <span className="sr-only">Filter {table.title}</span>
          <Search className="pointer-events-none absolute start-2.5 top-2 size-4 text-ink-muted" aria-hidden />
          <input
            type="search"
            value={query}
            onChange={(event) => setQuery(event.target.value)}
            placeholder="Filter rows"
            className="h-8 w-48 rounded-md border border-line-strong bg-surface ps-8 pe-2 text-[0.8125rem] placeholder:text-ink-muted"
          />
        </label>
      </CardHeader>
      <div className="overflow-x-auto border-t border-line" tabIndex={0} role="region" aria-label={table.title}>
        <table className="w-full text-start text-[0.8125rem]">
          <thead className="bg-sunken">
            <tr>
              {table.columns.map((column, i) => {
                const active = sort?.column === i;
                const Icon = active ? (sort.down ? ArrowDown : ArrowUp) : ChevronsUpDown;
                return (
                  <th key={column} scope="col" aria-sort={active ? (sort.down ? "descending" : "ascending") : undefined} className="px-2.5 text-start first:ps-5 last:pe-5">
                    <button
                      type="button"
                      onClick={() => setSort({ column: i, down: active ? !sort.down : false })}
                      className="inline-flex min-h-9 items-center gap-1 font-medium whitespace-nowrap text-ink-soft hover:text-ink"
                    >
                      {column}
                      <Icon className="size-3 opacity-60" aria-hidden />
                    </button>
                  </th>
                );
              })}
            </tr>
          </thead>
          <tbody>
            {rows.map((row) => (
              <tr key={row.map(text).join("|")} className="border-t border-line hover:bg-sunken/60">
                {row.map((cell, i) => (
                  <td key={i} className="px-2.5 py-3 align-top first:ps-5 first:font-medium last:pe-5">
                    {typeof cell !== "string" ? (
                      <Badge tone={cell.tone}>{cell.status}</Badge>
                    ) : i === 0 && table.links?.[cell] ? (
                      <Link href={table.links[cell]} className="text-cobalt-deep underline-offset-4 hover:underline">
                        {cell}
                      </Link>
                    ) : (
                      cell
                    )}
                  </td>
                ))}
              </tr>
            ))}
            {rows.length === 0 && (
              <tr className="border-t border-line">
                <td colSpan={table.columns.length} className="px-5 py-8 text-center text-ink-muted">
                  No rows match “{query}”.
                </td>
              </tr>
            )}
          </tbody>
        </table>
      </div>
      {table.note && <p className="border-t border-line px-5 py-3 text-xs text-ink-muted">{table.note}</p>}
    </Card>
  );
}
