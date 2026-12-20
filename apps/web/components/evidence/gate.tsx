import { Lock } from "lucide-react";
import { Badge } from "@/components/ui/badge";
import { isBeyondTarget, type Gate } from "@/lib/release";

/** Marks anything planned for a later release gate. */
export function GateBadge({ gate }: { gate: Gate }) {
  return isBeyondTarget(gate) ? (
    <Badge tone="neutral">
      <Lock aria-hidden /> Not yet available, {gate}
    </Badge>
  ) : (
    <Badge tone="info">In development, {gate}</Badge>
  );
}
