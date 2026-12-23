import type { Metadata } from "next";
import { ModulePending } from "@/components/shell/module-pending";

export const metadata: Metadata = { title: "Account & Billing" };

export default function Page() {
  return <ModulePending href="/account-billing" />;
}
