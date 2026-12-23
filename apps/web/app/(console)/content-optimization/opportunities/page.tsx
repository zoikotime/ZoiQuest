import type { Metadata } from "next";
import { ModulePending } from "@/components/shell/module-pending";

export const metadata: Metadata = { title: "Opportunities" };

export default function Page() {
  return <ModulePending href="/content-optimization/opportunities" />;
}
