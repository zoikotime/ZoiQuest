/**
 * One status vocabulary for the whole console.
 *
 * Capture statuses describe what happened to one capture. `UI_STATUS` holds the
 * labels that people see.
 * Nothing here is ever converted to zero or to "absent".
 */
export type Tone = "neutral" | "info" | "positive" | "caution" | "critical" | "modeled";

export const CAPTURE_STATUSES = [
  "OBSERVED_PRESENT",
  "OBSERVED_ABSENT",
  "PARTIAL_CAPTURE",
  "NOT_SAMPLED",
  "POLICY_BLOCKED",
  "RIGHTS_UNAVAILABLE",
  "RATE_LIMITED",
  "PROVIDER_ERROR",
  "TIMEOUT",
  "REGION_UNSUPPORTED",
  "SURFACE_CHANGED",
  "CAPTURE_INVALID",
  "PARSER_REVIEW",
  "REVOKED",
  "RETENTION_EXPIRED",
] as const;
export type CaptureStatus = (typeof CAPTURE_STATUSES)[number];

export const UI_STATUSES = [
  "OBSERVED_PRESENT",
  "OBSERVED_ABSENT",
  "PARTIAL",
  "UNAVAILABLE",
  "RIGHTS_BLOCKED",
  "UNSUPPORTED",
  "MODELED",
  "WITHHELD",
  "NON_COMPARABLE",
  "PENDING_APPROVAL",
  "ROLLBACK_REQUIRED",
] as const;
export type UiStatus = (typeof UI_STATUSES)[number];

export const UI_STATUS: Record<UiStatus, { label: string; tone: Tone; meaning: string }> = {
  OBSERVED_PRESENT: {
    label: "Observed, present",
    tone: "positive",
    meaning: "Present in an eligible captured answer.",
  },
  OBSERVED_ABSENT: {
    label: "Observed, absent",
    tone: "info",
    meaning: "Not present in a complete, valid captured answer.",
  },
  PARTIAL: {
    label: "Partial",
    tone: "caution",
    meaning: "Some of the planned evidence is incomplete.",
  },
  UNAVAILABLE: {
    label: "Unavailable",
    tone: "neutral",
    meaning: "The observation could not be completed. This does not mean absent.",
  },
  RIGHTS_BLOCKED: {
    label: "Rights blocked",
    tone: "critical",
    meaning: "Collection or use is not permitted. Nothing was collected.",
  },
  UNSUPPORTED: {
    label: "Unsupported",
    tone: "neutral",
    meaning: "Not supported for this engine, surface and market.",
  },
  MODELED: {
    label: "Modeled",
    tone: "modeled",
    meaning: "Estimated or directional only.",
  },
  WITHHELD: {
    label: "Withheld",
    tone: "caution",
    meaning: "The evidence does not meet the release rules for this metric.",
  },
  NON_COMPARABLE: {
    label: "Not comparable",
    tone: "neutral",
    meaning: "The two sides do not share enough common evidence.",
  },
  PENDING_APPROVAL: {
    label: "Awaiting review",
    tone: "info",
    meaning: "A proposed action that cannot run until a person approves it.",
  },
  ROLLBACK_REQUIRED: {
    label: "Rollback required",
    tone: "critical",
    meaning: "A check after the change failed.",
  },
};

export const CAPTURE_TO_UI: Record<CaptureStatus, UiStatus> = {
  OBSERVED_PRESENT: "OBSERVED_PRESENT",
  OBSERVED_ABSENT: "OBSERVED_ABSENT",
  PARTIAL_CAPTURE: "PARTIAL",
  NOT_SAMPLED: "UNAVAILABLE",
  POLICY_BLOCKED: "RIGHTS_BLOCKED",
  RIGHTS_UNAVAILABLE: "RIGHTS_BLOCKED",
  RATE_LIMITED: "UNAVAILABLE",
  PROVIDER_ERROR: "UNAVAILABLE",
  TIMEOUT: "UNAVAILABLE",
  REGION_UNSUPPORTED: "UNSUPPORTED",
  SURFACE_CHANGED: "UNSUPPORTED",
  CAPTURE_INVALID: "UNAVAILABLE",
  PARSER_REVIEW: "PARTIAL",
  REVOKED: "RIGHTS_BLOCKED",
  RETENTION_EXPIRED: "UNAVAILABLE",
};

/** Evidence classes. Never merge classes in one figure. */
export const EVIDENCE_CLASSES = ["F1", "F2", "F3", "F4", "P", "L"] as const;
export type EvidenceClass = (typeof EVIDENCE_CLASSES)[number];

export const EVIDENCE_CLASS: Record<EvidenceClass, { name: string; meaning: string }> = {
  F1: { name: "Consumer interface", meaning: "An answer captured from an approved consumer interface." },
  F2: { name: "Grounded API", meaning: "An answer from an approved API with sources. It does not stand in for the consumer interface." },
  F3: { name: "Ungrounded API", meaning: "Used for diagnostics only, never as answer evidence." },
  F4: { name: "Modeled", meaning: "A forecast or scenario, not an observation." },
  P: { name: "Publisher aggregate", meaning: "Totals reported by the publisher, using the publisher's own definitions." },
  L: { name: "First-party log", meaning: "Requests recorded on sites the customer owns." },
};
