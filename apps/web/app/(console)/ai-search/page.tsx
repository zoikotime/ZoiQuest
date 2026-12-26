import type { Metadata } from "next";
import { CapabilityPreview } from "@/components/shell/capability-preview";

export const metadata: Metadata = { title: "AI Search Intelligence" };

export default function Page() {
  return <CapabilityPreview href="/ai-search" />;
}
