import type { Metadata } from "next";
import { ModulePending } from "@/components/shell/module-pending";

export const metadata: Metadata = { title: "Feed & checkout parity" };

export default function Page() {
  return <ModulePending href="/ai-search/paid/parity" />;
}
