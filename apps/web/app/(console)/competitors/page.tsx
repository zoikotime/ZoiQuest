import type { Metadata } from "next";
import { CapabilityPreview } from "@/components/shell/capability-preview";

export const metadata: Metadata = { title: "Competitor Intelligence" };

export default function Page() {
  return <CapabilityPreview href="/competitors" />;
}
