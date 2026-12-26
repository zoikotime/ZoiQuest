import type { Metadata } from "next";
import { CapabilityPreview } from "@/components/shell/capability-preview";

export const metadata: Metadata = { title: "Content Intelligence and Optimization" };

export default function Page() {
  return <CapabilityPreview href="/content-optimization" />;
}
