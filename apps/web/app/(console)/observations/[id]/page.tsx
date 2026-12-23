import type { Metadata } from "next";
import { ModulePending } from "@/components/shell/module-pending";

export const metadata: Metadata = { title: "Answer & Evidence Inspector" };

export default function Page() {
  return <ModulePending href="/observations" />;
}
