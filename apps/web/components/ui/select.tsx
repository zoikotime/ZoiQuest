"use client";

import { Check, ChevronDown } from "lucide-react";
import { Select as RadixSelect } from "radix-ui";
import type { ScopeOption } from "@/lib/scope";
import { cn } from "@/lib/utils";

/** A labelled select. Options that cannot be chosen always show why. */
export function Select({
  label,
  value,
  options,
  onChange,
  className,
  tone = "light",
}: {
  label: string;
  value: string;
  options: ScopeOption[];
  onChange: (value: string) => void;
  className?: string;
  tone?: "light" | "navy";
}) {
  return (
    <RadixSelect.Root value={value} onValueChange={onChange}>
      <RadixSelect.Trigger
        aria-label={label}
        className={cn(
          "inline-flex h-9 min-w-0 items-center gap-1.5 rounded-md px-2.5 text-[0.8125rem]",
          tone === "light"
            ? "border border-line-strong bg-surface text-ink hover:bg-sunken"
            : "border border-navy-line bg-navy-raised text-white hover:bg-navy-line",
          className,
        )}
      >
        {tone === "light" && <span className="text-ink-muted">{label}</span>}
        <span className="min-w-0 flex-1 truncate text-start font-medium">
          <RadixSelect.Value />
        </span>
        <ChevronDown className="size-3.5 shrink-0 opacity-70" aria-hidden />
      </RadixSelect.Trigger>
      <RadixSelect.Portal>
        <RadixSelect.Content
          position="popper"
          sideOffset={6}
          collisionPadding={12}
          className="z-60 max-h-(--radix-select-content-available-height) min-w-(--radix-select-trigger-width) overflow-hidden rounded-card border border-line bg-surface p-1 shadow-float"
        >
          <RadixSelect.Viewport>
            {options.map((option) => (
              <RadixSelect.Item
                key={option.value}
                value={option.value}
                disabled={Boolean(option.disabledReason)}
                className="relative flex min-h-8 cursor-pointer items-center rounded py-1.5 ps-8 pe-3 text-[0.8125rem] outline-none data-disabled:cursor-not-allowed data-highlighted:bg-cobalt-wash"
              >
                <RadixSelect.ItemIndicator className="absolute start-2">
                  <Check className="size-4 text-cobalt" aria-hidden />
                </RadixSelect.ItemIndicator>
                <span>
                  <span className={option.disabledReason ? "text-ink-muted" : "text-ink"}>
                    <RadixSelect.ItemText>{option.label}</RadixSelect.ItemText>
                  </span>
                  {option.disabledReason && (
                    <span className="block text-xs text-ink-muted">{option.disabledReason}</span>
                  )}
                </span>
              </RadixSelect.Item>
            ))}
          </RadixSelect.Viewport>
        </RadixSelect.Content>
      </RadixSelect.Portal>
    </RadixSelect.Root>
  );
}
