import type { Metadata } from "next";
import { CapabilityPreview } from "@/components/shell/capability-preview";

export const metadata: Metadata = { title: "Search Intelligence" };

export default function Page() {
  return <CapabilityPreview href="/search" />;
}
