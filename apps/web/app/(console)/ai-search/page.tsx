import type { Metadata } from "next";
import { ModulePending } from "@/components/shell/module-pending";

export const metadata: Metadata = { title: "AI Search Intelligence" };

export default function Page() {
  return <ModulePending href="/ai-search" />;
}
