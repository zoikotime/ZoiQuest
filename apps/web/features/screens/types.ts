import type { Gate } from "@/lib/release";
import type { Tone } from "@/lib/status";

/** Table cells are text, or a status shown as a badge. */
export type Cell = string | { status: string; tone: Tone };

export type Visual =
  | { kind: "diff"; before: string[]; after: string[] }
  | { kind: "interval"; low: number; high: number; estimate: number; min: number; max: number; unit: string }
  | { kind: "spend"; parts: { label: string; amount: number }[]; cap: number }
  | { kind: "plans"; plans: { name: string; lines: string[] }[] }
  | { kind: "answer"; heading: string; text: string; marks: string[] }
  | { kind: "hourly"; values: (number | null)[] };

/**
 * One screen that is not built in detail yet. It shows the planned structure
 * with synthetic data.
 */
export interface ScreenSpec {
  id: string;
  title: string;
  description: string;
  gate: Gate;
  kpis: { label: string; value: string; note: string }[];
  visual?: Visual & { title: string; note: string };
  table: {
    title: string;
    columns: string[];
    rows: Cell[][];
    note?: string;
    /** Links for first-column cells that have a detail page. */
    links?: Record<string, string>;
  };
  rail: { title: string; items: [string, string][] };
  actions: string[];
  /** The rule this screen must keep even when evidence is missing. */
  rule: string;
}
