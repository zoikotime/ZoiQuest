import type { Metadata } from "next";
import { ModulePending } from "@/components/shell/module-pending";

export const metadata: Metadata = { title: "Spend controls" };

export default function Page() {
  return <ModulePending href="/ai-missions/spend" />;
}
