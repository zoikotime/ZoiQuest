"use client";

import { X } from "lucide-react";
import { Dialog, Popover, Tooltip } from "radix-ui";
import { useRef, type ReactNode } from "react";
import { cn } from "@/lib/utils";
import { Button } from "./button";

/** A panel from the edge of the screen. Focus is trapped, then restored. */
export function Drawer({
  trigger,
  title,
  description,
  side = "end",
  open,
  onOpenChange,
  className,
  children,
}: {
  trigger?: ReactNode;
  title: string;
  description?: string;
  side?: "start" | "end";
  open?: boolean;
  onOpenChange?: (open: boolean) => void;
  className?: string;
  children: ReactNode;
}) {
  // Without a trigger, Radix cannot know where the focus came from.
  const opener = useRef<Element | null>(null);
  return (
    <Dialog.Root open={open} onOpenChange={onOpenChange}>
      {trigger && <Dialog.Trigger asChild>{trigger}</Dialog.Trigger>}
      <Dialog.Portal>
        <Dialog.Overlay className="fixed inset-0 z-50 bg-navy/45" />
        <Dialog.Content
          {...(description ? {} : { "aria-describedby": undefined })}
          onOpenAutoFocus={() => {
            opener.current = document.activeElement;
          }}
          onCloseAutoFocus={(event) => {
            if (trigger || !(opener.current instanceof HTMLElement)) return;
            event.preventDefault();
            opener.current.focus();
          }}
          className={cn(
            "fixed inset-y-0 z-50 flex w-full max-w-md flex-col bg-surface shadow-float",
            side === "end" ? "end-0" : "start-0",
            className,
          )}
        >
          <header className="flex items-start justify-between gap-4 border-b border-line px-5 py-4">
            <div className="min-w-0">
              <Dialog.Title className="text-base font-semibold text-ink">{title}</Dialog.Title>
              {description && (
                <Dialog.Description className="mt-0.5 text-[0.8125rem] text-ink-muted">{description}</Dialog.Description>
              )}
            </div>
            <Dialog.Close asChild>
              <Button variant="ghost" size="icon" className="-me-2 -mt-1.5" aria-label="Close">
                <X />
              </Button>
            </Dialog.Close>
          </header>
          <div className="min-h-0 flex-1 overflow-y-auto px-5 py-5">{children}</div>
        </Dialog.Content>
      </Dialog.Portal>
    </Dialog.Root>
  );
}

export function PopoverPanel({
  trigger,
  label,
  className,
  children,
}: {
  trigger: ReactNode;
  label: string;
  className?: string;
  children: ReactNode;
}) {
  return (
    <Popover.Root>
      <Popover.Trigger asChild>{trigger}</Popover.Trigger>
      <Popover.Portal>
        <Popover.Content
          aria-label={label}
          align="end"
          sideOffset={8}
          collisionPadding={12}
          className={cn("z-50 w-72 rounded-card border border-line bg-surface p-4 text-ink shadow-float", className)}
        >
          {children}
        </Popover.Content>
      </Popover.Portal>
    </Popover.Root>
  );
}

/** An item of a menu that opens from a button. */
export const MENU_ITEM =
  "flex min-h-9 cursor-pointer items-center gap-2 rounded px-2 py-1.5 text-[0.8125rem] text-ink outline-none data-highlighted:bg-cobalt-wash [&_svg]:size-4 [&_svg]:shrink-0";

/** Extra help only. Nothing essential may live in a tooltip. */
export function Hint({ content, children }: { content: ReactNode; children: ReactNode }) {
  return (
    <Tooltip.Root>
      <Tooltip.Trigger asChild>{children}</Tooltip.Trigger>
      <Tooltip.Portal>
        <Tooltip.Content
          sideOffset={6}
          collisionPadding={12}
          className="z-60 max-w-64 rounded-md bg-navy px-2.5 py-1.5 text-xs leading-5 text-white shadow-float"
        >
          {content}
        </Tooltip.Content>
      </Tooltip.Portal>
    </Tooltip.Root>
  );
}
