"use client";

import { ArrowDown, ArrowUp, ChevronLeft, ChevronRight, ChevronsUpDown, Search } from "lucide-react";
import { useState, type ReactNode } from "react";
import { Button } from "@/components/ui/button";
import { Card, CardHeader } from "@/components/ui/card";
import { Select } from "@/components/ui/select";
import { Dash } from "@/features/website/ui";
import { formatNumber } from "@/lib/format";
import { cn } from "@/lib/utils";
import { Explain, TABLE } from "./ui";

// Search Intelligence's own copy of the console's data table (components/data/data-table.tsx, with the
// sorting and filtering of lib/table.ts), kept here because the shared files were removed from the
// console on 23 December 2026. Missing values stay missing: they are shown with their reason and sort last.

export interface Column<Row> {
  key: string;
  label: string;
  /** What is sorted, searched and filtered. Null means the value is missing. */
  value: (row: Row) => string | number | null;
  /** Says why a value is missing, such as "Never". Without it a dash is shown, named "Not available" for screen readers. */
  missing?: string;
  /** Offers the column's values as a filter. */
  facet?: boolean;
}
export interface Sort {
  key: string;
  down: boolean;
}

export const MISSING = "Not available";
const collator = new Intl.Collator("en", { numeric: true });
const shown = <Row,>(column: Column<Row>, row: Row) => String(column.value(row) ?? column.missing ?? MISSING);

export const facetValues = <Row,>(column: Column<Row>, rows: Row[]) =>
  [...new Set(rows.map((row) => shown(column, row)))].sort(collator.compare);

/** Filters, then sorts. Missing values stay last in both directions. */
export function arrangeRows<Row>(
  rows: Row[],
  columns: Column<Row>[],
  { query, facets, sort }: { query: string; facets: Record<string, string>; sort: Sort | null },
) {
  const needle = query.trim().toLowerCase();
  const found = rows.filter(
    (row) =>
      columns.some((column) => shown(column, row).toLowerCase().includes(needle)) &&
      columns.every((column) => !(column.key in facets) || shown(column, row) === facets[column.key]),
  );
  const by = columns.find((column) => column.key === sort?.key);
  if (!by) return found;
  return found.sort((a, b) => {
    const [x, y] = [by.value(a), by.value(b)];
    if (x === null || y === null) return x === y ? 0 : x === null ? 1 : -1;
    const order = typeof x === "number" && typeof y === "number" ? x - y : collator.compare(String(x), String(y));
    return sort?.down ? -order : order;
  });
}

export interface DataColumn<Row> extends Column<Row> {
  /** Shown instead of the plain value. Missing values never reach it. */
  render?: (row: Row) => ReactNode;
  /** A figure: aligned at its end, and sorted largest first on the first click. */
  numeric?: boolean;
  /** Sorted smallest first on the first click, where a low figure is the good one, such as a position. */
  lowFirst?: boolean;
  /** False where the rows cannot be put in this column's order. */
  sortable?: boolean;
  /** What the column means, on a button beside its name. */
  help?: ReactNode;
  /** Left out on screens narrower than this, where the first columns matter most. */
  from?: keyof typeof FROM;
}

/** `wide` is a large laptop, which has room for two columns more than a small one, and `3xl` a full HD screen. */
const FROM = {
  sm: "hidden sm:table-cell",
  md: "hidden md:table-cell",
  lg: "hidden lg:table-cell",
  xl: "hidden xl:table-cell",
  wide: "hidden min-[1400px]:table-cell",
  "2xl": "hidden 2xl:table-cell",
  "3xl": "hidden min-[1840px]:table-cell",
} as const;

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
            <span className="sr-only">Search {title}</span>
            <Search className="pointer-events-none absolute start-2.5 top-2 size-4 text-ink-muted" aria-hidden />
            <input
              type="search"
              value={query}
              onChange={(event) => {
                setQuery(event.target.value);
                setPage(0);
              }}
              placeholder="Search this table"
              className="h-8 w-48 rounded-md border border-line-strong bg-surface ps-8 pe-2 text-[0.8125rem] placeholder:text-ink-muted"
            />
          </label>
        )}
      </CardHeader>
      {rows.length === 0 ? (
        <p className="border-t border-line px-5 py-10 text-center text-ink-soft">{empty}</p>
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
      {(rows.length > 0 || note) && (
        <div className="flex flex-wrap items-center justify-between gap-x-6 gap-y-2 border-t border-line px-5 py-3 text-xs text-ink-muted">
          <p>
            <span aria-live="polite">{filtered ? `${formatNumber(found.length)} of ${total}` : total}</span>. {note}
          </p>
          <Pager title={title} page={current + 1} pages={pages} onPage={(next) => setPage(next - 1)} />
        </div>
      )}
    </Card>
  );
}

/** A first column of boxes to tick rows with, and one above them for every row shown. */
export interface RowSelection<Row> {
  label: (row: Row) => string;
  allLabel: string;
  chosen: (row: Row) => boolean;
  /** False for a row that cannot be chosen, such as one already saved. */
  can?: (row: Row) => boolean;
  onChange: (rows: Row[], on: boolean) => void;
}

