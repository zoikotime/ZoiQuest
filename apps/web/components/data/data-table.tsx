"use client";

import { ArrowDown, ArrowUp, ChevronLeft, ChevronRight, ChevronsUpDown, Search } from "lucide-react";
import { useState, type ReactNode } from "react";
import { Button } from "@/components/ui/button";
import { Card, CardHeader } from "@/components/ui/card";
import { Select } from "@/components/ui/select";
import { formatNumber } from "@/lib/format";
import { arrangeRows, facetValues, MISSING, type Column, type Sort } from "@/lib/table";
import { cn } from "@/lib/utils";

export interface DataColumn<Row> extends Column<Row> {
  /** Shown instead of the plain value. Missing values never reach it. */
  render?: (row: Row) => ReactNode;
}

const ALL = "all";

/** The one table for lists of records: search, filters, sorting and pages. */
export function DataTable<Row>({
  title,
  description,
  columns,
  rows,
  rowKey,
  searchable = true,
  pageSize = 25,
  empty = "There are no records in this scope.",
  note,
  children,
}: {
  title: string;
  description?: ReactNode;
  columns: DataColumn<Row>[];
  rows: Row[];
  rowKey: (row: Row) => string;
  searchable?: boolean;
  pageSize?: number;
  /** Says why there are no rows. It is never shown when filters hide them. */
  empty?: string;
  note?: ReactNode;
  children?: ReactNode;
}) {
  const [query, setQuery] = useState("");
  const [facets, setFacets] = useState<Record<string, string>>({});
  const [sort, setSort] = useState<Sort | null>(null);
  const [page, setPage] = useState(0);

  const options = columns.filter((c) => c.facet).map((column) => ({ column, values: facetValues(column, rows) }));
  // A choice that no longer exists after the scope changes is ignored.
  const active = Object.fromEntries(
    options.filter(({ column, values }) => values.includes(facets[column.key])).map(({ column }) => [column.key, facets[column.key]]),
  );
  const found = arrangeRows(rows, columns, { query, facets: active, sort });
  const pages = Math.max(1, Math.ceil(found.length / pageSize));
  const current = Math.min(page, pages - 1);
  const shown = found.slice(current * pageSize, (current + 1) * pageSize);
  const filtered = query.trim() !== "" || Object.keys(active).length > 0;
  const total = `${formatNumber(rows.length)} ${rows.length === 1 ? "row" : "rows"}`;
  const clear = () => {
    setQuery("");
    setFacets({});
    setPage(0);
  };

  return (
    <Card>
      <CardHeader title={title} description={description}>
        {children}
        {options
          .filter(({ values }) => values.length > 1)
          .map(({ column, values }) => (
            <Select
              key={column.key}
              label={column.label}
              value={active[column.key] ?? ALL}
              options={[{ value: ALL, label: "All" }, ...values.map((value) => ({ value, label: value }))]}
              onChange={(value) => {
                setFacets({ ...active, [column.key]: value });
                setPage(0);
              }}
              className="h-8"
            />
          ))}
        {searchable && rows.length > 0 && (
          <label className="relative block">
            <span className="sr-only">Filter {title}</span>
            <Search className="pointer-events-none absolute start-2.5 top-2 size-4 text-ink-muted" aria-hidden />
            <input
              type="search"
              value={query}
              onChange={(event) => {
                setQuery(event.target.value);
                setPage(0);
              }}
              placeholder="Filter rows"
              className="h-8 w-48 rounded-md border border-line-strong bg-surface ps-8 pe-2 text-[0.8125rem] placeholder:text-ink-muted"
            />
          </label>
        )}
      </CardHeader>
      {rows.length === 0 ? (
        <p className="border-t border-line px-5 py-8 text-center text-ink-soft">{empty}</p>
      ) : (
        <DataRows title={title} columns={columns} rows={shown} rowKey={rowKey} sort={sort} onSort={setSort}>
          {found.length === 0 && (
            <>
              <p>{query.trim() ? `No rows match “${query.trim()}”.` : "No rows match these filters."}</p>
              <Button size="sm" className="mt-3" onClick={clear}>Clear filters</Button>
            </>
          )}
        </DataRows>
      )}
      <div className="flex flex-wrap items-center justify-between gap-x-6 gap-y-2 border-t border-line px-5 py-3 text-xs text-ink-muted">
        <p>
          <span aria-live="polite">{filtered ? `${formatNumber(found.length)} of ${total}` : total}</span>. {note}
        </p>
        <Pager title={title} page={current + 1} pages={pages} onPage={(next) => setPage(next - 1)} />
      </div>
    </Card>
  );
}

