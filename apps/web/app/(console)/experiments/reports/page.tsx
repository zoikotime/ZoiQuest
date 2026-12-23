import type { Metadata } from "next";
import { ModulePending } from "@/components/shell/module-pending";

export const metadata: Metadata = { title: "Reports" };

export default function Page() {
  return <ModulePending href="/experiments/reports" />;
}
