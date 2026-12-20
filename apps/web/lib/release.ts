/**
 * Release gates. A page can exist before its gate, but
 * it must never look operational until the gate has been passed.
 */
export const GATES = ["G1", "G2", "G3", "G4", "G5"] as const;
export type Gate = (typeof GATES)[number];

/** The gate currently being built towards. Nothing has been released. */
export const TARGET_GATE: Gate = "G1";

export function isBeyondTarget(gate: Gate) {
  return GATES.indexOf(gate) > GATES.indexOf(TARGET_GATE);
}
