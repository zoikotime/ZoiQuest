/** All times are shown in UTC, as the console header states. */
const dateTime = new Intl.DateTimeFormat("en-US", {
  month: "short",
  day: "numeric",
  year: "numeric",
  hour: "2-digit",
  minute: "2-digit",
  hour12: false,
  timeZone: "UTC",
});
const shortDate = new Intl.DateTimeFormat("en-US", {
  month: "short",
  day: "numeric",
  timeZone: "UTC",
});
const number = new Intl.NumberFormat("en-US");

export const formatDateTime = (iso: string) => `${dateTime.format(new Date(iso))} UTC`;
export const formatDate = (iso: string) => shortDate.format(new Date(iso));
export const formatNumber = (value: number) => number.format(value);
export const formatPercent = (ratio: number, digits = 1) => `${(ratio * 100).toFixed(digits)}%`;
/** A count with its unit, given in the plural and made singular for one: "1 page", "3 pages". */
export const formatCount = (value: number, plural: string) =>
  `${formatNumber(value)} ${value === 1 && plural.endsWith("s") ? plural.slice(0, -1) : plural}`;

export type FigureFormat = "percent" | "count" | "points";
const signed = (value: number, text: string) => `${Number(text.replace(/,/g, "")) === 0 ? "" : value > 0 ? "+" : "−"}${text}`;
const points = (value: number) => `${signed(value, Math.abs(value * 100).toFixed(1))} pts`;

/** "Points" is a difference between two percentages, so it always has a sign. */
export function formatFigure(value: number, format: FigureFormat) {
  if (format === "percent") return formatPercent(value);
  return format === "count" ? formatNumber(value) : points(value);
}
export const formatChange = (change: number, format: FigureFormat) =>
  format === "count" ? signed(change, formatNumber(Math.abs(change))) : points(change);
