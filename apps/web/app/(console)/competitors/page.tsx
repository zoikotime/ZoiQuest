import type { Metadata } from "next";
import { ModulePending } from "@/components/shell/module-pending";

export const metadata: Metadata = { title: "Competitor Intelligence" };

export default function Page() {
  return <ModulePending href="/competitors" />;
}
