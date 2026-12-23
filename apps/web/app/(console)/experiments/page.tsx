import type { Metadata } from "next";
import { ModulePending } from "@/components/shell/module-pending";

export const metadata: Metadata = { title: "Experiments" };

export default function Page() {
  return <ModulePending href="/experiments" />;
}
