import type { Metadata } from "next";
import { ModulePending } from "@/components/shell/module-pending";

export const metadata: Metadata = { title: "Observations" };

export default function Page() {
  return <ModulePending href="/observations" />;
}
