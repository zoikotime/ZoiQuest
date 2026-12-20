"use client";

import { FlaskRound } from "lucide-react";
import { RadioGroup } from "radix-ui";
import { PopoverPanel } from "@/components/ui/overlay";
import { PREVIEW_STATES, type PreviewState } from "@/lib/service";
import { useConsole } from "./console-provider";

const LABELS: Record<PreviewState, string> = {
  default: "Normal",
  loading: "Loading",
  empty: "No data yet",
  unavailable: "Rights blocked",
  error: "Service error",
};

/**
 * Always visible while the app runs on synthetic data. It also lets reviewers
 * see each page state. Remove it when the last mock service is replaced.
 */
export function PreviewControl() {
  const { preview, setPreview } = useConsole();
  return (
    <PopoverPanel
      label="Synthetic data"
      trigger={
        <button
          type="button"
          className="inline-flex h-8 items-center gap-1.5 rounded-md bg-violet-wash px-2.5 text-xs font-medium whitespace-nowrap text-violet-deep ring-1 ring-violet/30 ring-inset hover:brightness-97"
        >
          <FlaskRound className="size-3.5" aria-hidden />
          Synthetic data
        </button>
      }
    >
      <p className="font-medium">All data here is synthetic</p>
      <p className="mt-1 text-[0.8125rem] text-ink-soft">
        No AI provider, customer account or live service is connected.
      </p>
      <p id="preview-label" className="mt-4 mb-1.5 text-[0.8125rem] font-medium">
        Preview a page state
      </p>
      <RadioGroup.Root
        aria-labelledby="preview-label"
        value={preview}
        onValueChange={(value) => setPreview(value as PreviewState)}
        className="space-y-0.5"
      >
        {PREVIEW_STATES.map((state) => (
          <RadioGroup.Item
            key={state}
            value={state}
            className="flex min-h-8 w-full items-center gap-2 rounded px-2 text-start text-[0.8125rem] hover:bg-sunken"
          >
            <span className="flex size-4 items-center justify-center rounded-full border border-line-strong">
              <RadioGroup.Indicator className="size-2 rounded-full bg-cobalt" />
            </span>
            {LABELS[state]}
          </RadioGroup.Item>
        ))}
      </RadioGroup.Root>
    </PopoverPanel>
  );
}
