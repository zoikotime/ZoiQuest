export interface Column<Row> {
  key: string;
  label: string;
  /** What is sorted, searched and filtered. Null means the value is missing. */
  value: (row: Row) => string | number | null;
  /** Says why a value is missing, such as "Never". */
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
const shown = <Row>(column: Column<Row>, row: Row) => String(column.value(row) ?? column.missing ?? MISSING);

export const facetValues = <Row>(column: Column<Row>, rows: Row[]) =>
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
