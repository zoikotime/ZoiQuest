"use client";

import { FileSearch } from "lucide-react";
import { Button } from "@/components/ui/button";
import { showEvidence } from "@/lib/evidence";
import { cn } from "@/lib/utils";

/** Opens a record in the Evidence Inspector, from any page. */
export function EvidenceButton({ id, about, label = "View evidence" }: { id: string; about: string; label?: string }) {
  return (
    <Button size="sm" aria-label={`${label}: ${about}`} aria-haspopup="dialog" onClick={() => showEvidence(id)}>
      <FileSearch aria-hidden />
      {label}
    </Button>
  );
}

/** The same action as a text link, for rows and running text. */
export function EvidenceLink({ id, children, className }: { id: string; children: string; className?: string }) {
  return (
    <button
      type="button"
      aria-haspopup="dialog"
      onClick={() => showEvidence(id)}
      className={cn("min-h-6 text-start font-medium text-cobalt-deep underline-offset-4 hover:underline", className)}
    >
      {children}
    </button>
  );
}
