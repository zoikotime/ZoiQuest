"use client";

import { ChevronDown, Download } from "lucide-react";
import { DropdownMenu } from "radix-ui";
import { Button } from "@/components/ui/button";
import { MENU_ITEM } from "./ui";

/** Downloads what the page shows, as the kind of file the person picks. */
export function ExportMenu({
  onSave,
  pending,
  disabled,
  label = "Export",
  about,
  size,
}: {
  onSave: (format: "csv" | "xlsx") => void;
  pending?: boolean;
  /** Another file is being made. */
  disabled?: boolean;
  label?: string;
  /** What it downloads, for screen readers, where a page has several of these buttons. */
  about?: string;
  size?: "sm";
}) {
  return (
    <DropdownMenu.Root modal={false}>
      <DropdownMenu.Trigger asChild>
        <Button size={size} disabled={pending || disabled} aria-label={about && !pending ? `${label}: ${about}` : undefined}>
          <Download aria-hidden /> {pending ? "Making the file…" : label}
          <ChevronDown className="text-ink-muted" aria-hidden />
        </Button>
      </DropdownMenu.Trigger>
      <DropdownMenu.Portal>
        <DropdownMenu.Content align="end" sideOffset={6} collisionPadding={12} className="z-50 w-64 rounded-card border border-line bg-surface p-1 shadow-float">
          <DropdownMenu.Item className={MENU_ITEM} onSelect={() => onSave("xlsx")}>
            <span>
              <span className="block font-medium">Excel file (XLSX)</span>
              <span className="block text-xs text-ink-muted">For Excel, Google Sheets or Numbers</span>
            </span>
          </DropdownMenu.Item>
          <DropdownMenu.Item className={MENU_ITEM} onSelect={() => onSave("csv")}>
            <span>
              <span className="block font-medium">CSV file</span>
              <span className="block text-xs text-ink-muted">Plain text, for any other tool</span>
            </span>
          </DropdownMenu.Item>
        </DropdownMenu.Content>
      </DropdownMenu.Portal>
    </DropdownMenu.Root>
  );
}
