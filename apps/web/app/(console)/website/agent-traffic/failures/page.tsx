import type { Metadata } from "next";
import { ModulePending } from "@/components/shell/module-pending";

export const metadata: Metadata = { title: "Retrieval failures" };

export default function Page() {
  return <ModulePending href="/website/agent-traffic/failures" />;
}
