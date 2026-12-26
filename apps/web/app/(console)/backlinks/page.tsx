import type { Metadata } from "next";
import { CapabilityPreview } from "@/components/shell/capability-preview";

export const metadata: Metadata = { title: "Backlink Intelligence" };

export default function Page() {
  return <CapabilityPreview href="/backlinks" />;
}