/** The rows of any table. Headers sort only when `onSort` is given. */
export function DataRows<Row>({
  title,
  columns,
  rows,
  rowKey,
  sort = null,
  onSort,
  children,
}: {
  title: string;
  columns: DataColumn<Row>[];
  rows: Row[];
  rowKey: (row: Row) => string;
  sort?: Sort | null;
  onSort?: (sort: Sort) => void;
  /** Shown in place of rows when filters hide them all. */
  children?: ReactNode;
}) {
  return (
    <div className="relative overflow-x-auto border-t border-line" tabIndex={0} role="region" aria-label={title}>
      <table className="w-full text-start text-[0.8125rem]">
        <thead className="bg-sunken">
          <tr>
            {columns.map((column) => {
              const sorted = sort?.key === column.key;
              const Icon = sorted ? (sort.down ? ArrowDown : ArrowUp) : ChevronsUpDown;
              return (
                <th
                  key={column.key}
                  scope="col"
                  aria-sort={sorted ? (sort.down ? "descending" : "ascending") : undefined}
                  className="h-9 px-2.5 text-start font-medium whitespace-nowrap text-ink-soft first:ps-5 last:pe-5"
                >
                  {onSort ? (
                    <button
                      type="button"
                      onClick={() => onSort({ key: column.key, down: sorted ? !sort.down : false })}
                      className="inline-flex min-h-9 items-center gap-1 hover:text-ink"
                    >
                      {column.label}
                      <Icon className="size-3 opacity-60" aria-hidden />
                    </button>
                  ) : (
                    column.label
                  )}
                </th>
              );
            })}
          </tr>
        </thead>
        <tbody>
          {rows.map((row) => (
            <tr key={rowKey(row)} className="border-t border-line hover:bg-sunken/60">
              {columns.map((column, i) => {
                const Cell = i === 0 ? "th" : "td";
                return (
                  <Cell
                    key={column.key}
                    scope={i === 0 ? "row" : undefined}
                    className={cn("px-2.5 py-3 text-start align-top first:ps-5 last:pe-5", i === 0 ? "font-medium" : "font-normal")}
                  >
                    <Value column={column} row={row} />
                  </Cell>
                );
              })}
            </tr>
          ))}
          {children && (
            <tr className="border-t border-line">
              <td colSpan={columns.length} className="px-5 py-8 text-center text-ink-muted">{children}</td>
            </tr>
          )}
        </tbody>
      </table>
    </div>
  );
}

/** Pages are counted from 1. */
export function Pager({ title, page, pages, onPage }: { title: string; page: number; pages: number; onPage: (page: number) => void }) {
  if (pages <= 1) return null;
  return (
    <nav aria-label={`${title} pages`} className="flex items-center gap-2">
      <Button size="sm" disabled={page === 1} onClick={() => onPage(page - 1)} aria-label="Previous page">
        <ChevronLeft className="rtl:rotate-180" aria-hidden />
      </Button>
      <span>Page {formatNumber(page)} of {formatNumber(pages)}</span>
      <Button size="sm" disabled={page === pages} onClick={() => onPage(page + 1)} aria-label="Next page">
        <ChevronRight className="rtl:rotate-180" aria-hidden />
      </Button>
    </nav>
  );
}

/** A missing value always shows its reason, never a zero or a blank. */
function Value<Row>({ column, row }: { column: DataColumn<Row>; row: Row }) {
  const value = column.value(row);
  if (value === null) return <span className="text-ink-muted">{column.missing ?? MISSING}</span>;
  if (column.render) return column.render(row);
  return typeof value === "number" ? formatNumber(value) : value;
}
