"use client";

import { AlertTriangle, Ban, CheckCircle2, CircleDashed, CircleSlash, Clock, EyeOff, Info, Sigma } from "lucide-react";
import { Badge } from "@/components/ui/badge";
import { Hint } from "@/components/ui/overlay";
import type { Availability } from "@/lib/scope";
import { EVIDENCE_CLASS, UI_STATUS, type EvidenceClass, type Tone, type UiStatus } from "@/lib/status";

const STATUS_ICON: Record<UiStatus, typeof Info> = {
  OBSERVED_PRESENT: CheckCircle2,
  OBSERVED_ABSENT: CircleDashed,
  PARTIAL: AlertTriangle,
  UNAVAILABLE: CircleSlash,
  RIGHTS_BLOCKED: Ban,
  UNSUPPORTED: CircleSlash,
  MODELED: Sigma,
  WITHHELD: EyeOff,
  NON_COMPARABLE: CircleSlash,
  PENDING_APPROVAL: Clock,
  ROLLBACK_REQUIRED: AlertTriangle,
};

/** Status is always icon plus words, never colour alone. */
export function StatusBadge({ status }: { status: UiStatus }) {
  const Icon = STATUS_ICON[status];
  const { label, tone } = UI_STATUS[status];
  return (
    <Badge tone={tone}>
      <Icon aria-hidden />
      {label}
    </Badge>
  );
}

/** EvidenceChip: the evidence class in words, with its meaning. */
export function EvidenceChip({ evidenceClass, compact }: { evidenceClass: EvidenceClass; compact?: boolean }) {
  const { name, meaning } = EVIDENCE_CLASS[evidenceClass];
  return (
    <Hint content={`${name}. ${meaning}`}>
      <button
        type="button"
        aria-label={`${evidenceClass} ${name}. ${meaning}`}
        className="inline-flex min-h-6 items-center gap-1.5 rounded border border-line-strong bg-surface px-1.5 text-xs leading-4 whitespace-nowrap text-ink-soft hover:bg-sunken"
      >
        <span className="font-mono font-medium text-ink">{evidenceClass}</span>
        {!compact && name}
      </button>
    </Hint>
  );
}

const AVAILABILITY: Record<Availability, { label: string; tone: Tone }> = {
  SUPPORTED: { label: "Supported", tone: "positive" },
  CANDIDATE: { label: "Candidate", tone: "info" },
  RIGHTS_BLOCKED: { label: "Rights blocked", tone: "critical" },
  UNSUPPORTED: { label: "Unsupported", tone: "neutral" },
};

/** AvailabilityBadge: always shown with its reason. */
export function AvailabilityBadge({ availability, reason }: { availability: Availability; reason: string }) {
  return (
    <span className="inline-flex flex-wrap items-center gap-2">
      <Badge tone={AVAILABILITY[availability].tone}>{AVAILABILITY[availability].label}</Badge>
      <span className="text-xs text-ink-muted">{reason}</span>
    </span>
  );
}
