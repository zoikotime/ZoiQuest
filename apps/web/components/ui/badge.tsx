import type { ReactNode } from "react";
import type { Tone } from "@/lib/status";
import { cn } from "@/lib/utils";

const TONES: Record<Tone, string> = {
  neutral: "bg-sunken text-ink-soft ring-line-strong",
  info: "bg-cobalt-wash text-cobalt-deep ring-cobalt-mid",
  positive: "bg-teal-wash text-teal-deep ring-teal/30",
  caution: "bg-amber-wash text-amber-deep ring-amber/35",
  critical: "bg-rose-wash text-rose-deep ring-rose/30",
  modeled: "bg-violet-wash text-violet-deep ring-violet/30",
};

export function Badge({ tone = "neutral", className, children }: { tone?: Tone; className?: string; children: ReactNode }) {
  return (
    <span
      className={cn(
        "inline-flex items-center gap-1 rounded px-1.5 py-0.5 text-xs leading-4 font-medium whitespace-nowrap ring-1 ring-inset [&_svg]:size-3",
        TONES[tone],
        className,
      )}
    >
      {children}
    </span>
  );
}