/** The rows of any table. Headers sort only when `onSort` is given. */
export function DataRows<Row>({
  title,
  columns,
  rows,
  rowKey,
  sort = null,
  onSort,
  select,
  className,
  children,
}: {
  title: string;
  columns: DataColumn<Row>[];
  rows: Row[];
  rowKey: (row: Row) => string;
  sort?: Sort | null;
  onSort?: (sort: Sort) => void;
  select?: RowSelection<Row>;
  className?: string;
  /** Shown in place of rows when filters hide them all. */
  children?: ReactNode;
}) {
  const selectable = select ? rows.filter((row) => select.can?.(row) ?? true) : [];
  return (
    <div className={cn(TABLE.region, className)} tabIndex={0} role="region" aria-label={title}>
      <table className={TABLE.table}>
        <thead className={cn(TABLE.head, "sticky top-0 z-10")}>
          <tr>
            {select && (
              <th scope="col" className={cn(TABLE.th, "w-10")}>
                <input
                  type="checkbox"
                  className="size-4 align-middle accent-cobalt"
                  aria-label={select.allLabel}
                  checked={selectable.length > 0 && selectable.every(select.chosen)}
                  disabled={selectable.length === 0}
                  onChange={(event) => select.onChange(selectable, event.target.checked)}
                />
              </th>
            )}
            {columns.map((column) => {
              const sorted = sort?.key === column.key;
              return (
                <th
                  key={column.key}
                  scope="col"
                  aria-sort={sorted ? (sort.down ? "descending" : "ascending") : undefined}
                  className={cn(TABLE.th, column.numeric && "text-end", column.from && FROM[column.from])}
                >
                  <span className="inline-flex items-center gap-0.5">
                    {onSort && column.sortable !== false ? (
                      <SortButton
                        label={column.label}
                        direction={sorted ? (sort.down ? "down" : "up") : null}
                        onClick={() => onSort({ key: column.key, down: sorted ? !sort.down : Boolean(column.numeric) && !column.lowFirst })}
                      />
                    ) : (
                      column.label
                    )}
                    {column.help && <Explain label={column.label}>{column.help}</Explain>}
                  </span>
                </th>
              );
            })}
          </tr>
        </thead>
        <tbody>
          {rows.map((row) => (
            <tr key={rowKey(row)} className={TABLE.row}>
              {select && (
                <td className={TABLE.td}>
                  <input
                    type="checkbox"
                    className="size-4 align-middle accent-cobalt"
                    aria-label={select.label(row)}
                    checked={select.chosen(row)}
                    disabled={!(select.can?.(row) ?? true)}
                    onChange={(event) => select.onChange([row], event.target.checked)}
                  />
                </td>
              )}
              {columns.map((column, i) => {
                const Cell = i === 0 ? "th" : "td";
                return (
                  <Cell
                    key={column.key}
                    scope={i === 0 ? "row" : undefined}
                    className={cn(TABLE.td, i === 0 ? ["font-medium", TABLE.name] : "font-normal", column.numeric && TABLE.number, column.from && FROM[column.from])}
                  >
                    <Value column={column} row={row} />
                  </Cell>
                );
              })}
            </tr>
          ))}
          {children && (
            <tr className="border-t border-line">
              <td colSpan={columns.length + (select ? 1 : 0)} className="px-5 py-10 text-center text-ink-soft">{children}</td>
            </tr>
          )}
        </tbody>
      </table>
    </div>
  );
}

/** A column's name that sorts by it, with an arrow for the order in use. */
export function SortButton({ label, direction, onClick }: { label: string; direction: "up" | "down" | null; onClick: () => void }) {
  const Icon = direction === "down" ? ArrowDown : direction === "up" ? ArrowUp : ChevronsUpDown;
  return (
    <button type="button" onClick={onClick} className={cn("inline-flex min-h-9 items-center gap-1 [text-align:inherit] hover:text-ink", direction && "text-ink")}>
      {label}
      <Icon className={cn("size-3 shrink-0", !direction && "opacity-60 max-sm:hidden")} aria-hidden />
    </button>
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

/** Pages of a list the API reads by position. A list that fits on one page has no pager. */
export function OffsetPager({ label, offset, total, shown, size, onChange }: { label: string; offset: number; total: number; shown: number; size: number; onChange: (offset: number) => void }) {
  if (offset === 0 && shown >= total) return null;
  return (
    <nav aria-label={`${label} pages`} className="flex flex-wrap items-center justify-between gap-3 border-t border-line px-5 py-3 text-[0.8125rem] text-ink-soft">
      <span>
        {formatNumber(total === 0 ? 0 : offset + 1)} to {formatNumber(offset + shown)} of {formatNumber(total)}
      </span>
      <span className="flex gap-2">
        <Button size="sm" onClick={() => onChange(Math.max(0, offset - size))} disabled={offset === 0}>
          <ChevronLeft className="rtl:rotate-180" aria-hidden /> Previous
        </Button>
        <Button size="sm" onClick={() => onChange(offset + size)} disabled={offset + shown >= total}>
          Next <ChevronRight className="rtl:rotate-180" aria-hidden />
        </Button>
      </span>
    </nav>
  );
}

/** A missing value shows its reason or a dash, never a zero or a blank. */
function Value<Row>({ column, row }: { column: DataColumn<Row>; row: Row }) {
  const value = column.value(row);
  if (value === null) return <span className="text-ink-muted">{column.missing ?? <Dash label={MISSING} />}</span>;
  if (column.render) return column.render(row);
  return typeof value === "number" ? formatNumber(value) : value;
}
